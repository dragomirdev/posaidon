from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from strategy_desk.backtest import outcome, review, stats, trades
from strategy_desk.bars import HOUR, clean, indicators, to_4h
from strategy_desk.desk import clear_of_news, save_proposals, save_reviews, scan
from strategy_desk.signal import Signal
from strategy_desk.strategies import STRATEGIES, london_breakout
from voting_desk.store import TABLES

T0 = pd.Timestamp("2026-01-05", tz="UTC")       # a Monday, winter time


def walk(n=6000, seed=1):
    size = .0008
    steps = np.random.default_rng(seed).normal(0, size, n)
    close = 1.27 + np.cumsum(steps)
    idx = pd.date_range(T0, periods=n, freq="h")
    open_ = np.r_[1.27, close[:-1]]
    return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) + size / 3, "low": np.minimum(open_, close) - size / 3,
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
    for sig in s.signals(h)[-40:]:
        found, _ = scan(h[h.index < sig.at], sig.at.to_pydatetime() + timedelta(minutes=5), {}, [s])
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


EMA = next(s for s in STRATEGIES if s.name == "ema_5_8_13")


@pytest.mark.parametrize("bars,why,exit_", [
    ([(1.3, 1.3021, 1.3, 1.302), (1.302, 1.302, 1.3, 1.3005)], "trailing_stop", 1.30085),               # +20 locks in +8.5
    ([(1.3, 1.3019, 1.3, 1.3019), (1.3019, 1.302, 1.2999, 1.3)] + [(1.3, 1.3, 1.296, 1.296)], "stop", 1.2965),   # +19 does not
    ([(1.3, 1.303, 1.3, 1.301), (1.301, 1.301, 1.296, 1.296)], "stop", 1.2965),                          # a wick to +30 is not a close
    ([(1.3, 1.303, 1.3, 1.303), (1.303, 1.303, 1.302, 1.3022), (1.3022, 1.3022, 1.301, 1.301)], "trailing_stop", 1.30185),  # never back
    ([(1.3, 1.3036, 1.3, 1.303)], "target", 1.3035),
])
def test_ema_exits(bars, why, exit_):
    price, reason, _ = EMA.exit(path(*bars), 1, 1.3, 1.2965, 1.3035, 48)
    assert (reason, price) == (why, pytest.approx(exit_))
    mirrored = [(2.6 - o, 2.6 - l, 2.6 - h, 2.6 - c) for o, h, l, c in bars]
    price, reason, _ = EMA.exit(path(*mirrored), -1, 1.3, 1.3035, 1.2965, 48)
    assert (reason, price) == (why, pytest.approx(2.6 - exit_))


def test_ema_trade_has_no_time_limit():
    assert EMA.exit(path(*[(1.3, 1.301, 1.299, 1.3)] * 900), 1, 1.3, 1.2965, 1.3035, 48) is None


def test_ema_entry_rules_by_hand():
    h = walk(3000, seed=3)
    ema = [h["close"].ewm(span=n, adjust=False).mean() for n in (5, 8, 13)]
    found = EMA.signals(h)
    assert {s.direction for s in found} == {"long", "short"}
    for s in found:
        i, sign = h.index.get_loc(s.at - HOUR), 1 if s.direction == "long" else -1
        clear = [min(sign * (h.iloc[k].low - e.iloc[k]) if sign == 1 else e.iloc[k] - h.iloc[k].high for e in ema) for k in (i, i - 1)]
        before = h.iloc[i - 15:i]
        assert clear[0] > 0 >= clear[1]
        assert h.close.iloc[i] <= before.high.max() if sign == 1 else h.close.iloc[i] >= before.low.min()
        assert "07:00" <= s.at.strftime("%H:%M") <= "17:00" and s.at.weekday() < 5
        assert sign * (s.entry - s.stop) >= .0035 - 1e-9 and sign * (s.target - s.entry) == pytest.approx(.0035)


def test_ema_limits_in_the_back_test():
    from strategy_desk.backtest import within_limits
    at = lambda h: T0 + h * HOUR
    t = lambda a, b, d="long", p=10.0: dict(at=at(a), exit_at=at(b), direction=d, pips=p)
    assert len(within_limits([t(8, 12), t(9, 12), t(10, 12), t(11, 12)], EMA)) == 3
    assert len(within_limits([t(8, 12), t(9, 12, "short"), t(13, 14, "short")], EMA)) == 2
    assert len(within_limits([t(8, 9, p=-120.0), t(10, 11), t(34, 35)], EMA)) == 2       # stops for that day only


def test_news_window_fails_closed():
    now = datetime(2026, 12, 17, 11, 45, tzinfo=timezone.utc)

    class S:
        def __init__(self, at, ok):
            self.r = [dict(agent="event_calendar", line_no=1, kind="event", source="x", series_id="s", observed_at=at,
                           text="Bank of England rate decision", collector_ok_at=ok)] if ok else []

        def facts(self):
            return self.r

    fresh = now - timedelta(hours=1)
    assert "within 30" in clear_of_news(S(now + timedelta(minutes=15), fresh), now, 30)
    assert "within 30" in clear_of_news(S(now - timedelta(minutes=30), fresh), now, 30)
    assert clear_of_news(S(now + timedelta(minutes=31), fresh), now, 30) is None
    assert "not usable" in clear_of_news(S(now + timedelta(days=9), now - timedelta(days=9)), now, 30)
    assert "not usable" in clear_of_news(S(now, None), now, 30)


def test_bars_come_from_gold():
    from strategy_desk.bars import from_gold

    class S:
        gold, rows = "posaidon.gold", [["1798560000", "1.27", "1.28", "1.26", "1.275"], ["1798563600", "1.27", "1.28", "1.26", "1.275"]]

        def sql(self, statement):
            assert "posaidon.gold.strategy_bars_1h" in statement
            return self.rows
    now = datetime.fromtimestamp(1798563600 + 1800, timezone.utc)
    b = from_gold(S(), now)
    assert len(b) == 1 and b["close"].iloc[0] == 1.275          # the bar still forming is left out
