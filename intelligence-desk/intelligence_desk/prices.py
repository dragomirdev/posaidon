"""GBP/USD hourly prices for the strategies: Bronze to Silver to Gold. Plain code.

The market regime collector already brings the last 48 hourly bars into Bronze every hour, so a normal run fetches nothing.
Only the first run, or one after a long pause, asks Yahoo for about 2 years of history. That goes through Bronze as well.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

SYMBOL, INSTRUMENT = "GBPUSD=X", "GBPUSD"
HISTORY = timedelta(days=600)       # the back-tests want at least this much
GAP = timedelta(hours=72)           # longer than a weekend: bars are missing
LOW, HIGH = 0.9, 2.2                # a price outside is a fault in the feed
BARS = """instrument STRING, bar_ts TIMESTAMP, open DECIMAL(10,5), high DECIMAL(10,5), low DECIMAL(10,5), close DECIMAL(10,5),
 volume BIGINT, source STRING, is_complete BOOLEAN"""
RAW = "ingest_ts TIMESTAMP, source STRING, symbol STRING, payload STRING"
GOLD = "bar_ts TIMESTAMP, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE"


def check(at: datetime, bar: dict, now: datetime) -> tuple[float, ...] | None:
    """Open, high, low and close of a finished hourly bar that can be trusted, or None."""
    try:
        o, h, l, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
    except (KeyError, TypeError, ValueError):
        return None
    if at.minute or at.second or at + timedelta(hours=1) > now or not all(LOW <= x <= HIGH for x in (o, h, l, c)):
        return None
    return o, max(o, h, l, c), min(o, h, l, c), c       # Yahoo's high can sit a hair below the open


def needs_history(first: datetime | None, last: datetime | None, new: list[datetime], now: datetime) -> bool:
    return first is None or first > now - HISTORY or bool(new) and min(new) > last + GAP


def history(now: datetime) -> list[tuple[datetime, dict]]:
    from .core import Http
    r = Http().get(f"https://query1.finance.yahoo.com/v8/finance/chart/{SYMBOL}", params={"interval": "1h", "range": "729d"})
    result = r.json()["chart"]["result"][0]
    q = result["indicators"]["quote"][0]
    return [(datetime.fromtimestamp(ts, timezone.utc), {k: q[k][i] for k in ("open", "high", "low", "close")})
            for i, ts in enumerate(result["timestamp"])]


def run(spark, bronze: str, silver: str, gold: str, now: datetime, fetch=history) -> str:
    raw, bars, strategy_bars = f"{bronze}.fx_bars_raw", f"{silver}.fx_bars_1h", f"{gold}.strategy_bars_1h"
    for table, cols in ((raw, RAW), (bars, BARS), (strategy_bars, GOLD)):
        spark.sql(f"CREATE TABLE IF NOT EXISTS {table} ({cols}) USING DELTA")

    def utc(t):
        return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t

    # 1. Bronze: the bars the collector has brought that Silver does not have yet
    new = [(utc(r.observed_at), json.loads(r.payload)) for r in spark.sql(f"""
        SELECT b.observed_at, b.payload FROM {bronze}.intelligence_raw b
        WHERE b.agent = 'market_regime' AND b.source = 'yahoo' AND b.series_id = '{SYMBOL}'
          AND NOT EXISTS (SELECT 1 FROM {bars} s WHERE s.instrument = '{INSTRUMENT}' AND s.is_complete AND s.bar_ts = b.observed_at)
        ORDER BY b.ingested_at""").collect()]
    first, last = spark.sql(f"SELECT min(bar_ts), max(bar_ts) FROM {bars} WHERE instrument = '{INSTRUMENT}' AND is_complete").first()
    fetched = 0
    if needs_history(utc(first), utc(last), [at for at, _ in new], now):
        old = fetch(now)
        fetched = len(old)
        spark.createDataFrame([(now, "yahoo_finance", INSTRUMENT, json.dumps({"bar_ts": at.isoformat(), **bar})) for at, bar in old],
                              RAW).write.mode("append").saveAsTable(raw)
        new = old + new

    # 2. Silver: checked, finished bars. A finished bar is never changed again.
    good = {at: ohlc for at, bar in new if (ohlc := check(at, bar, now))}
    if good:
        rows = [(INSTRUMENT, at, *ohlc) for at, ohlc in good.items()]
        spark.createDataFrame(rows, "instrument STRING, bar_ts TIMESTAMP, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE"
                              ).createOrReplaceTempView("new_hours")
        prices = ", ".join(f"CAST({c} AS DECIMAL(10,5)) AS {c}" for c in ("open", "high", "low", "close"))
        spark.sql(f"""MERGE INTO {bars} t USING (SELECT instrument, bar_ts, {prices} FROM new_hours) s
            ON t.instrument = s.instrument AND t.bar_ts = s.bar_ts
            WHEN MATCHED AND NOT t.is_complete THEN UPDATE SET open = s.open, high = s.high, low = s.low, close = s.close, is_complete = true
            WHEN NOT MATCHED THEN INSERT (instrument, bar_ts, open, high, low, close, volume, source, is_complete)
              VALUES (s.instrument, s.bar_ts, s.open, s.high, s.low, s.close, 0, 'yahoo_finance', true)""")

    # 3. Gold: what the strategies trade and back-test on
    spark.sql(f"""MERGE INTO {strategy_bars} t
        USING (SELECT bar_ts, CAST(open AS DOUBLE) AS open, CAST(high AS DOUBLE) AS high, CAST(low AS DOUBLE) AS low,
                      CAST(close AS DOUBLE) AS close FROM {bars} WHERE instrument = '{INSTRUMENT}' AND is_complete) s
        ON t.bar_ts = s.bar_ts WHEN NOT MATCHED THEN INSERT *""")
    n, newest = spark.sql(f"SELECT count(*), max(bar_ts) FROM {strategy_bars}").first()
    return (f"prices: {len(good)} new hourly bars, {len({at for at, _ in new}) - len(good)} refused"
            + (f", {fetched} from history" if fetched else "") + f"; {n} in Gold, the newest starts {newest} UTC")
