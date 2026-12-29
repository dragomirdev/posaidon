"""The Chief Trader's rules from Part 2. Plain code: no AI model can change the result."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from .agents import Vote
from .evidence import WINDOW, market_open

THRESHOLD, AGREEMENT, QUORUM = 0.35, 0.60, 5


@dataclass
class Proposal:
    direction: str            # long | short
    entry: float
    stop: float
    target: float
    strategy: str
    reasoning: str
    pair: str = "GBP/USD"
    timeframe: str = "4h"
    hold_hours: float = 48
    proposal_id: str = ""

    def __post_init__(self):
        if self.pair != "GBP/USD":
            raise ValueError("this desk only has evidence for GBP/USD")
        order = (self.stop, self.entry, self.target)
        if self.direction == "long":
            ok = order == tuple(sorted(order))
        elif self.direction == "short":
            ok = order == tuple(sorted(order, reverse=True))
        else:
            raise ValueError("direction must be long or short")
        if not ok or len(set(order)) < 3:
            raise ValueError(f"stop, entry and target are in the wrong order for a {self.direction} trade")

    def text(self) -> str:
        return (f"{self.direction.upper()} {self.pair}, {self.timeframe} timeframe, strategy '{self.strategy}'. "
                f"Entry {self.entry}, stop {self.stop}, target {self.target}, expected holding time "
                f"{self.hold_hours:.0f} hours. Strategy's reasoning: {self.reasoning}")


@dataclass
class Decision:
    outcome: str              # TRADE | NO_TRADE | VETO | NO_QUORUM
    reason: str
    score: float | None = None
    agreement: float | None = None
    voters: int = 0
    exit_by: datetime | None = None
    warnings: list[str] = field(default_factory=list)

    def dict(self) -> dict:
        return asdict(self)


def decide(votes: list[Vote], weights: dict[str, float], high_impact: list[dict], now: datetime,
           calendar_ok: bool, warnings: list[str]) -> Decision:
    active = [v for v in votes if not v.abstained]
    d = Decision("NO_TRADE", "", voters=len(active), warnings=list(warnings))
    total = sum(weights.get(v.agent, 1.0) * v.confidence for v in active)
    if total > 0:
        d.score = round(sum(weights.get(v.agent, 1.0) * v.confidence * v.vote for v in active) / total, 3)
        d.agreement = round(sum(weights.get(v.agent, 1.0) * v.confidence for v in active if v.vote > 0) / total, 3)
    ahead = [e for e in high_impact if e["observed_at"] + WINDOW >= now]
    if ahead:
        d.exit_by = ahead[0]["observed_at"] - WINDOW

    if not market_open(now):
        d.outcome, d.reason = "VETO", "The FX market is closed."
    elif not calendar_ok:
        d.outcome, d.reason = "VETO", "The event calendar is stale, so the no-trade windows are unknown."
    elif ahead and d.exit_by <= now:
        d.outcome, d.reason = "VETO", f"No-trade window: {ahead[0]['title']} at {ahead[0]['observed_at']:%H:%M} UTC."
    elif len(active) < QUORUM:
        d.outcome, d.reason = "NO_QUORUM", f"{len(active)} agents had fresh data and voted; {QUORUM} are needed."
    elif d.score is None:
        d.reason = "No agent had any confidence in its vote."
    elif d.score < THRESHOLD:
        d.reason = f"Score {d.score:+.2f} is below +{THRESHOLD}."
    elif d.agreement < AGREEMENT:
        d.reason = f"Only {d.agreement:.0%} of the voting weight agrees; {AGREEMENT:.0%} is needed."
    else:
        d.outcome = "TRADE"
        d.reason = f"Score {d.score:+.2f} with {d.agreement:.0%} agreement. Still needs the risk layer's approval."
    if d.outcome != "TRADE":
        d.exit_by = None
    return d
