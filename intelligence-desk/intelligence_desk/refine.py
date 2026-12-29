"""Bronze to Silver to Gold for the 9 collectors. Plain code, no AI model.

Silver holds clean, checked facts. Gold holds what the GBP/USD strategies' voters read: one ready line per figure with the
changes worked out, the headlines that matter, the high-impact events and the market regime.
"""
from __future__ import annotations

import html
import json
import math
import re
from datetime import datetime, timedelta

SILVER = """record_id STRING, agent STRING, kind STRING, source STRING, series_id STRING, record_key STRING, region STRING,
 observed_at TIMESTAMP, value DOUBLE, unit STRING, title STRING, summary STRING, url STRING, detail STRING, known_at TIMESTAMP"""
REJECTED = """record_id STRING, agent STRING, source STRING, series_id STRING, record_key STRING, reason STRING,
 known_at TIMESTAMP"""
GOLD = """agent STRING, line_no INT, kind STRING, source STRING, series_id STRING, observed_at TIMESTAMP, value DOUBLE,
 unit STRING, text STRING, detail STRING, collector_ok_at TIMESTAMP, built_at TIMESTAMP"""


def columns(schema: str) -> list[str]:
    return [c.split()[0] for c in schema.split(",")]


# Plain names for series whose source gives none, or one that changes with the contract month.
NAMES = {
    "DFEDTARU": "Fed target range, upper", "DFEDTARL": "Fed target range, lower", "DFF": "Fed funds rate",
    "DGS2": "US 2-year yield", "DGS10": "US 10-year yield", "ECBDFR": "ECB deposit rate",
    "ICSA": "US initial jobless claims", "DCOILBRENTEU": "Brent spot price",
    "PCEPI": "US PCE price index", "PCEPILFE": "US core PCE price index",
    "BZ=F": "Brent crude oil future", "CL=F": "WTI crude oil future", "NG=F": "US natural gas future",
    "TTF=F": "Dutch TTF gas future", "GC=F": "Gold future", "DX-Y.NYB": "US dollar index", "GBPUSD=X": "GBP/USD",
}
UNITS = {"%": "percent", "m": "GBP million"}
INDEX_SERIES = {"CUSR0000SA0", "CUSR0000SA0L1E", "WPSFD4", "PCEPI", "PCEPILFE"}
# A figure outside these limits is a fault in the feed, not news.
LIMITS = {"GBPUSD=X": (0.9, 2.2), "^VIX": (5, 150), "DX-Y.NYB": (60, 170)}
PERCENT_LIMITS = (-25, 100)
REGIME_KEYS = {"regime", "direction", "adx", "atr", "atr_percentile", "range_width_30", "session"}

# Releases that can move GBP/USD within minutes.
HIGH_IMPACT = re.compile(
    r"^FOMC rate decision|^Bank of England rate decision|^UK Labour Market:|^Consumer price inflation, UK"
    r"|^GDP (monthly|first quarterly) estimate, UK|^Retail Sales; Great Britain"
    r"|^Employment Situation|^Consumer Price Index", re.I)
# The general news feed is mostly about other things. Only these headlines reach Gold.
RELEVANT = re.compile(
    r"\b(pound|sterling|dollar|currenc\w+|bank of england|federal reserve|the fed|central banks?|interest rates?|rate (cut|rise|hike)s?"
    r"|mortgage rates?|inflation|cost of living|prices? (rise|rises|fall|falls)|unemployment|jobless|jobs market|wages?|econom\w+"
    r"|recession|gdp|growth|budget|chancellor|treasury|borrowing|gilts?|bonds?|tax(es)?|tariffs?|trade (war|deal|talks)|sanctions"
    r"|oil|gas prices?|energy (prices?|bills?)|opec|ftse|stock markets?|shares (fall|rise|slump|surge)|wall street)\b", re.I)
HEADLINE_DAYS, HEADLINES = 21, 15


def tidy(text, limit: int) -> str | None:
    """Text written by strangers: entities decoded, tags and line breaks removed, capped."""
    text = html.unescape(html.unescape(str(text or "")))
    text = re.sub(r"</?[a-zA-Z][^<>]*>", " ", text)
    return re.sub(r"[<>\s]+", " ", text).strip()[:limit] or None


# ---- Bronze to Silver ----------------------------------------------------------------------------------------------
def clean(raw: dict, checked_at: datetime | None = None) -> tuple[dict | None, str | None]:
    """One Bronze row as a Silver row, or None and the reason it was refused."""
    try:
        payload = json.loads(raw["payload"] or "{}")
    except ValueError:
        return None, "the payload is not valid JSON"
    value, title = raw["value"], tidy(raw["title"], 300)
    if value is not None and not math.isfinite(value):
        value = None
    kind = ("event" if raw["agent"] == "event_calendar" else "regime" if raw["source"] == "derived"
            else "figure" if raw["unit"] or raw["value"] is not None else "headline")
    if raw["observed_at"] is None:
        return None, "no date"
    if kind in ("event", "headline") and not title:
        return None, f"{kind} without a title"
    if kind != "event" and raw["observed_at"] > (checked_at or raw["ingested_at"]) + timedelta(days=2):
        return None, "dated in the future"
    unit = UNITS.get(raw["unit"], raw["unit"])
    if raw["series_id"].startswith("^") or raw["series_id"] == "DX-Y.NYB":
        unit = "points"                       # Yahoo gives a currency for indices
    if kind == "figure":
        if value is None:
            return None, "figure without a value"
        low, high = LIMITS.get(raw["series_id"], PERCENT_LIMITS if unit == "percent" else (-math.inf, math.inf))
        if not low <= value <= high:
            return None, f"value {value:g} is outside {low:g} to {high:g}"
    if kind == "regime" and not (isinstance(payload, dict) and REGIME_KEYS <= payload.keys()
                                 and all(isinstance(payload[k], (int, float)) and math.isfinite(payload[k])
                                         for k in ("adx", "atr", "atr_percentile", "range_width_30"))):
        return None, "incomplete regime"
    return {
        "record_id": raw["record_id"], "agent": raw["agent"], "kind": kind, "source": raw["source"],
        "series_id": raw["series_id"], "record_key": raw["record_key"], "region": raw["region"],
        "observed_at": raw["observed_at"], "value": value, "unit": unit,
        "title": NAMES.get(raw["series_id"]) or title or raw["series_id"],
        "summary": tidy(payload.get("description") or payload.get("abstract"), 400) if kind == "headline" else None,
        "url": raw["url"], "detail": json.dumps({k: payload[k] for k in sorted(REGIME_KEYS)}) if kind == "regime" else None,
        "known_at": raw["ingested_at"]}, None


def to_silver(raws: list[dict]) -> tuple[list[dict], list[dict]]:
    good, bad = {}, {}
    for r in raws:
        row, why = clean(r)
        if row:
            good[row["record_id"]] = row
        else:
            bad[r["record_id"]] = {**{k: r[k] for k in ("record_id", "agent", "source", "series_id", "record_key")},
                                   "reason": why, "known_at": r["ingested_at"]}
    return list(good.values()), list(bad.values())


# ---- Silver to Gold ------------------------------------------------------------------------------------------------
def newest(rows: list[dict]) -> list[dict]:
    """The latest version of each record (a revision is a later row with the same key)."""
    best: dict = {}
    for r in rows:
        k = (r["agent"], r["source"], r["series_id"], r["record_key"])
        if k not in best or r["known_at"] > best[k]["known_at"]:
            best[k] = r
    return list(best.values())


def _fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 10000 else f"{x:,.5g}" if abs(x) < 10 else f"{x:,.2f}"


def figure_line(rows: list[dict]) -> str:
    """The newest figure of one series and how it changed, so that no AI model has to do arithmetic."""
    rows = sorted(rows, key=lambda r: r["observed_at"])
    last = rows[-1]
    out = f"{last['title']}: {_fmt(last['value'])} {last['unit'] or ''} ({last['observed_at']:%Y-%m-%d %H:%M})"
    signed = any(r["value"] <= 0 for r in rows)
    past = []
    for label, days, slack in (("day", 1, 3), ("week", 7, 4), ("month", 30, 10), ("3 months", 91, 20), ("year", 365, 20)):
        target = last["observed_at"] - timedelta(days=days)
        old = [r for r in rows[:-1] if target - timedelta(days=slack) <= r["observed_at"] <= target + timedelta(hours=1)
               or (days >= 30 and abs((r["observed_at"] - target).days) <= 2)]
        if not old:
            continue
        o = min(old, key=lambda r: abs(r["observed_at"] - target))
        ago = f"{label if label[0] == '3' else '1 ' + label} ago"
        change = last["value"] - o["value"]
        if last["unit"] == "percent":
            past.append(f"{change:+.2f} points vs {ago}")
        elif signed or not o["value"]:
            past.append(f"{_fmt(o['value'])} {ago}")
        else:
            past.append(f"{100 * change / o['value']:+.2f}% vs {ago}")
    if last["series_id"] in INDEX_SERIES and len(rows) >= 14:
        def yoy(i):
            month = rows[i]["observed_at"]
            base = [r for r in rows if (r["observed_at"].year, r["observed_at"].month) == (month.year - 1, month.month)]
            return 100 * (rows[i]["value"] / base[0]["value"] - 1) if base else None
        now, before = yoy(-1), yoy(-2)
        if now is not None:
            past.append(f"annual rate {now:.2f}%" + (f", {before:.2f}% the month before" if before is not None else ""))
    return out + ("; " + ", ".join(past) if past else "")


def regime_line(r: dict) -> str:
    p = json.loads(r["detail"])
    return (f"GBP/USD 4-hour regime: {p['regime']}, direction {p['direction']}, ADX {p['adx']}, "
            f"ATR {p['atr']} (percentile {p['atr_percentile']:.0%} of its range), "
            f"30-bar range width {p['range_width_30']}, session {p['session']} ({r['observed_at']:%Y-%m-%d %H:%M})")


def to_gold(silver: list[dict], collector_ok: dict[str, datetime], now: datetime) -> list[dict]:
    """`silver` as known at `now`. `collector_ok` is when each collector last succeeded; an agent without one gets no rows."""
    out = []
    for agent, ok_at in collector_ok.items():
        lines = []

        def add(r, text, detail=None):
            lines.append({"agent": agent, "line_no": len(lines) + 1, "kind": r["kind"], "source": r["source"],
                          "series_id": r["series_id"], "observed_at": r["observed_at"], "value": r["value"],
                          "unit": r["unit"], "text": text, "detail": detail, "collector_ok_at": ok_at, "built_at": now})

        groups: dict = {}
        for r in newest([r for r in silver if r["agent"] == agent and r["known_at"] <= now]):
            groups.setdefault((r["kind"], r["source"], r["series_id"]), []).append(r)
        for (kind, source, series), g in sorted(groups.items()):
            last = max(g, key=lambda r: r["observed_at"])
            if kind == "figure":
                add(last, figure_line(g))
            elif kind == "regime":
                add(last, regime_line(last), last["detail"])
            elif kind == "event":
                seen = {(r["observed_at"], r["title"]): r for r in g
                        if HIGH_IMPACT.search(r["title"]) and "time series" not in r["title"]
                        and r["observed_at"] >= now - timedelta(days=1)}
                for r in sorted(seen.values(), key=lambda r: r["observed_at"]):
                    add(r, r["title"][:90])
            else:
                recent = [r for r in g if now - timedelta(days=HEADLINE_DAYS) <= r["observed_at"] <= now]
                picked = [r for r in recent if agent != "news" or RELEVANT.search(f"{r['title']} {r['summary'] or ''}")]
                if recent and not picked:
                    add(max(recent, key=lambda r: r["observed_at"]),
                        f"[{series}] None of the {len(recent)} headlines of the last {HEADLINE_DAYS} days is about sterling, "
                        "the dollar or the economy")
                for r in sorted(picked, key=lambda r: r["observed_at"], reverse=True)[:HEADLINES]:
                    about = (r["summary"] or "")[:160]
                    add(r, f"[{series}, {r['observed_at']:%Y-%m-%d}] {r['title'][:140]}" + (f" | {about}" if about else ""))
        out += lines
    return out


# ---- The same steps on Databricks ----------------------------------------------------------------------------------
def run(spark, bronze: str, silver: str, gold: str, now: datetime) -> dict:
    """New Bronze rows go to Silver, then Gold is rebuilt. Safe to run again. Returns the counts and the Gold rows."""
    facts, refused, agent_facts = f"{silver}.intelligence_facts", f"{silver}.intelligence_rejected", f"{gold}.agent_facts"
    for schema in (silver, gold):
        spark.sql(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    for table, cols in ((facts, SILVER), (refused, REJECTED), (agent_facts, GOLD)):
        spark.sql(f"CREATE TABLE IF NOT EXISTS {table} ({cols}) USING DELTA")

    def fetch(query):
        return [_aware(r.asDict()) for r in spark.sql(query).collect()]

    raws = fetch(f"""SELECT record_id, agent, source, series_id, record_key, region, observed_at, value, unit, title, url,
                            payload, ingested_at FROM {bronze}.intelligence_raw b
                     WHERE NOT EXISTS (SELECT 1 FROM {facts} s WHERE s.record_id = b.record_id)
                       AND NOT EXISTS (SELECT 1 FROM {refused} x WHERE x.record_id = b.record_id)""")
    good, bad = to_silver(raws)
    for table, schema, rows in ((facts, SILVER, good), (refused, REJECTED, bad)):
        if rows:
            cols = columns(schema)
            spark.createDataFrame([tuple(r[c] for c in cols) for r in rows], schema).createOrReplaceTempView("cleaned")
            spark.sql(f"MERGE INTO {table} t USING cleaned s ON t.record_id = s.record_id WHEN NOT MATCHED THEN INSERT *")

    # 500 rows per series cover a year of daily figures and a month of hourly prices.
    known = fetch(f"""SELECT * FROM {facts}
                      QUALIFY row_number() OVER (PARTITION BY agent, source, series_id
                                                 ORDER BY observed_at DESC, known_at DESC) <= 500""")
    ok = {r["agent"]: r["at"] for r in fetch(f"""SELECT agent, max(finished_at) AS at FROM {bronze}.intelligence_runs
                                               WHERE status IN ('ok', 'partial') GROUP BY agent""")}
    rows = to_gold(known, ok, now)
    if not rows:
        raise RuntimeError(f"no facts for Gold: is {bronze}.intelligence_raw empty?")
    cols = columns(GOLD)
    spark.createDataFrame([tuple(r[c] for c in cols) for r in rows], GOLD).write.format("delta").mode("overwrite").saveAsTable(agent_facts)
    return {"new": len(raws), "silver": len(good), "rejected": len(bad), "gold": rows,
            "reasons": sorted({b["reason"] for b in bad})}


def _aware(row: dict) -> dict:
    """Spark hands out UTC times without a time zone."""
    from datetime import timezone
    return {k: v.replace(tzinfo=timezone.utc) if isinstance(v, datetime) and v.tzinfo is None else v for k, v in row.items()}


LAKEBASE_TABLE = """CREATE TABLE IF NOT EXISTS trading_live.agent_facts (
  agent text NOT NULL, line_no integer NOT NULL, kind text NOT NULL, source text NOT NULL, series_id text NOT NULL,
  observed_at timestamptz NOT NULL, value double precision, unit text, text text NOT NULL, detail text,
  collector_ok_at timestamptz NOT NULL, built_at timestamptz NOT NULL, PRIMARY KEY (agent, line_no))"""


def to_lakebase(conn, rows: list[dict]) -> None:
    """Replaces the live copy in one transaction, so a vote sees the old facts or the new ones, never a mix."""
    cols = columns(GOLD)
    with conn.transaction():
        conn.execute(LAKEBASE_TABLE)
        conn.execute("DELETE FROM trading_live.agent_facts")
        with conn.cursor() as cur:
            cur.executemany(f"INSERT INTO trading_live.agent_facts ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                            [tuple(r[c] for c in cols) for r in rows])
