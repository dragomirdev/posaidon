"""The numbers the Algorithm Improver may change, one at a time, and how a changed strategy is built."""
from __future__ import annotations

import inspect
from dataclasses import replace
from functools import partial

from strategy_desk.strategies import Strategy

# Each number has a range. Anything not listed here is out of the Improver's reach.
TUNABLE = {
    "trend_ema_adx": {"adx_min": (15, 40), "rsi_low": (40, 60), "rsi_high": (60, 85), "stop_atr": (1, 4),
                      "target_r": (1, 4), "hold_hours": (24, 240)},
    "range_mean_reversion": {"adx_max": (12, 30), "rsi_low": (20, 45), "stop_atr": (0.75, 3), "min_rr": (0.5, 2),
                             "hold_hours": (12, 120)},
    "london_breakout": {"open_from": (6, 9), "open_to": (8, 13), "target_r": (0.75, 4), "hold_hours": (4, 48)},
    "ema_5_8_13": {"look_back": (5, 50), "atr_stop": (1, 5), "min_stop": (10, 80), "target": (15, 120),
                   "trail_from": (10, 60), "trail_by": (5, 40), "open_from": (0, 12), "open_to": (13, 23)},
}
WHOLE = {"hold_hours", "open_from", "open_to", "look_back"}


def accepted(f) -> dict:
    """The keyword arguments of a strategy function and their values, also after an earlier change."""
    return {k: p.default for k, p in inspect.signature(f).parameters.items() if p.default is not inspect.Parameter.empty}


def params(s: Strategy) -> dict:
    """Today's values of the numbers that may change."""
    now = {**accepted(s.exit), **accepted(s.signals), "hold_hours": s.hold_hours}
    return {k: now[k] for k in TUNABLE.get(s.name, {})}


def changed(s: Strategy, new: dict, version: int) -> Strategy:
    unknown = set(new) - set(TUNABLE.get(s.name, {}))
    if unknown:
        raise ValueError(f"{s.name} has no number called {', '.join(sorted(unknown))}")
    was = params(s)
    moved = ", ".join(f"{k} {was[k]} -> {v}" for k, v in new.items() if was[k] != v)

    def give(f):
        return partial(f, **{k: v for k, v in new.items() if k in accepted(f)})
    return replace(s, version=version, hold_hours=int(new.get("hold_hours", s.hold_hours)), signals=give(s.signals),
                   exit=give(s.exit), rules=f"{s.rules}. Changed: {moved}" if moved else s.rules)


def check_change(s: Strategy, name: str, value) -> float:
    if name not in TUNABLE.get(s.name, {}):
        raise ValueError(f"{s.name} has no number called {name!r}; choose from {', '.join(TUNABLE.get(s.name, {}))}")
    low, high = TUNABLE[s.name][name]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{name} must be a number from {low} to {high}")
    if name in WHOLE and value != int(value):
        raise ValueError(f"{name} must be a whole number")
    now = {**params(s), name: value}
    if now[name] == params(s)[name]:
        raise ValueError(f"{name} is already {value}")
    for a, b in (("rsi_low", "rsi_high"), ("open_from", "open_to")):
        if a in now and b in now and now[a] >= now[b]:
            raise ValueError(f"{a} must be below {b}")
    return int(value) if name in WHOLE else value
