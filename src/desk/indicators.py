"""
indicators.py – the one feature calculation for live trading and backtests

Purpose
    Calculates the Gold features from clean bars: EMA 5, 8 and 13,
    ATR 14, ADX 14 with +DI and -DI, and the session flag. 11_features.py uses
    it to fill the Gold table (posaidon.gold.features_5m, features_1h, ...), which feeds both the backtests and,
    through the synced table, the live session. Because there is only one
    calculation, the live numbers are the tested numbers. Works for every
    timeframe in timeframes.py.

Conventions
    - EMA uses the standard smoothing 2 / (n + 1), started from the first bar.
    - ATR and ADX use Wilder's smoothing (alpha = 1 / n).
    - Input bars are sorted by time and belong to one instrument.

Requires
    pandas, numpy (both included in Databricks runtimes)
"""
import numpy as np
import pandas as pd

from timeframes import in_session


# -----------------------------------------------------------------------------
# ema
# Exponential moving average of a price series.
#
# Parameters
#   series : the prices, oldest first (usually the close)
#   n      : the period, for example 5, 8 or 13
#
# Returns
#   A series of the same length with the EMA values.
# -----------------------------------------------------------------------------
def ema(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(span=n, adjust=False).mean()


# -----------------------------------------------------------------------------
# wilder
# Wilder's smoothing, used by ATR and ADX. It is an exponential average with
# alpha = 1 / n.
#
# Parameters
#   series : the values to smooth, oldest first
#   n      : the period, for example 14
#
# Returns
#   A series of the same length with the smoothed values.
# -----------------------------------------------------------------------------
def wilder(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(alpha=1.0 / n, adjust=False).mean()


# -----------------------------------------------------------------------------
# atr
# Average True Range: the typical size of a bar, including gaps between bars.
# Used for the stop loss (2.5 x ATR).
#
# Parameters
#   high, low, close : price series of the same length, oldest first
#   n                : the period, 14 in the live strategy
#
# Returns
#   A series with the ATR in price units (0.00120 = 12 pips on GBP/USD).
# -----------------------------------------------------------------------------
def atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    true_range = pd.concat([high - low,
                            (high - prev_close).abs(),
                            (low - prev_close).abs()], axis=1).max(axis=1)
    return wilder(true_range, n)


# -----------------------------------------------------------------------------
# adx
# Average Directional Index with its two direction lines. ADX measures trend
# strength (above 20-25 = trending); +DI above -DI means the up-moves dominate.
#
# Parameters
#   high, low, close : price series of the same length, oldest first
#   n                : the period, 14 in the live strategy
#
# Returns
#   A tuple (adx, plus_di, minus_di) of series; the DI lines are in percent.
# -----------------------------------------------------------------------------
def adx(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14):
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
                        index=high.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
                         index=high.index)
    smoothed_tr = atr(high, low, close, n)
    plus_di = 100 * wilder(plus_dm, n) / smoothed_tr
    minus_di = 100 * wilder(minus_dm, n) / smoothed_tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return wilder(dx.fillna(0), n), plus_di, minus_di


# -----------------------------------------------------------------------------
# add_features
# Adds every Gold feature column to a frame of bars for one instrument.
#
# Parameters
#   bars      : DataFrame with instrument, bar_ts (UTC), open, high, low,
#               close, sorted by bar_ts
#   timeframe : the bars' timeframe, for example "5m" or "1h"; decides the
#               session flag
#
# Returns
#   A new DataFrame with the input columns plus ema_5, ema_8, ema_13, atr_14,
#   adx_14, plus_di, minus_di and session_flag.
# -----------------------------------------------------------------------------
def add_features(bars: pd.DataFrame, timeframe: str = "5m") -> pd.DataFrame:
    df = bars.sort_values("bar_ts").reset_index(drop=True).copy()
    for col in ("open", "high", "low", "close"):
        df[col] = df[col].astype(float)
    df["ema_5"] = ema(df["close"], 5)
    df["ema_8"] = ema(df["close"], 8)
    df["ema_13"] = ema(df["close"], 13)
    df["atr_14"] = atr(df["high"], df["low"], df["close"], 14)
    df["adx_14"], df["plus_di"], df["minus_di"] = adx(df["high"], df["low"], df["close"], 14)
    ts = pd.to_datetime(df["bar_ts"], utc=True)
    df["session_flag"] = [in_session(t, timeframe) for t in ts]
    return df
