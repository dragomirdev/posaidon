"""The strategy agents. Each turns finished price bars into signals. Plain rules, no AI model, so they can be back-tested.

The numbers are the usual textbook ones, or come from Part 1. Those of EMA 5/8/13 are its author's. All were
fixed before the first back-test and not tuned.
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
    feed: str = "1h"          # the bars it reads: 1h or 5m
    max_open: int = 1
    day_limit_pips: float | None = None     # no new trade once the day's closed trades have lost this much
    news_minutes: int = 0     # propose nothing this close to a major event. The vote has its own 15 minutes.
    closes_before_news: bool = True


def trend(hourly: pd.DataFrame) -> list[Signal]:
    b = indicators(to_4h(hourly))
    long = ((b.close > b.ema20) & (b.ema20 > b.ema50) & (b.ema50 > b.ema200) & (b.adx > 25)
            & (b.plus_di > b.minus_di) & (b.roc9 > 0) & b.rsi.between(50, 70))
    short = ((b.close < b.ema20) & (b.ema20 < b.ema50) & (b.ema50 < b.ema200) & (b.adx > 25)
             & (b.plus_di < b.minus_di) & (b.roc9 < 0) & b.rsi.between(30, 50))
    out = []
    for side, on in (("long", long), ("short", short)):
        s, above = (1, "above") if side == "long" else (-1, "below")
        for _, r in b[on & ~on.shift(fill_value=False)].iterrows():      # only the bar where the rules first all hold
            risk = 2 * r.atr
            out.append(Signal(r.end, side, r.close, r.close - s * risk, r.close + s * 2 * risk,
                f"All trend rules hold for a {side}: price is {above} EMA 20, EMA 20 {above} EMA 50, EMA 50 {above} "
                f"EMA 200; ADX {r.adx:.0f} is over 25 with {'+DI over -DI' if s == 1 else '-DI over +DI'}; "
                f"ROC(9) is {r.roc9:+.2f}% and RSI {r.rsi:.0f}. Stop 2 ATR ({risk * 1e4:.0f} pips), target twice that."))
    return sorted(out, key=lambda x: x.at)


def mean_reversion(hourly: pd.DataFrame) -> list[Signal]:
    b = indicators(to_4h(hourly))
    long = (b.adx < 20) & (b.close < b.lower) & (b.rsi < 35)
    short = (b.adx < 20) & (b.close > b.upper) & (b.rsi > 65)
    out = []
    for side, on in (("long", long), ("short", short)):
        s = 1 if side == "long" else -1
        for _, r in b[on & ~on.shift(fill_value=False)].iterrows():
            risk, reward = 1.5 * r.atr, s * (r.mean20 - r.close)
            if reward < risk:
                continue
            out.append(Signal(r.end, side, r.close, r.close - s * risk, r.mean20,
                f"The market is ranging (ADX {r.adx:.0f}, under 20) and price closed "
                f"{'below the lower' if s == 1 else 'above the upper'} Bollinger band with RSI {r.rsi:.0f}. I expect a "
                f"return to the 20-bar average, {reward * 1e4:.0f} pips away. Stop 1.5 ATR ({risk * 1e4:.0f} pips)."))
    return sorted(out, key=lambda x: x.at)


def london_breakout(hourly: pd.DataFrame) -> list[Signal]:
    local = hourly.index.tz_convert("Europe/London")
    out = []
    for _, day in hourly.groupby(local.date):
        hour = day.index.tz_convert("Europe/London").hour
        night, morning = day[hour < 7], day[(hour >= 7) & (hour < 10)]
        if len(night) < 6:
            continue
        top, bottom = night["high"].max(), night["low"].min()
        for at, r in morning.iterrows():
            s = 1 if r.close > top else -1 if r.close < bottom else 0
            if not s:
                continue
            stop = bottom if s == 1 else top
            risk = abs(r.close - stop)
            out.append(Signal(at + HOUR, "long" if s == 1 else "short", r.close, stop, r.close + s * 2 * risk,
                f"The first London-morning close {'above' if s == 1 else 'below'} the overnight range "
                f"({bottom:.4f} to {top:.4f}). Stop at the other side of the range ({risk * 1e4:.0f} pips), target twice that."))
            break                                                       # at most one trade a day
    return out


STRATEGIES = [
    Strategy("trend_ema_adx", 1, "4h", 120, "Part 1: close/EMA 20/50/200 in order, ADX(14)>25, DI, ROC(9), RSI 50-70 "
             "(30-50 short); stop 2 ATR, target 1:2", trend),
    Strategy("range_mean_reversion", 1, "4h", 48, "ADX(14)<20, close outside Bollinger(20,2), RSI<35 or >65; stop 1.5 "
             "ATR, target the 20-bar average, at least 1:1", mean_reversion),
    Strategy("london_breakout", 1, "1h", 12, "First hourly close outside the 00-07 London range, 07-10 London; stop at "
             "the other side, target 1:2, one trade a day", london_breakout),
    Strategy("ema_5_8_13", 5, "5m", 48, "First whole candle above or below EMA 5/8/13, closing 07:00-17:00 UTC, not beyond the last "
             "15 candles; stop 2.5 ATR but at least 35 pips, target 35, trailing stop from 20; no trade within 30 minutes of "
             "major news or after losing 120 pips in a day", ema_5_8_13.signals, ema_5_8_13.exit_, feed="5m", max_open=3,
             day_limit_pips=120, news_minutes=30, closes_before_news=False),
]
