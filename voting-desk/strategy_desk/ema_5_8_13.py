"""posaidon's own EMA 5/8/13 strategy, version 4 on 1-hour bars. Entries and exits are decided by src/desk/rules.py, with the
settings in strategies/gbpusd_ema_5_8_13_v4_1h.yaml, so this strategy and posaidon's desk cannot drift apart."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml

from .bars import HOUR
from .signal import Signal

REPO = Path(__file__).resolve().parents[2]
sys.path.append(str(REPO / "src" / "desk"))
import rules  # noqa: E402
from indicators import add_features  # noqa: E402
from timeframes import in_session  # noqa: E402

PARAMS = yaml.safe_load((REPO / "strategies" / "gbpusd_ema_5_8_13_v4_1h.yaml").read_text())
LOOK_BACK = PARAMS["breakout_avoidance_candles"] + 1


def signals(hourly: pd.DataFrame) -> list[Signal]:
    bars = add_features(hourly.rename_axis("bar_ts").reset_index(), "1h").to_dict("records")
    out = []
    for i in range(LOOK_BACK, len(bars)):
        bar = bars[i]
        if not bar["session_flag"] or not in_session(bar["bar_ts"] + HOUR, "1h"):
            continue                                                    # no entry on the closing bar
        c = rules.propose_candidate(bars[i - LOOK_BACK:i], bar, PARAMS)
        if c:
            long = c.side == "BUY"
            out.append(Signal(bar["bar_ts"] + HOUR, "long" if long else "short", bar["close"], float(c.stop), float(c.target),
                f"EMA 5, 8 and 13 have just lined up {'upwards' if long else 'downwards'} ({bar['ema_5']:.5f}, "
                f"{bar['ema_8']:.5f}, {bar['ema_13']:.5f}) in the New York session, and the bar is not a breakout of the last "
                f"{PARAMS['breakout_avoidance_candles']}. Stop {PARAMS['stop_loss_atr_multiple']} ATR "
                f"({abs(c.entry - c.stop) * 10_000:.0f} pips), target {PARAMS['take_profit_pips']} pips, with a trailing stop "
                f"after {PARAMS['trailing']['activation_pips']} pips. The trade closes with the session."))
    return out


def exit_(path: pd.DataFrame, sign: int, entry: float, stop: float, target: float, hold: int) -> tuple | None:
    """The stop, target, trailing stop and end-of-session rule of rules.manage_position()."""
    pos = rules.Position("BUY" if sign == 1 else "SELL", *map(rules.d, (entry, stop, target)))
    for at, bar in path.iterrows():
        if not in_session(at, "1h"):
            return bar["open"], "end_of_session", at
        pos, price, why = rules.manage_position(pos, bar, PARAMS, end_session=not in_session(at + HOUR, "1h"))
        if why:
            return float(price), "trailing_stop" if why == "stop" and pos.trailing_stop else why, at
    return None


def session_over(now: datetime) -> bool:
    return not in_session(pd.Timestamp(now).floor("h"), "1h")
