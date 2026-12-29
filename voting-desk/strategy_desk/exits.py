"""How an open trade ends. The back-test and the paper trades use the same rule."""
from __future__ import annotations

import pandas as pd


def fixed(path: pd.DataFrame, sign: int, entry: float, stop: float, target: float, hold: int) -> tuple | None:
    """(price, reason, bar) from a fixed stop, target and time limit, or None while the trade is open.
    If one hour touches both stop and target, the stop counts."""
    for i, (at, r) in enumerate(path.iterrows(), 1):
        worst, best = (r.low, r.high) if sign == 1 else (r.high, r.low)
        if sign * (worst - stop) <= 0:
            return (r.open if sign * (r.open - stop) < 0 else stop), "stop", at      # a gap fills at the open
        if sign * (best - target) >= 0:
            return target, "target", at
        if i >= hold:
            return r.close, "time", at
    return None
