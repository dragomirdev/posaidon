"""Numbers the Gold facts as evidence for each agent, and refuses what is out of date. The cleaning and the arithmetic were
done on the way from Bronze to Gold, in intelligence-desk/intelligence_desk/refine.py."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
WINDOW = timedelta(minutes=15)      # Part 2: 15 minutes either side
STALE_RUN = {"employment": 72, "inflation": 72, "government_fiscal": 72, "monetary_policy": 72,
             "event_calendar": 72}  # hours since the collector last succeeded; the market agents get 6
STALE_BAR = {"market_regime": 12, "market_sentiment": 30, "oil_energy": 30}  # open-market hours


@dataclass
class Evidence:
    agent: str
    lines: list[str] = field(default_factory=list)   # "E1 ...", "E2 ..."
    stale: str | None = None                         # why the agent must abstain
    warnings: list[str] = field(default_factory=list)

    def text(self) -> str:
        return "\n".join(f"E{i} {x}" for i, x in enumerate(self.lines, 1))


def open_market_hours(start: datetime, end: datetime) -> float:
    """Hours between two moments, leaving out the FX weekend (Friday 22:00 to Sunday 22:00 UTC)."""
    if end <= start:
        return 0.0
    closed = 0.0
    day = (start - timedelta(days=7)).replace(hour=22, minute=0, second=0, microsecond=0)
    while day <= end:
        if day.weekday() == 4:
            overlap = min(end, day + timedelta(hours=48)) - max(start, day)
            closed += max(0.0, overlap.total_seconds())
        day += timedelta(days=1)
    return ((end - start).total_seconds() - closed) / 3600


def market_open(now: datetime) -> bool:
    return open_market_hours(now - timedelta(minutes=1), now) > 0


def clean(text, limit: int) -> str:
    """Text written by strangers: one line, no angle brackets, capped."""
    return re.sub(r"[<>\s]+", " ", str(text or "")).strip()[:limit]


def events(facts: list[dict]) -> list[dict]:
    """High-impact events, earliest first. Gold holds no other kind."""
    return sorted((f for f in facts if f["kind"] == "event"), key=lambda f: f["observed_at"])


def build(agent: str, facts: list[dict], now: datetime) -> Evidence:
    """`facts` are this agent's rows of the Gold table agent_facts, or of its live copy in Lakebase."""
    ev = Evidence(agent)
    limit = STALE_RUN.get(agent, 6)
    if not facts:
        ev.stale = "no facts in Gold"
        return ev
    age = (now - max(f["collector_ok_at"] for f in facts)).total_seconds() / 3600
    if age > limit:
        ev.stale = f"the collector last succeeded {age:.0f} h ago (limit {limit} h)"
        return ev

    if agent == "event_calendar":
        for f in events(facts):
            wait = (f["observed_at"] - now).total_seconds() / 3600
            if -1 <= wait <= 24 * 45:
                ev.lines.append(f"{f['text']} at {f['observed_at']:%a %Y-%m-%d %H:%M} UTC, in {wait:.0f} hours")
        ev.lines = ev.lines[:12]
        if not any(f["source"] == "bls" for f in facts):
            ev.warnings.append("US payrolls and CPI dates are not in the calendar, so no window protects this trade from them")
            ev.lines.append("WARNING: the dates of US payrolls and US CPI are unknown to this desk")
        return ev

    if agent in STALE_BAR:
        gap = open_market_hours(max(f["observed_at"] for f in facts), now)
        if gap > STALE_BAR[agent]:
            ev.stale = f"the newest figure is {gap:.0f} open-market hours old (limit {STALE_BAR[agent]})"
            return ev
    ev.lines = [clean(f["text"], 400) for f in sorted(facts, key=lambda f: f["line_no"])]
    return ev
