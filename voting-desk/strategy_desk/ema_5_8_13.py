"""EMA 5/8/13 on 1-hour candles, version 6: the first candle that lies wholly on one side of all 3 averages.

posaidon's own desk (src/desk/rules.py) has the older versions 3 and 4, which enter and trail differently.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .bars import HOUR, wilder
from .signal import Signal

PIP = 0.0001
TRAIL_FROM, TRAIL_BY = 20, 10 + 1.5       # 10 pips behind the best close, and 1.5 for the spread


def signals(b: pd.DataFrame, open_from=7, open_to=17, look_back=15, atr_stop=2.5, min_stop=35, target=35,
            trail_from=TRAIL_FROM) -> list[Signal]:
    """The candle must close between open_from and open_to (UTC hours), and not beyond the range of the last `look_back`
    candles. The stop is atr_stop x ATR(14), but at least min_stop pips. The target is in pips."""
    c, prev = b["close"], b["close"].shift()
    ema = pd.concat([c.ewm(span=n, adjust=False, min_periods=n).mean() for n in (5, 8, 13)], axis=1, keys=(5, 8, 13))
    atr = wilder(pd.concat([b["high"] - b["low"], (b["high"] - prev).abs(), (b["low"] - prev).abs()], axis=1).max(axis=1), 14)
    above, below = b["low"] > ema.max(axis=1), b["high"] < ema.min(axis=1)
    end = b.index + HOUR
    minute = end.hour * 60 + end.minute
    allowed = (end.weekday < 5) & (minute >= open_from * 60) & (minute <= open_to * 60) & (np.arange(len(b)) > look_back + 14)
    chasing_up = c > b["high"].rolling(look_back).max().shift()
    chasing_down = c < b["low"].rolling(look_back).min().shift()
    out = []
    for s, whole, chasing in ((1, above, chasing_up), (-1, below, chasing_down)):
        for i in np.flatnonzero(whole & ~whole.shift(fill_value=False) & ~chasing & allowed):
            close, risk = c.iloc[i], max(atr_stop * atr.iloc[i], min_stop * PIP)
            out.append(Signal(end[i], "long" if s == 1 else "short", close, close - s * risk, close + s * target * PIP,
                f"The first whole hourly candle {'above' if s == 1 else 'below'} EMA 5, 8 and 13 ({ema[5].iloc[i]:.5f}, "
                f"{ema[8].iloc[i]:.5f}, {ema[13].iloc[i]:.5f}), and its close is inside the range of the last {look_back} candles. "
                f"Stop {risk / PIP:.0f} pips, target {target} pips, with a trailing stop from {trail_from} pips of profit."))
    return sorted(out, key=lambda x: x.at)


def exit_(path: pd.DataFrame, sign: int, entry: float, stop: float, target: float, hold: int,
          trail_from=TRAIL_FROM, trail_by=TRAIL_BY) -> tuple | None:
    """Stop, target, and a stop that trails the best close. No time limit. If one candle touches both, the stop counts."""
    best, why = None, "stop"
    for at, r in path.iterrows():
        worst, top = (r.low, r.high) if sign == 1 else (r.high, r.low)
        if sign * (worst - stop) <= 0:
            return (r.open if sign * (r.open - stop) < 0 else stop), why, at
        if sign * (top - target) >= 0:
            return target, "target", at
        if best is not None or sign * (r.close - entry) >= (trail_from - 1e-6) * PIP:
            best = r.close if best is None or sign * (r.close - best) > 0 else best
            if sign * (best - sign * trail_by * PIP - stop) > 0:
                stop, why = best - sign * trail_by * PIP, "trailing_stop"
    return None
