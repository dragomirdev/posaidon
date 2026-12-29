"""Market regime label from 4-hour bars: trending, ranging, volatile or quiet."""
from __future__ import annotations

import pandas as pd

ADX_TREND = 25        # Wilder's usual line between trend and range
HIGH_VOL, LOW_VOL = 0.80, 0.20   # percentile of ATR against the look-back window


def to_4h(hourly: pd.DataFrame) -> pd.DataFrame:
    """Hourly bars (UTC index) to 4-hour bars. An unfinished last bar is dropped."""
    bars = hourly.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    if len(bars) and hourly.index[-1] < bars.index[-1] + pd.Timedelta(hours=3):
        bars = bars.iloc[:-1]
    return bars


def indicators(b: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    prev = b["close"].shift()
    tr = pd.concat([b["high"] - b["low"], (b["high"] - prev).abs(), (b["low"] - prev).abs()], axis=1).max(axis=1)
    up, down = b["high"].diff(), -b["low"].diff()
    plus = up.where((up > down) & (up > 0), 0.0)
    minus = down.where((down > up) & (down > 0), 0.0)

    def wilder(s):
        return s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()

    atr = wilder(tr)
    pdi, mdi = 100 * wilder(plus) / atr, 100 * wilder(minus) / atr
    dx = (100 * (pdi - mdi).abs() / (pdi + mdi)).fillna(0)
    return pd.DataFrame({"atr": atr, "plus_di": pdi, "minus_di": mdi, "adx": wilder(dx)})


def label(b: pd.DataFrame) -> dict:
    if len(b) < 60:
        raise ValueError(f"need 60 four-hour bars, have {len(b)}")
    ind = indicators(b)
    last = ind.iloc[-1]
    pct = float(ind["atr"].dropna().rank(pct=True).iloc[-1])
    window = b.tail(30)
    if pct >= HIGH_VOL:
        name = "volatile"
    elif last["adx"] >= ADX_TREND:
        name = "trending"
    elif pct <= LOW_VOL:
        name = "quiet"
    else:
        name = "ranging"
    hour = b.index[-1].hour
    return {
        "regime": name,
        "direction": "up" if last["plus_di"] > last["minus_di"] else "down",
        "adx": round(float(last["adx"]), 2),
        "atr": round(float(last["atr"]), 6),
        "atr_percentile": round(pct, 3),
        "range_width_30": round(float(window["high"].max() - window["low"].min()), 6),
        "session": "Asia" if hour < 8 else "London" if hour < 12 else "New York",
        "bars": len(b),
    }
