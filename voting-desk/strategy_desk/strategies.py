"""The strategy agents. Each turns finished price bars into signals. Plain rules, no AI model, so they can be back-tested.

The numbers are the usual textbook ones, or come from Part 1. Those of EMA 5/8/13 are its author's. All were
fixed before the first back-test and not tuned. The numbers in each function's heading are the ones the Learning
lab's Algorithm Improver may suggest changing (learning_lab/tune.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import pandas as pd

from . import ema_5_8_13
from .bars import HOUR, indicators, to_4h
from .exits import fixed
from .signal import Signal


@dataclass(frozen=True)
class Strategy:
    name: str
    version: int
    timeframe: str
    hold_hours: int           # open-market hours before the trade is closed anyway; for EMA 5/8/13 only a guide for the agents
    rules: str
    signals: Callable[[pd.DataFrame], list[Signal]]
    exit: Callable = fixed    # how an open trade ends; see exits.py
    max_open: int = 1
    day_limit_pips: float | None = None     # no new trade once the day's closed trades have lost this much
    news_minutes: int = 0     # propose nothing this close to a major event. The vote has its own 15 minutes.
    closes_before_news: bool = True


def trend(hourly: pd.DataFrame, adx_min=25, rsi_low=50, rsi_high=70, stop_atr=2, target_r=2) -> list[Signal]:
    b = indicators(to_4h(hourly))
    long = ((b.close > b.ema20) & (b.ema20 > b.ema50) & (b.ema50 > b.ema200) & (b.adx > adx_min)
            & (b.plus_di > b.minus_di) & (b.roc9 > 0) & b.rsi.between(rsi_low, rsi_high))
    short = ((b.close < b.ema20) & (b.ema20 < b.ema50) & (b.ema50 < b.ema200) & (b.adx > adx_min)
             & (b.plus_di < b.minus_di) & (b.roc9 < 0) & b.rsi.between(100 - rsi_high, 100 - rsi_low))
    out = []
    for side, on in (("long", long), ("short", short)):
        s, above = (1, "above") if side == "long" else (-1, "below")
        for _, r in b[on & ~on.shift(fill_value=False)].iterrows():      # only the bar where the rules first all hold
            risk = stop_atr * r.atr
            out.append(Signal(r.end, side, r.close, r.close - s * risk, r.close + s * target_r * risk,
                f"All trend rules hold for a {side}: price is {above} EMA 20, EMA 20 {above} EMA 50, EMA 50 {above} "
                f"EMA 200; ADX {r.adx:.0f} is over {adx_min} with {'+DI over -DI' if s == 1 else '-DI over +DI'}; "
                f"ROC(9) is {r.roc9:+.2f}% and RSI {r.rsi:.0f}. Stop {stop_atr} ATR ({risk * 1e4:.0f} pips), target {target_r} times that."))
    return sorted(out, key=lambda x: x.at)


def mean_reversion(hourly: pd.DataFrame, adx_max=20, rsi_low=35, stop_atr=1.5, min_rr=1) -> list[Signal]:
    b = indicators(to_4h(hourly))
    long = (b.adx < adx_max) & (b.close < b.lower) & (b.rsi < rsi_low)
    short = (b.adx < adx_max) & (b.close > b.upper) & (b.rsi > 100 - rsi_low)
    out = []
    for side, on in (("long", long), ("short", short)):
        s = 1 if side == "long" else -1
        for _, r in b[on & ~on.shift(fill_value=False)].iterrows():
            risk, reward = stop_atr * r.atr, s * (r.mean20 - r.close)
            if reward < min_rr * risk:
                continue
            out.append(Signal(r.end, side, r.close, r.close - s * risk, r.mean20,
                f"The market is ranging (ADX {r.adx:.0f}, under {adx_max}) and price closed "
                f"{'below the lower' if s == 1 else 'above the upper'} Bollinger band with RSI {r.rsi:.0f}. I expect a "
                f"return to the 20-bar average, {reward * 1e4:.0f} pips away. Stop {stop_atr} ATR ({risk * 1e4:.0f} pips)."))
    return sorted(out, key=lambda x: x.at)


def london_breakout(hourly: pd.DataFrame, open_from=7, open_to=10, target_r=2) -> list[Signal]:
    local = hourly.index.tz_convert("Europe/London")
    out = []
    for _, day in hourly.groupby(local.date):
        hour = day.index.tz_convert("Europe/London").hour
        night, morning = day[hour < open_from], day[(hour >= open_from) & (hour < open_to)]
        if len(night) < 6:
            continue
        top, bottom = night["high"].max(), night["low"].min()
        for at, r in morning.iterrows():
            s = 1 if r.close > top else -1 if r.close < bottom else 0
            if not s:
                continue
            stop = bottom if s == 1 else top
            risk = abs(r.close - stop)
            out.append(Signal(at + HOUR, "long" if s == 1 else "short", r.close, stop, r.close + s * target_r * risk,
                f"The first London-morning close {'above' if s == 1 else 'below'} the overnight range "
                f"({bottom:.4f} to {top:.4f}). Stop at the other side of the range ({risk * 1e4:.0f} pips), target {target_r} times that."))
            break                                                       # at most one trade a day
    return out


STRATEGIES = [
    Strategy("trend_ema_adx", 1, "4h", 120, "Part 1: close/EMA 20/50/200 in order, ADX(14)>25, DI, ROC(9), RSI 50-70 "
             "(30-50 short); stop 2 ATR, target 1:2", trend),
    Strategy("range_mean_reversion", 1, "4h", 48, "ADX(14)<20, close outside Bollinger(20,2), RSI<35 or >65; stop 1.5 "
             "ATR, target the 20-bar average, at least 1:1", mean_reversion),
    Strategy("london_breakout", 1, "1h", 12, "First hourly close outside the 00-07 London range, 07-10 London; stop at "
             "the other side, target 1:2, one trade a day", london_breakout),
    Strategy("ema_5_8_13", 6, "1h", 48, "First whole candle above or below EMA 5/8/13, closing 07:00-17:00 UTC, not beyond the last "
             "15 candles; stop 2.5 ATR but at least 35 pips, target 35, trailing stop from 20; no trade within 30 minutes of "
             "major news or after losing 120 pips in a day", ema_5_8_13.signals, ema_5_8_13.exit_, max_open=3,
             day_limit_pips=120, news_minutes=30, closes_before_news=False),
]
