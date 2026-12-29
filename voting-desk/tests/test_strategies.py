from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from strategy_desk.backtest import outcome, review, stats, trades
from strategy_desk.bars import HOUR, clean, indicators, to_4h
from strategy_desk.desk import save_proposals, save_reviews, scan
from strategy_desk.signal import Signal
from strategy_desk.strategies import STRATEGIES, london_breakout
from voting_desk.store import TABLES

T0 = pd.Timestamp("2026-01-05", tz="UTC")       # a Monday, winter time


def walk(n=6000, seed=1, drift=0.0):
    steps = np.random.default_rng(seed).normal(drift, 0.0008, n)
    close = 1.27 + np.cumsum(steps)
    idx = pd.date_range(T0, periods=n, freq="h")
    open_ = np.r_[1.27, close[:-1]]
    return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) + .0003, "low": np.minimum(open_, close) - .0003,
                         "close": close}, index=idx)


def path(*bars):
    return pd.DataFrame(bars, columns=["open", "high", "low", "close"], index=pd.date_range(T0, periods=len(bars), freq="h"), dtype=float)


LONG = Signal(T0, "long", 1.0, 0.99, 1.02, "")
SHORT = Signal(T0, "short", 1.0, 1.01, 0.98, "")


@pytest.mark.parametrize("s", STRATEGIES, ids=lambda s: s.name)
def test_no_look_ahead(s):
    """A signal must be the same whether or not later bars exist. This is the error Part 1 warns about."""
    h = walk()
    full = s.signals(h)
    assert len(full) > 5
    for cut in full[-5:]:
        early = s.signals(h[h.index < cut.at])
        assert early[-1] == cut


@pytest.mark.parametrize("s", STRATEGIES, ids=lambda s: s.name)
def test_every_signal_is_a_valid_proposal(s):
    h = walk(seed=2)
    for sig in s.signals(h):
        found, _ = scan(h[h.index < sig.at], sig.at.to_pydatetime() + timedelta(minutes=10), {}, [s])
        if sig.at.weekday() < 5 and found:
            assert found[0].direction == sig.direction and found[0].hold_hours == s.hold_hours


def test_4h_bar_waits_for_its_last_hour():
    h = walk(8)
    assert len(to_4h(h)) == 2 and len(to_4h(h.iloc[:7])) == 1


def test_forming_bar_and_last_quote_are_dropped():
    h = walk(3)
    h.loc[T0 + timedelta(hours=2, minutes=17)] = 1.3
    assert len(clean(h, (T0 + timedelta(hours=2, minutes=30)).to_pydatetime())) == 2


def test_indicators_on_a_steady_rise():
    c = 1.2 + np.arange(300) * .001
    b = indicators(pd.DataFrame({"open": c, "high": c + .0005, "low": c - .0005, "close": c}))
    last = b.iloc[-1]
    assert last.adx > 99 and last.rsi == 100 and last.ema20 > last.ema50 > last.ema200
    assert last.atr == pytest.approx(.0015, rel=.01)


@pytest.mark.parametrize("sig,bars,why,pips", [
    (LONG, [(1, 1.005, .995, 1), (1, 1.021, 1, 1.02)], "target", 198),
    (LONG, [(1, 1.03, .98, 1)], "stop", -102),                       # both touched in one hour: the stop counts
    (LONG, [(1, 1, 1, 1), (.98, .98, .97, .98)], "stop", -202),      # a gap fills at the open, not at the stop
    (SHORT, [(1, 1.005, .979, .98)], "target", 198),
    (SHORT, [(1, 1.02, 1, 1)], "stop", -102),
    (LONG, [(1, 1.001, .999, 1.001)] * 3, "time", 8),
])
def test_outcome(sig, bars, why, pips):
    o = outcome(path(*bars), sig, 3)
    assert o["why"] == why and o["pips"] == pytest.approx(pips)


def test_a_trade_still_open_at_the_end_is_not_counted():
    assert outcome(path((1, 1.001, .999, 1)), LONG, 3) is None


def test_random_prices_do_not_pass_the_gate():
    passed = [review(walk(seed=i), s)["status"] == "passed" for i in range(6) for s in STRATEGIES]
    assert sum(passed) <= 1


def test_london_range_follows_summer_time():
    h = walk(24 * 5).tz_convert(None).tz_localize("UTC")
    h.index = pd.date_range("2026-07-06", periods=len(h), freq="h", tz="UTC")
    assert all(6 < s.at.hour <= 9 for s in london_breakout(h))      # 07-10 London is 06-09 UTC in summer


def test_scan_refuses_old_prices_and_closed_market():
    h = walk(400)
    end = h.index[-1].to_pydatetime() + timedelta(hours=1)
    assert "too old" in scan(h, end + timedelta(hours=5), {})[1] or "closed" in scan(h, end + timedelta(hours=5), {})[1]
    assert scan(h, datetime(2026, 1, 10, 12, tzinfo=timezone.utc), {}) == ([], "The FX market is closed.")


class Store:
    desk = "d"

    def __init__(self):
        self.rows = {}

    def sql(self, q, **p):
        return [1] if p.get("id") in [r["proposal_id"] for r in self.rows.get("proposals", [])] else []

    def insert(self, table, rows):
        columns = {c.split()[0] for c in TABLES[table].split(",")}
        assert all(set(r) == columns for r in rows), set(rows[0]) ^ columns
        self.rows.setdefault(table, []).extend(rows)


def test_saved_rows_fit_the_tables_and_are_not_repeated():
    h, store = walk(), Store()
    sig = next(s for s in reversed(london_breakout(h)) if s.at.weekday() in (1, 2, 3))
    now = sig.at.to_pydatetime() + timedelta(minutes=10)
    found, _ = scan(h[h.index < sig.at], now, {"london_breakout v1": "passed"})
    assert any(p.strategy == "london_breakout v1 (back-test passed)" for p in found)
    assert save_proposals(store, found) == len(found) and save_proposals(store, found) == 0
    save_reviews(store, h)
    assert len(store.rows["strategy_reviews"]) == len(STRATEGIES)


def test_ema_strategy_matches_posaidons_own_back_test():
    """Every trade of rules.simulate() must be one of ours, with the same exit."""
    from indicators import add_features
    import rules
    from strategy_desk import ema_5_8_13 as e
    h = walk(3000, seed=4)
    theirs = rules.simulate(add_features(h.rename_axis("bar_ts").reset_index(), "1h").to_dict("records"), e.PARAMS)
    ours = {s.at - HOUR: s for s in e.signals(h)}
    assert len(theirs) > 20
    for t in theirs:
        s = ours[t["entry_ts"]]
        sign = 1 if t["side"] == "BUY" else -1
        price, why, at = e.exit_(h[h.index >= s.at], sign, float(t["entry"]), s.stop, s.target, 7)
        assert (at, price) == (t["exit_ts"], pytest.approx(float(t["exit"])))
        assert why.replace("trailing_stop", "stop") == t["exit_reason"]


def test_ema_trades_close_with_the_new_york_session():
    from strategy_desk import ema_5_8_13 as e
    t = trades(walk(3000, seed=4), next(s for s in STRATEGIES if s.name == "ema_5_8_13"))
    hours = {x.tz_convert("America/New_York").hour for x in t["exit_at"]}
    assert hours <= set(range(10, 17)) and "end_of_session" in set(t["why"])
    assert e.session_over(datetime(2026, 1, 5, 22, 20, tzinfo=timezone.utc)) and not e.session_over(datetime(2026, 1, 5, 16, 20, tzinfo=timezone.utc))
