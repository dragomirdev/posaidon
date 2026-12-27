"""
timeframes.py – the chart timeframes the desk can run on

Purpose
    One table of everything that depends on the bar length, so the whole desk
    can run on 5-minute, 15-minute, 1-hour, 4-hour or daily bars by changing a
    single setting (the bundle variable `timeframe`). Longer bars mean far
    fewer job runs and data-feed calls: useful for the initial setup and for
    staying inside the free Databricks account's limits.

What depends on the timeframe
    - the Silver and Gold table names (fx_bars_5m, features_1h, ...)
    - which bars are complete, and which bar has just closed
    - the trading session: intraday bars (5m, 15m, 1h) must lie inside
      09:30-17:00 New York; 4h and daily bars only need to close on a weekday
    - the end-of-session rule: intraday trades close at 17:00 New York; 4h
      and daily trades close on the last bar before the weekend
    - the job schedule (see SCHEDULES, copied into databricks.yml)

Rule
    A strategy version declares its own timeframe, and the desk only trades a
    version whose timeframe matches the desk's. Stops and targets tuned for
    5-minute bars are not valid on a daily chart.
"""
from datetime import datetime

import pandas as pd

NEW_YORK = "America/New_York"

# timeframe -> bar length in minutes
MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
INTRADAY = {"5m", "15m", "1h"}

# timeframe -> (Quartz schedule, time zone, job runs per weekday); copy into databricks.yml
SCHEDULES = {
    "5m":  ("30 0/5 9-17 ? * MON-FRI", "America/New_York", 108),
    "15m": ("30 0/15 9-17 ? * MON-FRI", "America/New_York", 36),
    "1h":  ("30 0 9-17 ? * MON-FRI", "America/New_York", 9),
    "4h":  ("30 0 0/4 ? * MON-FRI", "UTC", 6),
    "1d":  ("30 5 17 ? * MON-FRI", "America/New_York", 1),
}


# -----------------------------------------------------------------------------
# check
# Makes sure a timeframe is one the desk supports.
#
# Parameters
#   timeframe : the timeframe code, for example "1h"
#
# Returns
#   The same code. Raises ValueError for an unknown timeframe.
# -----------------------------------------------------------------------------
def check(timeframe: str) -> str:
    if timeframe not in MINUTES:
        raise ValueError(f"unknown timeframe {timeframe!r}; use one of {sorted(MINUTES)}")
    return timeframe


# -----------------------------------------------------------------------------
# bar_length
# The duration of one bar.
#
# Parameters
#   timeframe : the timeframe code
#
# Returns
#   A pandas Timedelta, for example 1 hour for "1h".
# -----------------------------------------------------------------------------
def bar_length(timeframe: str) -> pd.Timedelta:
    return pd.Timedelta(minutes=MINUTES[check(timeframe)])


# -----------------------------------------------------------------------------
# bars_table / features_table
# The Silver and Gold table names for a timeframe. Each timeframe has its own
# tables, so bars of different lengths are never mixed.
#
# Parameters
#   timeframe : the timeframe code
#
# Returns
#   The full table name, for example posaidon.gold.features_1h.
# -----------------------------------------------------------------------------
def bars_table(timeframe: str) -> str:
    return f"posaidon.silver.fx_bars_{check(timeframe)}"


def features_table(timeframe: str) -> str:
    return f"posaidon.gold.features_{check(timeframe)}"


# -----------------------------------------------------------------------------
# on_boundary
# Tells whether a bar's open time lies on the timeframe's grid. Intraday and
# 4-hour bars are aligned to UTC; daily bars follow the data feed's own
# convention, so they are not checked.
#
# Parameters
#   bar_ts    : the bar's open time (UTC)
#   timeframe : the timeframe code
#
# Returns
#   True if the bar is correctly aligned.
# -----------------------------------------------------------------------------
def on_boundary(bar_ts: pd.Timestamp, timeframe: str) -> bool:
    if timeframe == "1d":
        return True
    return int(bar_ts.timestamp()) % (MINUTES[timeframe] * 60) == 0


# -----------------------------------------------------------------------------
# in_session
# Tells whether a bar may be traded. Intraday bars must lie wholly inside the
# New York session; 4-hour and daily bars must close on a weekday in New York.
#
# Parameters
#   bar_ts    : the bar's open time in UTC (timezone-aware Timestamp)
#   timeframe : the timeframe code
#   start     : session start in New York time, "HH:MM" (intraday only)
#   end       : session end in New York time, "HH:MM" (intraday only)
#
# Returns
#   True if the bar is inside the trading session.
# -----------------------------------------------------------------------------
def in_session(bar_ts: pd.Timestamp, timeframe: str = "5m",
               start: str = "09:30", end: str = "17:00") -> bool:
    length = bar_length(timeframe)
    if timeframe not in INTRADAY:
        return (bar_ts + length).tz_convert(NEW_YORK).weekday() < 5
    local = bar_ts.tz_convert(NEW_YORK)
    if local.weekday() >= 5:
        return False
    open_ = local.normalize() + pd.Timedelta(hours=int(start[:2]), minutes=int(start[3:]))
    close_ = local.normalize() + pd.Timedelta(hours=int(end[:2]), minutes=int(end[3:]))
    return open_ <= local and local + length <= close_


# -----------------------------------------------------------------------------
# last_closed_bar
# Works out the open time of the bar that has just closed. Used for the
# intraday and 4-hour timeframes; on the daily chart the decision service
# simply takes the newest complete bar.
#
# Parameters
#   now       : the current time (UTC)
#   timeframe : the timeframe code
#
# Returns
#   The open time (UTC) of the most recent bar whose time has ended.
# -----------------------------------------------------------------------------
def last_closed_bar(now: datetime, timeframe: str) -> pd.Timestamp:
    length = bar_length(timeframe)
    return pd.Timestamp(now).floor(length) - length


# -----------------------------------------------------------------------------
# backfill_start
# How far back the first data load must reach so the indicators have settled
# (about 500 bars).
#
# Parameters
#   now       : the current time (UTC)
#   timeframe : the timeframe code
#
# Returns
#   The time to fetch bars from on the first run.
# -----------------------------------------------------------------------------
def backfill_start(now: datetime, timeframe: str) -> datetime:
    return (pd.Timestamp(now) - 500 * bar_length(timeframe)).to_pydatetime()
