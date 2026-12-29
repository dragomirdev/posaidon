"""Back-test on past bars, with costs, and the gate a strategy must pass."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .exits import fixed
from .signal import Signal
from .strategies import Strategy

PIP = 0.0001
COST_PIPS = 2.0      # per round trip: 1.5 pips spread (the figure in posaidon's config) + 0.5 slippage. An assumption.
MIN_TRADES, MIN_T = 100, 2.0


def outcome(hourly: pd.DataFrame, s: Signal, hold: int, cost_pips: float = COST_PIPS, exit_=fixed) -> dict | None:
    """Enter at the next bar's open, then leave by the strategy's own exit rule."""
    i = hourly.index.searchsorted(s.at)
    path = hourly.iloc[i:]
    if len(path) == 0:
        return None
    sign, entry = (1, path["open"].iloc[0]) if s.direction == "long" else (-1, path["open"].iloc[0])
    risk = sign * (entry - s.stop)
    if risk <= 0 or sign * (s.target - entry) <= 0:
        return None                                  # the price had already gone past the stop or the target
    done = exit_(path, sign, entry, s.stop, s.target, hold)
    if not done:
        return None                                  # still open when the data ends
    out, why, end = done
    pips = sign * (out - entry) / PIP - cost_pips
    return {"at": s.at, "direction": s.direction, "entry": entry, "exit": out, "exit_at": end, "why": why,
            "pips": pips, "r": pips * PIP / risk}


def trades(hourly: pd.DataFrame, strategy: Strategy, cost_pips: float = COST_PIPS) -> pd.DataFrame:
    done = [outcome(hourly, s, strategy.hold_hours, cost_pips, strategy.exit) for s in strategy.signals(hourly)]
    done = [t for t in done if t]
    if strategy.day_limit_pips:
        done = within_limits(done, strategy)
    return pd.DataFrame(done, columns=["at", "direction", "entry", "exit", "exit_at", "why", "pips", "r"])


def within_limits(done: list[dict], strategy: Strategy) -> list[dict]:
    """Leaves out the trades that the limits on open trades, direction and daily loss would have stopped."""
    kept = []
    for t in done:
        still_open = [k for k in kept if k["exit_at"] >= t["at"]]
        today = sum(k["pips"] for k in kept if k["exit_at"] < t["at"] and k["exit_at"].date() == t["at"].date())
        if len(still_open) < strategy.max_open and all(k["direction"] == t["direction"] for k in still_open) \
                and today > -strategy.day_limit_pips:
            kept.append(t)
    return kept


def stats(t: pd.DataFrame) -> dict:
    n = len(t)
    if n < 2:
        return {"trades": n, "win_rate": None, "avg_r": None, "t_stat": None, "net_pips": float(t["pips"].sum()), "max_drawdown_r": None}
    curve = np.concatenate([[0], t["r"].cumsum()])
    sd = t["r"].std()
    return {"trades": n, "win_rate": round(float((t["r"] > 0).mean()), 3), "avg_r": round(float(t["r"].mean()), 3),
            "t_stat": round(float(t["r"].mean() / (sd / math.sqrt(n))), 2) if sd else None,
            "net_pips": round(float(t["pips"].sum()), 1),
            "max_drawdown_r": round(float((np.maximum.accumulate(curve) - curve).max()), 1)}


def review(hourly: pd.DataFrame, strategy: Strategy) -> dict:
    """The whole period, each half on its own, and the gate. t_stat is how many standard errors the average is from zero."""
    t = trades(hourly, strategy)
    middle = hourly.index[0] + (hourly.index[-1] - hourly.index[0]) / 2
    whole, first, second = stats(t), stats(t[t["at"] < middle]), stats(t[t["at"] >= middle])
    fails = []
    if whole["trades"] < MIN_TRADES:
        fails.append(f"{whole['trades']} trades, {MIN_TRADES} needed")
    if not all((h["avg_r"] or 0) > 0 for h in (first, second)):
        fails.append("not profitable after costs in both halves")
    if (whole["t_stat"] or 0) < MIN_T:
        fails.append(f"no clear edge (t={whole['t_stat']}, {MIN_T} needed)")
    return {"strategy": strategy.name, "version": strategy.version, "first_bar": hourly.index[0], "last_bar": hourly.index[-1],
            "cost_pips": COST_PIPS, **whole, "first_half_avg_r": first["avg_r"], "second_half_avg_r": second["avg_r"],
            "status": "not_passed" if fails else "passed", "why": "; ".join(fails) or "passed the back-test gate"}
