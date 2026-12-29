"""The Learning lab's daily step: agents that were right get a little more voting weight. Plain code, no AI model."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from .agents import JUDGE_THE_TRADE, VOTERS

LOW, HIGH = 0.5, 1.5        # no agent is ever silenced, and none can take over the vote
STEP = 0.05                 # the most a weight moves in one day
CAUTION = 20                # imaginary cases, half right and half wrong, that every agent starts with
NEUTRAL = 0.1               # a vote this close to 0 took no side, as in 42_voting_desk_outcomes.py
SMALL_MOVE = 2.0            # pips: a smaller move than the trading cost shows nothing
CASE_HOURS = 4              # the price move is measured over 4 hours, so votes in the same 4 hours share one result
BY = "Learning lab"
# The calendar agent judges the timing of events and can only vote against. A price move cannot mark that.
NOT_JUDGED = {"event_calendar"}


@dataclass
class Record:
    agent: str
    cases: int = 0
    right: float = 0.0
    before: float = 1.0
    after: float = 1.0
    note: str = ""

    @property
    def changed(self) -> bool:
        return round(self.after - self.before, 4) != 0


def was_right(vote: float, direction: str, move_pips: float) -> bool | None:
    """Did the price go the way of the vote? None when the vote took no side or the price hardly moved."""
    if abs(vote) <= NEUTRAL or abs(move_pips) <= SMALL_MOVE:
        return None
    for_trade = move_pips > 0 if direction == "long" else move_pips < 0
    return for_trade == (vote > 0)


def track_records(votes: list[dict]) -> dict[str, Record]:
    """`votes` has agent, vote, direction, decided_at and move_pips. Votes within the same 4 hours count as 1 case."""
    cases: dict = defaultdict(lambda: defaultdict(list))
    for v in votes:
        ok = was_right(v["vote"], v["direction"], v["move_pips"])
        if ok is not None:
            at: datetime = v["decided_at"]
            cases[v["agent"]][at.date(), at.hour // CASE_HOURS].append(ok)
    return {a: Record(a, len(cases[a]), sum(sum(c) / len(c) for c in cases[a].values())) for a in VOTERS}


def target(record: Record) -> float:
    """1 for an agent that is right half the time, and close to 1 for any agent with few cases."""
    return min(HIGH, max(LOW, 2 * (record.right + CAUTION / 2) / (record.cases + CAUTION)))


def adjust(votes: list[dict], weights: dict[str, float]) -> list[Record]:
    """`weights` are the ones in force before today's step."""
    records = track_records(votes)
    for a, r in records.items():
        r.before = r.after = weights.get(a, 1.0)
        if a in NOT_JUDGED:
            r.note = "not judged by price moves"
        elif not LOW <= r.before <= HIGH:
            r.note = "set by hand, left alone"
        elif not r.cases:
            r.note = "no scored cases yet"
        else:
            r.after = round(r.before + min(STEP, max(-STEP, target(r) - r.before)), 4)
            r.note = f"right in {r.right:.1f} of {r.cases} cases"
    return list(records.values())


def report(records: list[Record], decisions: int, scored: int, new_today: int, strategies: list[dict], applied: bool) -> str:
    """`strategies` has strategy, closed, won and pnl_usd of the paper trades."""
    changed = [r for r in records if r.changed]
    out = [f"{new_today} new decisions since yesterday's run. {scored} of {decisions} decisions have a 4-hour result."]
    if not changed:
        out.append("No weights changed.")
    elif applied:
        out.append(f"Weights changed: {len(changed)}.")
    else:
        out.append(f"Weights that would change: {len(changed)}. The lab is set to report only.")
    for r in records:
        move = f"{r.before:.3f} -> {r.after:.3f}" if r.changed else f"{r.before:.3f}"
        kind = " (judges the trade)" if r.agent in JUDGE_THE_TRADE else ""
        out.append(f"  {VOTERS[r.agent][0]}{kind}: {move}, {r.note}")
    out.append("Paper trades closed so far:" if strategies else "No paper trades have closed yet.")
    for s in strategies:
        out.append(f"  {s['strategy']}: {s['closed']} closed, {s['won']} won, {s['pnl_usd']:+.2f} USD")
        if s["closed"] >= 20 and s["pnl_usd"] < 0:
            out.append("    Losing after 20 trades or more. For a human to decide: pause it or test new rules.")
    return "\n".join(out)
