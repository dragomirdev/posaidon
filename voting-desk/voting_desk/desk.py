"""One full decision: votes, challenge, revised votes, decision."""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import evidence as ev
from .agents import (CHALLENGER_MODEL, CHALLENGER_RULES, JUDGE_THE_TRADE, VOTER_MODEL, VOTERS, Vote, check_challenge,
                     check_vote, instructions)
from .decide import Proposal, decide
from .llm import ModelError, ask


def proposal_from_market(rows: list[dict], direction: str) -> Proposal:
    """A trial proposal at the last GBP/USD price: stop 1.5 ATR away, target twice that. Not a strategy signal."""
    regime = max((r for r in rows if r["source"] == "derived"), key=lambda r: r["observed_at"], default=None)
    bar = max((r for r in rows if r["series_id"] == "GBPUSD=X"), key=lambda r: r["observed_at"], default=None)
    if not regime or not bar:
        raise ValueError("no GBP/USD price or regime in Bronze")
    risk = 1.5 * ev.json.loads(regime["payload"])["atr"] * (1 if direction == "long" else -1)
    price = bar["value"]
    return Proposal(direction, round(price, 5), round(price - risk, 5), round(price + 2 * risk, 5),
                    strategy="Trial", reasoning="Requested by hand to hear the desk's view. No strategy signal behind it.")


def run(store, llm, proposal: Proposal | None = None, direction: str | None = None, now: datetime | None = None,
        voter_model=VOTER_MODEL, challenger_model=CHALLENGER_MODEL, workers=3, progress=lambda s: None) -> dict:
    now = now or datetime.now(timezone.utc)
    rows, last_ok = store.bronze(now)
    by_agent = {a: [r for r in rows if r["agent"] == a] for a in VOTERS}
    if proposal is None:
        proposal = proposal_from_market(by_agent["market_regime"], direction)
    proposal.proposal_id = proposal.proposal_id or uuid.uuid4().hex
    evidence = {a: ev.build(a, by_agent[a], last_ok.get(a), now) for a in VOTERS}
    system = {a: instructions(a) for a in VOTERS}
    trade = {a: f"PROPOSED TRADE\n{proposal.text()}\n\n" if a in JUDGE_THE_TRADE else "" for a in VOTERS}
    question = {a: f"{trade[a]}TIME NOW\n{now:%a %Y-%m-%d %H:%M} UTC\n\n"
                   f"EVIDENCE\n<evidence>\n{evidence[a].text()}\n</evidence>" for a in VOTERS}

    def first(a: str) -> Vote:
        e = evidence[a]
        if e.stale:
            return Vote(a, reason=f"Abstained: {e.stale}.", abstained=True)
        try:
            return ask(llm, voter_model, system[a], question[a],
                       lambda d: check_vote(a, d, proposal.direction, len(e.lines)))
        except ModelError as err:
            return Vote(a, reason=f"Abstained: {err}"[:600], abstained=True)

    def second(v: Vote, argument: str) -> Vote:
        if v.abstained:
            return v
        score = v.vote if v.agent in JUDGE_THE_TRADE or proposal.direction == "long" else 0.0 - v.vote
        user = (f"{question[v.agent]}\n\nYOUR FIRST SCORE\n{score:+} with confidence {v.confidence}: {v.reason}\n\n"
                f"THE CHALLENGER'S ARGUMENT AGAINST A {proposal.direction.upper()} TRADE\n{argument}\n\n"
                "You may change your score once, or keep it. Change it only if the argument bears on YOUR evidence. "
                "Start the reason with 'Kept:' or 'Changed:'.")
        try:
            new = ask(llm, voter_model, system[v.agent], user,
                      lambda d: check_vote(v.agent, d, proposal.direction, len(evidence[v.agent].lines)))
        except ModelError:
            return v        # the first vote stands
        return new if new.vote < v.vote else v      # a case AGAINST a trade cannot win it votes

    with ThreadPoolExecutor(workers) as pool:
        progress("Round 1: the agents are voting")
        round1 = list(pool.map(first, VOTERS))
        warnings = [w for e in evidence.values() for w in e.warnings]
        if "back-test not passed" in proposal.strategy:
            warnings.append("This strategy has not passed its back-test. Treat the decision as paper only")
        challenge, round2 = None, round1
        # No quorum means no trade, whatever the Challenger says, so save the model calls.
        if sum(not v.abstained for v in round1) >= 5:
            progress("The Challenger is making the case against")
            votes_text = "\n".join(f"- {VOTERS[v.agent][0]}: " + (v.reason if v.abstained else
                                   f"{v.vote:+} (confidence {v.confidence}). {v.reason}") for v in round1)
            try:
                challenge = ask(llm, challenger_model, CHALLENGER_RULES,
                                f"PROPOSED TRADE\n{proposal.text()}\n\nTIME NOW\n{now:%a %Y-%m-%d %H:%M} UTC\n\n"
                                f"VOTES\n{votes_text}\n\nCALENDAR\n{evidence['event_calendar'].text()}", check_challenge)
            except ModelError as err:
                warnings.append(f"The Challenger did not answer, so the trade was not challenged ({err})"[:400])
            if challenge:
                progress("Round 2: the agents may change their vote once")
                round2 = list(pool.map(lambda v: second(v, challenge["argument"]), round1))

    checked = datetime.now(timezone.utc) if store.live else now     # the debate takes time; a window may have opened
    decision = decide(round2, store.weights(), ev.events(ev.newest(by_agent["event_calendar"])), checked,
                      calendar_ok=not evidence["event_calendar"].stale, warnings=warnings)
    if decision.outcome == "TRADE" and not challenge:
        decision.outcome, decision.reason = "NO_TRADE", "The trade was never challenged, so it cannot go ahead."
        decision.exit_by = None
    result = {"decision_id": uuid.uuid4().hex, "decided_at": checked, "as_of": now, "proposal": proposal.__dict__,
              "round1": [v.__dict__ for v in round1], "challenge": challenge, "round2": [v.__dict__ for v in round2],
              "decision": decision.dict(), "models": {"voters": voter_model, "challenger": challenger_model},
              "evidence": {a: e.lines for a, e in evidence.items()}}
    store.save(result)
    return result


def as_text(r: dict) -> str:
    """The decision as a short readable report."""
    p, d, out = r["proposal"], r["decision"], []
    out.append(f"PROPOSAL  {p['direction'].upper()} {p['pair']} entry {p['entry']} stop {p['stop']} target {p['target']} ({p['strategy']})")
    for a, b in zip(r["round1"], r["round2"]):
        name = VOTERS[a["agent"]][0]
        if b["abstained"]:
            out.append(f"{name:22} abstained    {b['reason']}")
        else:
            moved = f" (was {a['vote']:+.2f})" if a["vote"] != b["vote"] else ""
            out.append(f"{name:22} {b['vote']:+.2f} x {b['confidence']:.2f}{moved}  {b['reason']}")
    if r["challenge"]:
        out.append(f"CHALLENGER ({r['challenge']['severity']})  {r['challenge']['argument']}")
    out.append(f"DECISION  {d['outcome']}: {d['reason']}")
    if d["exit_by"]:
        out.append(f"EXIT BY   {d['exit_by']:%Y-%m-%d %H:%M} UTC, before the next high-impact event")
    out += [f"WARNING   {w}" for w in d["warnings"]]
    return "\n".join(out)
