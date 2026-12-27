# Databricks notebook source
"""
10_bars_ingest.py – GBP/USD bars into Bronze and Silver

Purpose
    First task of the desk job. Fetches the latest bars of the desk's
    timeframe (5m, 15m, 1h, 4h or 1d) from the data feed, stores every
    message unchanged in posaidon.bronze.fx_bars_raw, then adds the bars that
    pass the quality rules to the timeframe's Silver table, for example
    posaidon.silver.fx_bars_1h.

Data quality rules (a failing bar is dropped and counted)
    - open, high, low and close must all be present
    - high must be at least the low, and contain the open and the close
    - bar_ts must be on the timeframe's grid and not in the future
    A bar is marked is_complete once its time has ended; incomplete bars are
    stored but never used for features.

Connect your feed
    fetch_bars() is the only function that knows your data provider.
    By default it uses Yahoo Finance (ticker GBPUSD=X), which the free
    Databricks account can reach. Yahoo data is free, delayed and unofficial:
    fine for a demo and paper trading, not for real money. To use your own
    provider, set data_source to anything else and fill in _fetch_custom().

Parameters (job widgets)
    timeframe   : the desk's timeframe: 5m, 15m, 1h, 4h or 1d
    data_source : yahoo (default) or custom
"""
# COMMAND ----------
# MAGIC %pip install -q yfinance

# COMMAND ----------
import json
from datetime import datetime, timedelta, timezone

from pyspark.sql import functions as F

import timeframes

CATALOG = "posaidon"
INSTRUMENT = "GBPUSD"
SOURCE = "market_data_feed"                  # name of your data feed (set below)
TIMEFRAME = timeframes.check(dbutils.widgets.get("timeframe"))
dbutils.widgets.text("data_source", "yahoo")
DATA_SOURCE = dbutils.widgets.get("data_source").strip().lower()
if DATA_SOURCE == "yahoo":
    SOURCE = "yahoo_finance"
BARS_TABLE = timeframes.bars_table(TIMEFRAME)
BAR_SECONDS = timeframes.MINUTES[TIMEFRAME] * 60
NOW = datetime.now(timezone.utc)
spark.conf.set("spark.sql.session.timeZone", "UTC")


# -----------------------------------------------------------------------------
# fetch_bars
# Gets bars for one instrument from your market data provider. This is the
# only provider-specific code: connect your feed's API here.
#
# Parameters
#   symbol    : instrument as the provider names it, for example "GBPUSD"
#   since     : fetch bars that open at or after this time (UTC)
#   timeframe : bar length: 5m, 15m, 1h, 4h or 1d (map it to your provider's
#               interval names)
#
# Returns
#   A list of dicts, one per bar, each with bar_ts (ISO 8601 UTC), open, high,
#   low, close and volume, exactly as the provider sent them.
# -----------------------------------------------------------------------------
def fetch_bars(symbol: str, since: datetime, timeframe: str) -> list[dict]:
    if DATA_SOURCE == "yahoo":
        return _fetch_yahoo(symbol, since, timeframe)
    return _fetch_custom(symbol, since, timeframe)


# -----------------------------------------------------------------------------
# _fetch_yahoo
# Default feed for the demo: Yahoo Finance through the yfinance package.
# Yahoo keeps about 60 days of 5- and 15-minute bars and about 730 days of
# hourly bars; 4-hour bars are built from hourly bars on the UTC 4-hour grid.
# FX volume from Yahoo is always 0.
# -----------------------------------------------------------------------------
YAHOO_INTERVAL = {"5m": "5m", "15m": "15m", "1h": "1h", "4h": "1h", "1d": "1d"}
YAHOO_MAX_DAYS = {"5m": 59, "15m": 59, "1h": 729, "4h": 729, "1d": 3650}


def _fetch_yahoo(symbol: str, since: datetime, timeframe: str) -> list[dict]:
    import yfinance as yf
    start = max(since, NOW - timedelta(days=YAHOO_MAX_DAYS[timeframe]))
    raw = yf.download(f"{symbol}=X", start=start, interval=YAHOO_INTERVAL[timeframe],
                      auto_adjust=False, progress=False)
    if raw.empty:
        return []
    if hasattr(raw.columns, "levels"):                 # newer yfinance: (field, ticker)
        raw.columns = raw.columns.get_level_values(0)
    df = raw.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
    df.index = df.index.tz_localize("UTC") if df.index.tz is None else df.index.tz_convert("UTC")
    if timeframe == "4h":
        df = df.resample("4h", origin="epoch", label="left", closed="left").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return [{"bar_ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "open": float(r.open),
             "high": float(r.high), "low": float(r.low), "close": float(r.close), "volume": 0}
            for ts, r in df.iterrows() if ts.to_pydatetime() >= since]


# -----------------------------------------------------------------------------
# _fetch_custom
# Your own market data provider. Same contract as fetch_bars().
# -----------------------------------------------------------------------------
def _fetch_custom(symbol: str, since: datetime, timeframe: str) -> list[dict]:
    raise NotImplementedError("Connect your market data provider in _fetch_custom()")


# -----------------------------------------------------------------------------
# last_bar_ts
# Finds the newest bar already stored, so each run fetches only what is new.
#
# Parameters
#   none
#
# Returns
#   The bar_ts of the newest complete bar in Silver or, if the table is
#   empty, a start about 500 bars back so the indicators can settle.
# -----------------------------------------------------------------------------
def last_bar_ts() -> datetime:
    row = (spark.table(BARS_TABLE)
           .where(F.col("instrument") == INSTRUMENT).where("is_complete")
           .agg(F.max("bar_ts").alias("ts")).first())
    if row["ts"] is None:
        return timeframes.backfill_start(NOW, TIMEFRAME)
    return row["ts"].replace(tzinfo=timezone.utc)


# ---- 1. Bronze: every message, unchanged ------------------------------------
since = last_bar_ts()                       # re-fetch the last bar: it may have been incomplete
messages = fetch_bars(INSTRUMENT, since, TIMEFRAME)
if not messages:
    dbutils.notebook.exit("no new bars")

spark.createDataFrame([
    {"ingest_ts": NOW, "source": SOURCE, "symbol": INSTRUMENT, "payload": json.dumps(m)}
    for m in messages
]).write.mode("append").saveAsTable(f"{CATALOG}.bronze.fx_bars_raw")

# ---- 2. Silver: quality rules, then upsert ----------------------------------
bars = (spark.createDataFrame([{"payload": json.dumps(m)} for m in messages])
    .select(F.from_json("payload",
        "bar_ts string, open double, high double, low double, close double, volume long").alias("b"))
    .select(
        F.lit(INSTRUMENT).alias("instrument"),
        F.to_timestamp("b.bar_ts").alias("bar_ts"),
        *[F.col(f"b.{c}").cast("decimal(10,5)").alias(c) for c in ("open", "high", "low", "close")],
        F.col("b.volume").alias("volume"),
        F.lit(SOURCE).alias("source")))

valid = (F.col("open").isNotNull() & F.col("high").isNotNull()
         & F.col("low").isNotNull() & F.col("close").isNotNull()
         & (F.col("high") >= F.col("low"))
         & (F.col("high") >= F.greatest("open", "close"))
         & (F.col("low") <= F.least("open", "close"))
         & ((F.unix_timestamp("bar_ts") % BAR_SECONDS == 0) | F.lit(TIMEFRAME == "1d"))
         & (F.col("bar_ts") <= F.lit(NOW)))

good = (bars.where(valid)
        .withColumn("is_complete",
                    F.unix_timestamp("bar_ts") + BAR_SECONDS <= F.lit(int(NOW.timestamp())))
        .dropDuplicates(["instrument", "bar_ts"]))
rejected = bars.count() - good.count()

good.createOrReplaceTempView("new_bars")
spark.sql(f"""
    MERGE INTO {BARS_TABLE} t
    USING new_bars s
    ON t.instrument = s.instrument AND t.bar_ts = s.bar_ts
    WHEN MATCHED AND NOT t.is_complete THEN UPDATE SET
        open = s.open, high = s.high, low = s.low, close = s.close,
        volume = s.volume, is_complete = s.is_complete
    WHEN NOT MATCHED THEN INSERT
        (instrument, bar_ts, open, high, low, close, volume, source, is_complete)
        VALUES (s.instrument, s.bar_ts, s.open, s.high, s.low, s.close, s.volume, s.source, s.is_complete)
""")
print(f"{good.count()} bars upserted, {rejected} rejected by the quality rules")
