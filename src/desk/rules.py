"""
rules.py – the deterministic rule engine

Purpose
    Turns the live strategy's YAML parameters and the latest Gold features into
    trading decisions, with exact decimal arithmetic. The same functions run in
    the live decision service (30_decision_cycle.py) and in the backtests
    (50_backtest.py), so a backtest tests exactly what trades live.

What it decides
    - propose_candidate(): is there a new BUY or SELL setup on the bar that
      has just closed? If so, at what entry, stop (2.5 x ATR) and target
      (+35 pips)?
    - manage_position(): for an open trade, has the stop or target been hit on
      this bar, and where does the trailing stop move to?

What it never does
    No language model is involved here. The agents vote on the candidate; they
    never calculate a price level.
"""
from dataclasses import dataclass, replace
from decimal import Decimal, ROUND_HALF_UP

PIP = Decimal("0.0001")                 # one pip on GBP/USD
PRICE = Decimal("0.00001")              # price precision, NUMERIC(10,5)


@dataclass(frozen=True)
class Candidate:
    side: str            # BUY or SELL
    entry: Decimal       # expected fill, including half the spread
    stop: Decimal        # initial stop loss
    target: Decimal      # take-profit level


@dataclass(frozen=True)
class Position:
    side: str            # BUY or SELL
    entry: Decimal       # fill price
    stop: Decimal        # current stop (moves with the trailing stop)
    target: Decimal      # take-profit level
    trailing_stop: Decimal | None = None   # None until the trail is active


# -----------------------------------------------------------------------------
# d
# Converts a number to a Decimal rounded to five decimal places, the precision
# of GBP/USD prices.
#
# Parameters
#   x : a float, string or Decimal price
#
# Returns
#   The price as a Decimal with five decimal places.
# -----------------------------------------------------------------------------
def d(x) -> Decimal:
    return Decimal(str(x)).quantize(PRICE, rounding=ROUND_HALF_UP)


# -----------------------------------------------------------------------------
# ema_alignment
# Reads the EMA order of one bar.
#
# Parameters
#   bar : a mapping with ema_5, ema_8 and ema_13
#
# Returns
#   "BUY" if ema_5 > ema_8 > ema_13, "SELL" if ema_5 < ema_8 < ema_13,
#   otherwise None.
# -----------------------------------------------------------------------------
def ema_alignment(bar) -> str | None:
    e5, e8, e13 = d(bar["ema_5"]), d(bar["ema_8"]), d(bar["ema_13"])
    if e5 > e8 > e13:
        return "BUY"
    if e5 < e8 < e13:
        return "SELL"
    return None


# -----------------------------------------------------------------------------
# is_breakout_bar
# Breakout avoidance. The bar that has just closed is treated as a breakout if
# it closes above the highest high, or below the lowest low, of the previous N
# candles; the strategy does not enter on such a bar, to avoid chasing a spike.
# This is our reading of breakout_avoidance_candles: adjust it to match the
# definition in your Pine Script version of the strategy.
#
# Parameters
#   history : the previous bars, oldest first, each with high and low
#   bar     : the bar that has just closed, with close
#   n       : number of previous candles to compare with (15 in version 3)
#
# Returns
#   True if the bar is a breakout bar and no entry should be taken.
# -----------------------------------------------------------------------------
def is_breakout_bar(history, bar, n: int) -> bool:
    window = list(history)[-n:]
    if len(window) < n:
        return True                       # not enough history: stay out
    highest = max(d(b["high"]) for b in window)
    lowest = min(d(b["low"]) for b in window)
    close = d(bar["close"])
    return close > highest or close < lowest


# -----------------------------------------------------------------------------
# propose_candidate
# Checks the bar that has just closed for a new entry. A setup is a fresh EMA
# 5/8/13 alignment: aligned on this bar, not aligned the same way on the bar
# before, inside the session, and not on a breakout bar.
#
# Parameters
#   history : previous bars of the session and look-back, oldest first, each
#             with high, low, ema_5, ema_8, ema_13 (at least N + 1 bars)
#   bar     : the bar that has just closed: close, atr_14, ema_5, ema_8,
#             ema_13, session_flag
#   params  : the live strategy parameters, as loaded from strategy_config
#
# Returns
#   A Candidate with side, entry, stop and target, or None if there is no
#   setup on this bar.
# -----------------------------------------------------------------------------
def propose_candidate(history, bar, params) -> Candidate | None:
    if not bar["session_flag"] or not history:
        return None
    side = ema_alignment(bar)
    if side is None or ema_alignment(history[-1]) == side:
        return None                                   # no fresh alignment
    if is_breakout_bar(history, bar, int(params["breakout_avoidance_candles"])):
        return None

    half_spread = Decimal(str(params["spread_pips"])) * PIP / 2
    stop_distance = d(Decimal(str(bar["atr_14"])) * Decimal(str(params["stop_loss_atr_multiple"])))
    target_distance = Decimal(str(params["take_profit_pips"])) * PIP
    close = d(bar["close"])

    if side == "BUY":
        entry = d(close + half_spread)                # buy at the ask
        return Candidate("BUY", entry, d(entry - stop_distance), d(entry + target_distance))
    entry = d(close - half_spread)                    # sell at the bid
    return Candidate("SELL", entry, d(entry + stop_distance), d(entry - target_distance))


# -----------------------------------------------------------------------------
# manage_position
# Applies one closed bar to an open trade: checks the stop and the target,
# then moves the trailing stop. If both the stop and the target lie inside the
# same bar, the stop is assumed to come first (the cautious choice).
#
# Parameters
#   pos         : the open Position
#   bar         : the bar that has just closed, with high, low and close
#   params      : the live strategy parameters (trailing.activation_pips and
#                 trailing.distance_pips)
#   end_session : True on the last bar of the session; the trade is then
#                 closed at the bar's close (the end-of-session rule)
#
# Returns
#   A tuple (position, exit_price, exit_reason). exit_price and exit_reason are
#   None while the trade stays open; the returned position carries any new
#   stop and trailing level.
# -----------------------------------------------------------------------------
def manage_position(pos: Position, bar, params, end_session: bool = False):
    high, low, close = d(bar["high"]), d(bar["low"]), d(bar["close"])
    activation = Decimal(str(params["trailing"]["activation_pips"])) * PIP
    distance = Decimal(str(params["trailing"]["distance_pips"])) * PIP

    if pos.side == "BUY":
        if low <= pos.stop:
            return pos, pos.stop, "stop"
        if high >= pos.target:
            return pos, pos.target, "target"
        if high - pos.entry >= activation:
            trail = d(high - distance)
            if pos.trailing_stop is None or trail > pos.trailing_stop:
                pos = replace(pos, trailing_stop=trail, stop=max(pos.stop, trail))
    else:
        if high >= pos.stop:
            return pos, pos.stop, "stop"
        if low <= pos.target:
            return pos, pos.target, "target"
        if pos.entry - low >= activation:
            trail = d(low + distance)
            if pos.trailing_stop is None or trail < pos.trailing_stop:
                pos = replace(pos, trailing_stop=trail, stop=min(pos.stop, trail))

    if end_session:
        return pos, close, "end_of_session"
    return pos, None, None


# -----------------------------------------------------------------------------
# pips_between
# Profit or loss of a trade in pips, positive when the trade made money.
#
# Parameters
#   side  : BUY or SELL
#   entry : entry price
#   exit_ : exit price
#
# Returns
#   The result in pips as a Decimal with one decimal place.
# -----------------------------------------------------------------------------
def pips_between(side: str, entry: Decimal, exit_: Decimal) -> Decimal:
    move = (exit_ - entry) if side == "BUY" else (entry - exit_)
    return (move / PIP).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


# -----------------------------------------------------------------------------
# simulate
# Replays the strategy over a run of bars, exactly as the live desk would trade
# it without the agents: one trade at a time, entries only on fresh setups,
# exits by stop, target, trailing stop or the end of the session.
#
# Parameters
#   bars   : list of bars with features, oldest first (from the Gold table)
#   params : the strategy parameters of the version being tested
#
# Returns
#   A list of trades, each a dict with entry_ts, exit_ts, side, entry, exit,
#   pips and exit_reason.
# -----------------------------------------------------------------------------
def simulate(bars, params):
    trades, pos, opened = [], None, None
    lookback = int(params["breakout_avoidance_candles"]) + 1
    for i in range(lookback, len(bars)):
        bar = bars[i]
        last_bar = bool(bar["session_flag"]) and (i + 1 == len(bars) or not bars[i + 1]["session_flag"])
        if pos is not None:
            pos, exit_price, reason = manage_position(pos, bar, params, end_session=last_bar)
            if exit_price is not None:
                trades.append({"entry_ts": opened, "exit_ts": bar["bar_ts"], "side": pos.side,
                               "entry": pos.entry, "exit": exit_price,
                               "pips": pips_between(pos.side, pos.entry, exit_price),
                               "exit_reason": reason})
                pos = None
            continue
        if last_bar:
            continue                                  # no entries on the closing bar
        cand = propose_candidate(bars[i - lookback:i], bar, params)
        if cand is not None:
            pos, opened = Position(cand.side, cand.entry, cand.stop, cand.target), bar["bar_ts"]
    return trades
