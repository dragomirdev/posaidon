"""Turns Bronze rows into short, numbered evidence for each agent. All arithmetic is done here, not by the AI."""
from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
INDEX_SERIES = {"CUSR0000SA0", "CUSR0000SA0L1E", "WPSFD4", "PCEPI", "PCEPILFE"}
NAMES = {
    "DFEDTARU": "Fed target range, upper", "DFEDTARL": "Fed target range, lower", "DFF": "Fed funds rate",
    "DGS2": "US 2-year yield", "DGS10": "US 10-year yield", "ECBDFR": "ECB deposit rate",
    "ICSA": "US initial jobless claims", "DCOILBRENTEU": "Brent spot price",
    "PCEPI": "US PCE price index", "PCEPILFE": "US core PCE price index",
}
# Releases that can move GBP/USD within minutes.
HIGH_IMPACT = re.compile(
    r"^FOMC rate decision|^Bank of England rate decision|^UK Labour Market:|^Consumer price inflation, UK"
    r"|^GDP (monthly|first quarterly) estimate, UK|^Retail Sales; Great Britain"
    r"|^Employment Situation|^Consumer Price Index", re.I)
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
    return re.sub(r"[<>\s]+", " ", html.unescape(str(text or ""))).strip()[:limit]


def _fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 10000 else f"{x:,.5g}" if abs(x) < 10 else f"{x:,.2f}"


def _series_line(rows: list[dict]) -> str:
    rows = sorted(rows, key=lambda r: r["observed_at"])
    last = rows[-1]
    sid, unit = last["series_id"], last["unit"] or ""
    if sid.startswith("^"):
        unit = "points"          # Yahoo gives a currency for indices
    out = f"{NAMES.get(sid) or last['title'] or sid}: {_fmt(last['value'])} {unit} ({last['observed_at']:%Y-%m-%d %H:%M})"
    percentish = unit in ("percent", "%")
    signed = any(r["value"] <= 0 for r in rows)
    past = []
    for label, days, slack in (("day", 1, 3), ("week", 7, 4), ("month", 30, 10), ("3 months", 91, 20), ("year", 365, 20)):
        target = last["observed_at"] - timedelta(days=days)
        old = [r for r in rows[:-1] if target - timedelta(days=slack) <= r["observed_at"] <= target + timedelta(hours=1)
               or (days >= 30 and abs((r["observed_at"] - target).days) <= 2)]
        if not old:
            continue
        o = min(old, key=lambda r: abs(r["observed_at"] - target))
        change = last["value"] - o["value"]
        if percentish:
            past.append(f"{change:+.2f} points vs 1 {label} ago".replace("1 3 months", "3 months"))
        elif signed or not o["value"]:
            past.append(f"{_fmt(o['value'])} {label if label[0] == '3' else '1 ' + label} ago")
        else:
            past.append(f"{100 * change / o['value']:+.2f}% vs 1 {label} ago".replace("1 3 months", "3 months"))
    if sid in INDEX_SERIES and len(rows) >= 14:
        def yoy(i):
            month = rows[i]["observed_at"]
            base = [r for r in rows if (r["observed_at"].year, r["observed_at"].month) == (month.year - 1, month.month)]
            return 100 * (rows[i]["value"] / base[0]["value"] - 1) if base else None
        now, before = yoy(-1), yoy(-2)
        if now is not None and before is not None:
            past.append(f"annual rate {now:.2f}%, {before:.2f}% the month before")
    return out + ("; " + ", ".join(past) if past else "")


def newest(rows: list[dict]) -> list[dict]:
    """The latest version of each record (a revision is a later row with the same key)."""
    best: dict = {}
    for r in rows:
        k = (r["source"], r["series_id"], r["record_key"])
        if k not in best or r["ingested_at"] > best[k]["ingested_at"]:
            best[k] = r
    return list(best.values())


def events(rows: list[dict]) -> list[dict]:
    """High-impact events, one entry per date and title."""
    seen = {}
    for r in rows:
        if r["agent"] == "event_calendar" and HIGH_IMPACT.search(clean(r["title"], 200)) \
                and "time series" not in (r["title"] or ""):
            seen[(r["observed_at"], r["title"])] = r
    return sorted(seen.values(), key=lambda r: r["observed_at"])


def build(agent: str, rows: list[dict], last_ok: datetime | None, now: datetime) -> Evidence:
    """`rows` are this agent's Bronze rows known at `now`; `last_ok` is its collector's last good run."""
    ev = Evidence(agent)
    limit = STALE_RUN.get(agent, 6)
    if not rows or last_ok is None:
        ev.stale = "no data in Bronze"
        return ev
    age = (now - last_ok).total_seconds() / 3600
    if age > limit:
        ev.stale = f"the collector last succeeded {age:.0f} h ago (limit {limit} h)"
        return ev
    rows = newest(rows)

    if agent == "event_calendar":
        for r in events(rows):
            wait = (r["observed_at"] - now).total_seconds() / 3600
            if -1 <= wait <= 24 * 45:
                ev.lines.append(f"{clean(r['title'], 90)} at {r['observed_at']:%a %Y-%m-%d %H:%M} UTC, in {wait:.0f} hours")
        ev.lines = ev.lines[:12]
        if not any(r["source"] == "bls" for r in rows):
            ev.warnings.append("US payrolls and CPI dates are not in the calendar, so no window protects this trade from them")
            ev.lines.append("WARNING: the dates of US payrolls and US CPI are unknown to this desk")
        return ev

    if agent in STALE_BAR:
        latest = max(r["observed_at"] for r in rows)
        gap = open_market_hours(latest, now)
        if gap > STALE_BAR[agent]:
            ev.stale = f"the newest figure is {gap:.0f} open-market hours old (limit {STALE_BAR[agent]})"
            return ev

    groups: dict = {}
    for r in rows:
        groups.setdefault((r["source"], r["series_id"]), []).append(r)
    for (source, _), g in groups.items():
        if source == "derived":
            r = max(g, key=lambda r: r["observed_at"])
            p = json.loads(r["payload"])
            ev.lines.append(
                f"GBP/USD 4-hour regime: {p['regime']}, direction {p['direction']}, ADX {p['adx']}, "
                f"ATR {p['atr']} (percentile {p['atr_percentile']:.0%} of its range), "
                f"30-bar range width {p['range_width_30']}, session {p['session']} ({r['observed_at']:%Y-%m-%d %H:%M})")
        elif any(r["value"] is not None for r in g):
            ev.lines.append(_series_line([r for r in g if r["value"] is not None]))
        else:
            recent = [r for r in g if r["observed_at"] and now - timedelta(days=21) <= r["observed_at"] <= now]
            for r in sorted(recent, key=lambda r: r["observed_at"], reverse=True)[:15]:
                about = clean(r.get("description"), 160)
                ev.lines.append(f"[{r['series_id']}, {r['observed_at']:%Y-%m-%d}] {clean(r['title'], 140)}"
                                + (f" | {about}" if about else ""))
    if not ev.lines:
        ev.stale = "nothing recent enough to judge"
    return ev
