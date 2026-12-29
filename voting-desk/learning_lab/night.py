"""One night in the Learning lab. The Analyst reads the results, the Improver and the Scout each write a draft, the
Backtester tests them, the Reporter writes to the human. At most 4 questions to an AI model, 8 if every answer needs correcting."""
from __future__ import annotations

import json
import uuid

import pandas as pd

from strategy_desk.strategies import Strategy
from voting_desk.agents import VOTERS
from voting_desk.learn import was_right
from voting_desk.llm import ModelError, ask

from . import agents, backtester as bt, drafts as dr, spec, tune

WATCHED = 12        # drafts that get a nightly test on new prices, newest first
SHOWN = 25          # earlier drafts an agent is shown


def results_text(store, since: str) -> tuple[str, int]:
    """Paper trades closed in the last week and decisions scored in the last 3 days, for the Analyst."""
    out = []
    trades = store.sql(f"""SELECT strategy, direction, reason, round(pnl_usd, 2), date_format(at, 'yyyy-MM-dd HH:mm')
                           FROM {store.desk}.paper_trades WHERE event = 'closed' AND at >= CAST(:since AS TIMESTAMP)
                             AND at >= current_timestamp() - INTERVAL 7 DAYS ORDER BY at DESC LIMIT 20""", since=since)
    out += [f"Trade closed {t[4]}: {t[1]} {t[0]}, ended by {t[2]}, {float(t[3]):+.2f} USD" for t in trades]
    votes = store.sql(f"""SELECT d.decision_id, d.strategy, d.direction, d.outcome, CAST(o.move_4h_pips AS DOUBLE), v.agent, v.vote
        FROM {store.desk}.decisions d
        JOIN posaidon.research.decision_outcome o ON regexp_replace(o.cycle_id, '-', '') = d.decision_id AND o.move_4h_pips IS NOT NULL
        JOIN {store.desk}.votes v ON v.decision_id = d.decision_id AND v.round = 2 AND NOT v.abstained
        WHERE d.decided_at >= CAST(:since AS TIMESTAMP) AND d.decided_at >= current_timestamp() - INTERVAL 3 DAYS
          AND d.strategy NOT LIKE 'Trial%' ORDER BY d.decided_at DESC LIMIT 180""", since=since)
    by_decision: dict = {}
    for i, strategy, direction, outcome, move, agent, vote in votes:
        d = by_decision.setdefault(i, [f"Decision: {direction} {strategy}, {outcome}. GBP/USD moved {float(move):+.1f} pips in 4 hours", [], []])
        ok = was_right(float(vote), direction, float(move))
        if ok is not None:
            d[1 if ok else 2].append(VOTERS[agent][0] if agent in VOTERS else agent)
    out += [f"{t}. Right: {', '.join(r) or 'none'}. Wrong: {', '.join(w) or 'none'}" for t, r, w in by_decision.values()]
    return "\n".join(out), len(trades) + len(by_decision)


def draft_line(d: dict) -> str:
    what = spec.describe(d["definition"]) if d["agent"] == "strategy_scout" else \
        ", ".join(f"{k}={v}" for k, v in d["definition"].items())
    past = json.loads(d["results"])["draft"]["design"] if d["results"] else None       # the design part only, never the exam
    how = f", {past['trades']} past trades" + (f" of {past['avg_r']:+.3f} R" if past["avg_r"] is not None else "") if past else ""
    return f"{d['strategy']} v{d['version']}: {what} -> {d['status']}{how}"


def trades_often_enough(bars):
    """Sends the Scout back once if its rules would hardly ever trade, or all the time."""
    past = bars[bars.index < bt.cut(bars)]
    years, asked = (past.index[-1] - past.index[0]).days / 365, []

    def count(definition):
        n = len(spec.signals(past, definition))
        if not asked and not 40 <= n / max(years, 0.1) <= 400:
            asked.append(n)
            raise ValueError(f"these rules would trade {n / max(years, 0.1):.0f} times a year; 40 to 400 is wanted, so "
                             f"{'loosen or drop a condition' if n / max(years, 0.1) < 40 else 'add or tighten a condition'}")
    return count


def tested(bars, s: Strategy, base: dict | None, tried: int) -> dict:
    try:
        new = bt.parts(bars, bt.run(bars, s))
    except ValueError as e:
        return {"status": "rejected", "why": str(e), "results": None}
    status, why = bt.verdict(new, base, tried)
    return {"status": status, "why": why, "results": json.dumps({"draft": new, "live": base})}


def night(store, llm, bars: pd.DataFrame, since: str, say=print) -> str:
    """Returns the report: the Reporter's summary and the figures behind it."""
    dr.create_tables(store)
    earlier, failed = dr.load(store), []
    strategies = {s.name: s for s in dr.live(earlier)}
    today = store.sql(f"SELECT DISTINCT agent FROM {store.desk}.strategy_drafts WHERE to_date(created_at) = current_date()")
    done_today = {a for a, in today}
    facts = [f"Prices up to {bars.index[-1]:%Y-%m-%d %H:%M} UTC."]

    def note(agent, text, given=""):
        dr.add(store, "lab_notes", {"at": dr.now(), "agent": agent, "note": text, "facts": given})
        say(f"{agent}: {text}")

    # 1. Post-Trade Analyst: only when there is something to read
    seen_text, n = results_text(store, since)
    lesson = "none yet"
    if n:
        try:
            a = ask(llm, agents.MODEL, agents.ANALYST, f"LATEST RESULTS ({n})\n{seen_text}", agents.check_analyst)
            lesson = a["lesson"]
            note("post_trade_analyst", f"{a['finding']} Lesson: {lesson}", seen_text)
            facts.append(f"The Post-Trade Analyst read {n} results: {a['finding']}")
        except ModelError as e:
            failed.append(f"Post-Trade Analyst: {e}")
    else:
        facts.append("No new trade results or scored decisions for the Post-Trade Analyst.")

    # 2. What the live strategies did, for the Improver, and to compare its change with
    live_trades = {name: bt.run(bars, s) for name, s in strategies.items()}
    book = "\n\n".join(
        f"{name} v{s.version}: {s.rules}\nNumbers you may change: " +
        ("; ".join(f"{k}={v} (from {tune.TUNABLE[name][k][0]} to {tune.TUNABLE[name][k][1]})" for k, v in tune.params(s).items()) or "none")
        + f"\nPast results after costs: {bt.breakdown(bars, live_trades[name])}" for name, s in strategies.items())
    history = "\n".join(draft_line(d) for d in earlier[-SHOWN:]) or "none"
    new = []

    if "algorithm_improver" not in done_today:
        tried_values = {(d["strategy"], k, float(v)) for d in earlier if d["agent"] == "algorithm_improver" for k, v in d["definition"].items()}
        try:
            a = ask(llm, agents.MODEL, agents.IMPROVER,
                    f"STRATEGIES\n{book}\n\nEARLIER DRAFTS\n{history}\n\nTHE ANALYST'S LESSON\n{lesson}",
                    lambda d: agents.check_improver(d, strategies, tried_values))
            s = strategies[a["strategy"]]
            # The draft holds every number that differs from the code, so an approved change can be improved again.
            code = tune.params(next(x for x in dr.CODE if x.name == s.name))
            definition = {k: v for k, v in {**tune.params(s), a["number"]: a["value"]}.items() if v != code[k]}
            version = max([s.version] + [d["version"] for d in earlier if d["strategy"] == s.name]) + 1
            new.append(({"agent": "algorithm_improver", "strategy": s.name, "version": version, "definition": definition,
                         "reason": f"{a['number']} {tune.params(s)[a['number']]} -> {a['value']}. {a['reason']}"}, live_trades[s.name]))
        except ModelError as e:
            failed.append(f"Algorithm Improver: {e}")

    if "strategy_scout" not in done_today:
        seen = {spec.key(d["definition"]) for d in earlier if d["agent"] == "strategy_scout"} | {d["strategy"] for d in earlier} | set(strategies)
        have = "\n".join(f"{n}: {s.rules}" for n, s in strategies.items())
        try:
            a = ask(llm, agents.MODEL, agents.SCOUT, f"STRATEGIES THE DESK HAS\n{have}\n\nEARLIER DRAFTS\n{history}",
                    lambda d, c=trades_often_enough(bars): agents.check_scout(d, seen, c))
            new.append(({"agent": "strategy_scout", "strategy": a["strategy"], "version": 1, "definition": a["spec"], "reason": a["reason"]}, None))
        except ModelError as e:
            failed.append(f"Strategy Scout: {e}")

    # 3. Backtester: tonight's drafts on past prices
    owner = []
    for d, base_trades in new:
        tried = len(earlier) + len(new)
        base = None if base_trades is None else bt.parts(bars, base_trades)
        result = tested(bars, dr.build(d), base, tried)
        row = {**d, **result, "draft_id": uuid.uuid4().hex[:8], "created_at": dr.now(), "needed_t": bt.needed_t(tried),
               "definition": json.dumps(d["definition"])}
        dr.add(store, "strategy_drafts", row)
        line = f"New draft {row['draft_id']} by the {d['agent'].replace('_', ' ')}: {d['strategy']} v{d['version']}. {d['reason']} " \
               f"Backtester: {result['status']}, {result['why']}."
        facts.append(line)
        say(line)
        if result["status"] == "passed":
            owner.append(row["draft_id"])

    # ... and the open drafts of earlier nights on prices from after they were written
    waiting = [d for d in earlier if d["status"] != "rejected" and d["decision"] is None][-WATCHED:]
    for d in waiting:
        s, since_draft = dr.build(d), pd.Timestamp(d["created_at"])
        f = bt.forward(bars, s, since_draft)
        base = strategies.get(d["strategy"])
        b = bt.forward(bars, base, since_draft) if base else {"trades": 0, "avg_r": None}
        dr.add(store, "draft_checks", {"draft_id": d["draft_id"], "at": dr.now(), "trades": f["trades"], "avg_r": f["avg_r"],
                                       "net_pips": f["net_pips"], "live_trades": b["trades"], "live_avg_r": b["avg_r"]})
        ready = f["trades"] >= bt.READY and (f["avg_r"] or 0) > max(0, b["avg_r"] or 0)
        if ready or d["status"] == "passed":
            owner.append(d["draft_id"])
        facts.append(f"Draft {d['draft_id']} ({d['strategy']} v{d['version']}, {d['status']}): {f['trades']} trades on new prices, "
                     f"net {f['net_pips']:+.0f} pips." + (" READY for your decision." if ready else f" It needs {bt.READY} before a decision."))
    approved = [d for d in earlier if d["decision"] == "approve"]
    facts.append(f"Drafts so far: {len(earlier) + len(new)} written, {len(waiting)} being watched, {len(approved)} approved.")
    facts.append(f"Waiting for the owner: {', '.join(owner)}." if owner else agents.NOBODY)
    facts += [f"FAILED tonight: {f[:300]}" for f in failed]

    # 4. Reporter
    weights = store.sql(f"SELECT summary FROM {store.desk}.lab_reports ORDER BY report_date DESC LIMIT 1")
    given = "\n".join(facts + ([weights[0][0]] if weights else []))
    try:
        summary = ask(llm, agents.MODEL, agents.REPORTER, f"TODAY'S FIGURES\n{given}", lambda d: agents.check_reporter(d, given))
    except ModelError as e:
        failed.append(f"Reporter: {e}")
        summary = "The Reporter did not answer, so here are the plain figures."
    note("reporter", summary, given)
    if len(failed) >= 3:
        raise RuntimeError("Most lab agents failed: " + " | ".join(failed)[:1500])
    return f"{summary}\n\n{given}"
