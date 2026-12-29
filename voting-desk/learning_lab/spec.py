"""The Strategy Scout's language. The AI model describes a strategy as data; this file checks it and turns it into
signals. No code written by a model is ever run."""
from __future__ import annotations

import json
import re
from functools import partial

import pandas as pd

from strategy_desk.bars import HOUR, indicators, to_4h
from strategy_desk.signal import Signal
from strategy_desk.strategies import Strategy

PRICES = {"close": "close", "open": "open", "ema20": "ema20", "ema50": "ema50", "ema200": "ema200", "mean20": "mean20",
          "upper": "lower", "lower": "upper", "prev_high": "prev_low", "prev_low": "prev_high", "high20": "low20", "low20": "high20"}
DI = {"plus_di": "minus_di", "minus_di": "plus_di"}
MIRROR = {**PRICES, **DI}                          # what each column becomes in the short version of a rule
NUMBERS = {"adx": (0, 60), "rsi": (0, 100), "roc9": (-3, 3)}
LIMITS = {"stop_atr": (0.5, 4), "target_r": (0.5, 4), "hold_hours": (4, 120)}
FLIP = {">": "<", "<": ">"}

LANGUAGE = """A strategy is a JSON object. You write the LONG side only; code mirrors it for shorts.
- "timeframe": "1h" or "4h".
- "long": 1 to 5 conditions, all of which must hold on a finished bar. A condition is [left, ">" or "<", right].
  Compare a price with a price: close, open, ema20, ema50, ema200, mean20 (20-bar average), upper and lower (Bollinger
  bands, 20 bars, 2 deviations), prev_high and prev_low (the bar before), high20 and low20 (the 20 bars before).
  Compare plus_di with minus_di. Compare adx (0 to 60), rsi (0 to 100) or roc9 (percent, -3 to 3) with a number.
- "hours": [from, to] in whole UTC hours, 0 to 24. The bar must close within them. [0, 24] means any time.
- "stop_atr": stop distance in ATR(14), 0.5 to 4. "target_r": target as a multiple of the stop distance, 0.5 to 4.
- "hold_hours": 4 to 120. The trade is closed after that many hours."""


def number(x, low, high, name) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not low <= x <= high:        # also refuses NaN
        raise ValueError(f"{name} must be a number from {low} to {high}")
    return x


def check_spec(d: dict) -> dict:
    if d.get("timeframe") not in ("1h", "4h"):
        raise ValueError("timeframe must be 1h or 4h")
    rules = d.get("long")
    if not isinstance(rules, list) or not 1 <= len(rules) <= 5:
        raise ValueError("long must hold 1 to 5 conditions")
    clean = []
    for c in rules:
        if not isinstance(c, list) or len(c) != 3 or c[1] not in ("<", ">") or not isinstance(c[0], str):
            raise ValueError("a condition is [left, '>' or '<', right]")
        left, op, right = c
        if left in NUMBERS:
            number(right, *NUMBERS[left], f"the number compared with {left}")
        elif not isinstance(right, str) or left == right or not any(left in k and right in k for k in (PRICES, DI)):
            raise ValueError(f"cannot compare {left!r} with {right!r}")
        clean.append([left, op, right])
    if {c[0] for c in clean} == {"adx"}:
        raise ValueError("adx alone gives no direction; add a condition on price, rsi, roc9 or the DI lines")
    hours = d.get("hours")
    if not isinstance(hours, list) or len(hours) != 2 or not all(type(h) is int and 0 <= h <= 24 for h in hours) or hours[0] >= hours[1]:
        raise ValueError("hours must be [from, to], whole numbers from 0 to 24, from before to")
    return {"timeframe": d["timeframe"], "long": sorted(clean, key=str), "hours": hours,
            **{k: number(d.get(k), *v, k) for k, v in LIMITS.items()}}


def check_name(name) -> str:
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{3,30}", name):
        raise ValueError("name must be 4 to 31 lower-case letters, digits or _")
    return name if name.startswith("scout_") else f"scout_{name}"


def mirrored(c: list) -> list:
    left, op, right = c
    if left == "adx":
        return c
    if left == "rsi":
        return [left, FLIP[op], 100 - right]
    if left == "roc9":
        return [left, FLIP[op], -right]
    # prices and DI: close > ema20 becomes close < ema20, close < lower becomes close > upper, +DI > -DI becomes -DI > +DI
    return [MIRROR[left], op if left in DI else FLIP[op], MIRROR[right]]


def describe(spec: dict) -> str:
    rules = ", ".join(" ".join(str(x) for x in c) for c in spec["long"])
    return (f"{rules}; bars of {spec['timeframe']} closing {spec['hours'][0]:02d}-{spec['hours'][1]:02d} UTC; mirrored for shorts; "
            f"stop {spec['stop_atr']} ATR, target {spec['target_r']} times the stop")


def signals(hourly: pd.DataFrame, spec: dict) -> list[Signal]:
    bars = to_4h(hourly) if spec["timeframe"] == "4h" else hourly.assign(end=hourly.index + HOUR)
    b = indicators(bars)
    b = b.assign(prev_high=b.high.shift(), prev_low=b.low.shift(), high20=b.high.rolling(20).max().shift(),
                 low20=b.low.rolling(20).min().shift())
    hour = b["end"].dt.hour + b["end"].dt.minute / 60
    ready = b.ema200.notna() & (hour >= spec["hours"][0]) & (hour <= spec["hours"][1])
    out = []
    for side, s, rules in (("long", 1, spec["long"]), ("short", -1, [mirrored(c) for c in spec["long"]])):
        on = ready.copy()
        for left, op, right in rules:
            r = b[right] if isinstance(right, str) else right
            on &= b[left] > r if op == ">" else b[left] < r
        for _, r in b[on & ~on.shift(fill_value=False)].iterrows():          # only the bar where the rules first all hold
            risk = spec["stop_atr"] * r.atr
            out.append(Signal(r.end, side, r.close, r.close - s * risk, r.close + s * spec["target_r"] * risk,
                              f"All rules hold for a {side}: {', '.join(' '.join(str(x) for x in c) for c in rules)}. "
                              f"Stop {risk * 1e4:.0f} pips."))
    return sorted(out, key=lambda x: x.at)


def strategy(name: str, version: int, spec: dict) -> Strategy:
    return Strategy(name, version, spec["timeframe"], int(spec["hold_hours"]), describe(spec), partial(signals, spec=spec))


def key(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True)
