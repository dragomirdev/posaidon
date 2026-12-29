"""Runs the strategies on the newest bars and turns fresh signals into proposals for the voting desk."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from voting_desk.decide import Proposal
from voting_desk.evidence import market_open

from .backtest import review
from .bars import HOUR
from .strategies import STRATEGIES, Strategy

FRESH = timedelta(hours=1)          # a signal older than this is missed, not chased
STALE = timedelta(hours=2)          # newest bar older than this while the market is open: propose nothing


def label(s: Strategy, status: str | None) -> str:
    return f"{s.name} v{s.version} (back-test {'passed' if status == 'passed' else 'not passed'})"


def scan(hourly: pd.DataFrame, now: datetime, statuses: dict[str, str], strategies=STRATEGIES) -> tuple[list[Proposal], str]:
    """Fresh proposals, and one line on what happened."""
    if not market_open(now):
        return [], "The FX market is closed."
    newest = hourly.index[-1] + HOUR
    if now - newest > STALE:
        return [], f"The newest price bar ended {newest:%Y-%m-%d %H:%M} UTC, too old to trade on."
    out = []
    for s in strategies:
        for sig in s.signals(hourly):
            if timedelta(0) <= now - sig.at <= FRESH:
                entry, stop, target = (round(float(x), 5) for x in (sig.entry, sig.stop, sig.target))
                out.append(Proposal(sig.direction, entry, stop, target, label(s, statuses.get(f"{s.name} v{s.version}")),
                                    sig.reasoning, timeframe=s.timeframe, hold_hours=s.hold_hours,
                                    proposal_id=f"{s.name}-v{s.version}-{sig.at:%Y%m%dT%H%M}-{sig.direction}"))
    return out, f"{len(out)} new signal(s) on bars up to {newest:%Y-%m-%d %H:%M} UTC."


def save_proposals(store, proposals: list[Proposal]) -> int:
    """Adds the proposals that are not in the table yet, so a second run in the same hour adds nothing."""
    new = []
    for p in proposals:
        if not store.sql(f"SELECT 1 FROM {store.desk}.proposals WHERE proposal_id = :id", id=p.proposal_id):
            new.append({**p.__dict__, "created_at": datetime.now(timezone.utc).isoformat(), "status": "pending"})
    if new:
        store.insert("proposals", new)
    return len(new)


def save_reviews(store, hourly: pd.DataFrame, strategies=STRATEGIES) -> list[dict]:
    rows = [review(hourly, s) for s in strategies]
    at = datetime.now(timezone.utc).isoformat()
    store.insert("strategy_reviews", [{**r, "first_bar": r["first_bar"].isoformat(), "last_bar": r["last_bar"].isoformat(),
                                       "reviewed_at": at} for r in rows])
    return rows


def statuses(store) -> dict[str, str]:
    got = store.sql(f"""SELECT strategy, version, status FROM {store.desk}.strategy_reviews
                        QUALIFY row_number() OVER (PARTITION BY strategy, version ORDER BY reviewed_at DESC) = 1""")
    return {f"{name} v{version}": status for name, version, status in got}
