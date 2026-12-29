"""The Backtester. Plain code, on purpose: it marks the AI agents' work, so no AI model can argue with the result.

The prices are cut in 2. The AI agents only ever see results from the older part (design). The newer part (exam) decides.
Every draft ever tested raises the bar for the next, because among many tries some look good by luck. The last word is the
forward test: prices from after the day a draft was written, which nobody could have tuned to.
"""
from __future__ import annotations

from statistics import NormalDist

import pandas as pd

from strategy_desk.backtest import MIN_T, MIN_TRADES, stats, trades
from strategy_desk.strategies import Strategy

DESIGN = 0.7                 # share of the period the AI agents may see
MIN_EXAM = 20                # trades in the exam part before it can count
MAX_SIGNALS = 2500           # a strategy that trades all the time only pays costs, and takes long to test
READY = 30                   # forward trades before a draft is put to the human


def cut(bars: pd.DataFrame) -> pd.Timestamp:
    return bars.index[0] + DESIGN * (bars.index[-1] - bars.index[0])


def needed_t(tried: int) -> float:
    """The t a result needs when `tried` drafts have been tested: a 5% chance of luck, shared between them all."""
    return round(max(MIN_T, NormalDist().inv_cdf(1 - 0.05 / max(1, tried))), 2)


def run(bars: pd.DataFrame, s: Strategy) -> pd.DataFrame:
    n = len(s.signals(bars))
    if n > MAX_SIGNALS:
        raise ValueError(f"{n} signals, more than {MAX_SIGNALS}")
    return trades(bars, s)


def parts(bars: pd.DataFrame, t: pd.DataFrame) -> dict:
    at = cut(bars)
    return {"all": stats(t), "design": stats(t[t["at"] < at]), "exam": stats(t[t["at"] >= at])}


def breakdown(bars: pd.DataFrame, t: pd.DataFrame) -> str:
    """What an AI agent may know about a strategy's results: the design part only."""
    d = t[t["at"] < cut(bars)]
    s = stats(d)
    if s["trades"] < 2:
        return f"{s['trades']} trades"
    out = [f"{s['trades']} trades, {s['win_rate']:.0%} won, average {s['avg_r']:+.3f} R, net {s['net_pips']:+.0f} pips"]
    for by, name in ((d["why"], "exit"), (d["direction"], "direction"), (d["at"].dt.hour // 4 * 4, "UTC hour block")):
        out.append(f"by {name}: " + "; ".join(f"{k}: {len(g)} trades {g['r'].mean():+.2f} R" for k, g in d.groupby(by)))
    return ". ".join(out)


def verdict(new: dict, base: dict | None, tried: int) -> tuple[str, str]:
    """passed, promising or rejected, and why. `base` is the live version a change is compared with."""
    a, d, e, bar = new["all"], new["design"], new["exam"], needed_t(tried)
    fails = []
    if a["trades"] < MIN_TRADES:
        fails.append(f"{a['trades']} trades, {MIN_TRADES} needed")
    if not ((d["avg_r"] or 0) > 0 and (e["avg_r"] or 0) > 0):
        fails.append("not profitable in both parts")
    if (a["t_stat"] or 0) < bar:
        fails.append(f"t={a['t_stat']}, {bar} needed after {tried} drafts")
    if base:
        better = all((new[p]["avg_r"] if new[p]["avg_r"] is not None else -9) > (base[p]["avg_r"] if base[p]["avg_r"] is not None else -9)
                     for p in ("design", "exam"))
        against = f"exam {_r(e)} against {_r(base['exam'])} for the live version"
    else:
        better = (d["avg_r"] or 0) > 0 and (e["avg_r"] or 0) > 0
        against = f"exam {_r(e)}"
    enough = e["trades"] >= MIN_EXAM
    if better and enough and not fails:
        return "passed", against
    if better and enough:
        return "promising", f"{against}. Not proven: {'; '.join(fails)}"
    return "rejected", f"{against}. {'; '.join(fails) or 'worse than the live version'}" + ("" if enough else f"; only {e['trades']} exam trades")


def _r(s: dict) -> str:
    return "no result" if s["avg_r"] is None else f"{s['avg_r']:+.3f} R over {s['trades']} trades"


def forward(bars: pd.DataFrame, s: Strategy, since: pd.Timestamp) -> dict:
    """Results on signals from after the draft was written. The older bars are only there to warm up the indicators."""
    recent = bars[bars.index >= since - pd.Timedelta(days=90)]
    t = run(recent, s)
    return stats(t[t["at"] > since])
