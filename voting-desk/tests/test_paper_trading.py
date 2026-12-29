"""Runs against a real PostgreSQL with posaidon's own table script. Skipped unless TEST_PG holds a connection string to an
empty throw-away database, for example TEST_PG="host=/tmp/pg dbname=postgres"."""
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

import pandas as pd
import pytest

psycopg = pytest.importorskip("psycopg")
if not os.environ.get("TEST_PG"):
    pytest.skip("TEST_PG is not set", allow_module_level=True)

import paper_trading as pt  # noqa: E402
import risk_service  # noqa: E402
from voting_desk.store import TABLES  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)
SQL = Path(__file__).resolve().parents[2] / "src" / "desk" / "02_lakebase_tables.sql"


@pytest.fixture
def conn():
    with psycopg.connect(os.environ["TEST_PG"], autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS trading_live CASCADE")
        c.execute(SQL.read_text())
        c.execute("SET search_path = trading_live")
        yield c


class Store:
    desk = "d"

    def __init__(self, trades=(), exit_by=None):
        self.trades, self.exit_by, self.events = list(trades), exit_by, []

    def sql(self, q, **p):
        if "exit_by" in q:
            return [[self.exit_by and self.exit_by.isoformat()]]
        return [[t[k] for k in ("decision_id", "direction", "entry", "stop", "target", "strategy")] for t in self.trades]

    def insert(self, table, rows):
        assert {c.split()[0] for c in TABLES[table].split(",")} == set(rows[0])
        json.dumps(rows)
        self.events += rows


def trade(direction="long", entry=1.28, stop=1.27, target=1.30, strategy="trend_ema_adx v1 (back-test not passed)"):
    return dict(decision_id=uuid.uuid4().hex, direction=direction, entry=entry, stop=stop, target=target, strategy=strategy)


def desk(conn, store, price="1.28", now=NOW):
    return pt.PaperDesk(conn, store, D(price), now)


def opened(conn, t=None, hours_ago=5, **kw):
    """An open trade that started `hours_ago`."""
    store = Store(**kw)
    desk(conn, store).open(t or trade())
    assert store.events[-1]["event"] == "opened"
    conn.execute("UPDATE position SET opened_at = %s", (NOW.replace(minute=0, second=0) - timedelta(hours=hours_ago),))
    return store


def bars(*rows):
    start = NOW.replace(minute=0, second=0) - timedelta(hours=len(rows))
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=pd.date_range(start, periods=len(rows), freq="h"), dtype=float)


def both(*rows):
    return {"1h": bars(*rows), "5m": bars(*rows)}


QUIET = (1.28, 1.281, 1.279, 1.28)
rows = lambda c, t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]


def test_approved_trade_reaches_the_register(conn):
    t, store = trade(), Store()
    desk(conn, store).open(t)
    side, units, entry, stop = conn.execute("SELECT side, units, entry_price, stop_price FROM position").fetchone()
    assert (side, entry, stop) == ("BUY", D("1.28010"), D("1.27000"))
    assert units * D("0.0102") <= D("5") < (units + 1) * D("0.0102")           # 0.5% of 1,000 USD, costs included
    assert conn.execute("SELECT cycle_id::text, approved, units_allowed FROM risk_check").fetchone() == (str(uuid.UUID(t["decision_id"])), True, units)
    assert conn.execute("SELECT trades_count FROM session_day").fetchone()[0] == 1
    assert store.events[-1]["decision_id"] == t["decision_id"]


EMA = dict(strategy="ema_5_8_13 v5 (x)", stop=1.2765, target=1.2835)


@pytest.mark.parametrize("trades,reason", [
    ([trade(), trade("short", 1.28, 1.29, 1.26)], "a trade in the other direction is open"),
    ([trade(), trade()], "this strategy already has its trades open"),
    ([trade(**EMA)] * 1 + [trade(**EMA), trade(**EMA), trade()], "3 trades are already open"),
])
def test_limits_on_open_trades(conn, trades, reason):
    store = Store()
    d = desk(conn, store)
    for t in trades:
        d.open(t)
    assert [e["event"] for e in store.events] == ["opened"] * (len(trades) - 1) + ["refused"]
    assert store.events[-1]["reason"] == reason


def test_ema_levels_move_with_the_fill(conn):
    desk(conn, Store(), "1.2805").open(trade(**EMA))
    assert conn.execute("SELECT entry_price, stop_price, target_price FROM position").fetchone() == (D("1.28060"), D("1.27710"), D("1.28410"))


@pytest.mark.parametrize("lost,ok", [(".0119", True), (".0120", False)])
def test_ema_stops_after_losing_120_pips_in_a_day(conn, lost, ok):
    store = Store()
    d = desk(conn, store)
    d.open(trade(**EMA))
    conn.execute("UPDATE position SET status = 'closed', closed_at = %s, exit_price = entry_price - %s, pnl = 0", (NOW, D(lost)))
    d.open(trade(**EMA))
    assert store.events[-1]["event"] == ("opened" if ok else "refused")
    d.open(trade())
    assert store.events[-1]["event"] == "opened"           # the limit is the strategy's own


def test_each_open_trade_is_managed_and_ema_ignores_the_event_exit(conn):
    store = Store(exit_by=NOW - timedelta(minutes=5))
    d = desk(conn, store)
    d.open(trade()), d.open(trade(**EMA)), d.open(trade(**EMA))
    conn.execute("UPDATE position SET opened_at = opened_at - interval '3 hours'")
    d.manage(both(QUIET))
    assert [e["event"] for e in store.events] == ["opened"] * 3 + ["closed"]
    d.price = D("1.276")
    d.manage(both(QUIET))
    assert rows(conn, "position WHERE status = 'open'") == 0


@pytest.mark.parametrize("t", [trade(stop=1.2805), trade(target=1.27995), trade("short", stop=1.279, target=1.26)])
def test_price_past_the_levels_is_refused(conn, t):
    store = Store()
    desk(conn, store).open(t)
    assert store.events[-1]["event"] == "refused" and rows(conn, "decision_cycle") == 0


def test_failed_risk_check_means_no_trade(conn, monkeypatch):
    monkeypatch.setattr(risk_service, "check_trade", lambda *a: 1 / 0)
    store = Store()
    desk(conn, store).open(trade())
    assert store.events[-1]["reason"] == "no risk check was recorded" and rows(conn, "position") == 0


def test_an_approval_without_a_row_is_not_enough(conn, monkeypatch):
    monkeypatch.setattr(risk_service, "check_trade", lambda *a: risk_service.RiskVerdict(D(0), 0, True, 999, None))
    desk(conn, Store()).open(trade())
    assert rows(conn, "position") == 0


@pytest.mark.parametrize("loss,level,share", [("-9.99", 0, 1), ("-10", 1, .5), ("-20", 2, 0), ("-30", 3, 0)])
def test_daily_limits(conn, loss, level, share):
    """1,000 USD of equity, so 10 USD is 1%."""
    conn.execute("""INSERT INTO position (instrument, side, units, entry_price, stop_price, target_price, status, closed_at, pnl)
                    VALUES ('GBPUSD', 'BUY', 1, 1.3, 1.2, 1.4, 'closed', %s, %s)""", (NOW, D(loss)))
    store = Store()
    desk(conn, store).open(trade())
    assert conn.execute("SELECT limit_level FROM risk_check").fetchone()[0] == level
    full = pt.size(D("1.2801"), D("1.27"))
    if share:
        assert conn.execute("SELECT units FROM position WHERE status = 'open'").fetchone()[0] == int(full * share)
    else:
        assert "daily loss limit" in store.events[-1]["reason"] and rows(conn, "position") == 1


def test_overnight_loss_counts_today(conn):
    opened(conn)
    conn.execute("UPDATE position SET opened_at = now() - interval '3 days', units = 10000")
    pnl, level = risk_service.refresh_day(conn, desk(conn, Store()).day, D(1000), D("1.2771"))
    assert (pnl, level) == (D("-3.000"), 3)


def test_halt_closes_the_open_trade(conn):
    store = opened(conn)
    conn.execute("UPDATE position SET units = 10000")
    desk(conn, store, "1.2765").manage(both(QUIET))
    assert store.events[-1]["reason"] == "risk_halt"
    assert conn.execute("SELECT status, exit_reason, exit_price FROM position").fetchone() == ("closed", "risk_halt", D("1.27640"))


@pytest.mark.parametrize("t,path,price,why,exit_", [
    (trade(), [QUIET, (1.28, 1.301, 1.279, 1.30)], "1.30", "target", "1.29990"),
    (trade(), [QUIET, (1.28, 1.31, 1.26, 1.30)], "1.30", "stop", "1.26990"),         # both in one hour: the stop counts
    (trade(), [QUIET, (1.26, 1.262, 1.25, 1.26)], "1.26", "stop", "1.25990"),        # a gap
    (trade("short", 1.28, 1.29, 1.26), [QUIET, (1.28, 1.281, 1.259, 1.26)], "1.26", "target", "1.26010"),
    (trade(), [QUIET], "1.269", "stop", "1.26890"),                                  # crossed since the last full hour
    (trade(strategy="london_breakout v1 (x)"), [QUIET] * 12, "1.28", "time", "1.27990"),
])
def test_exits(conn, t, path, price, why, exit_):
    store = opened(conn, t, hours_ago=len(path))
    desk(conn, store, price).manage(both(*path))
    assert (store.events[-1]["event"], store.events[-1]["reason"]) == ("closed", why)
    assert conn.execute("SELECT exit_price FROM position").fetchone()[0] == D(exit_)
    assert rows(conn, "fill") == 2


def test_bars_before_the_entry_are_ignored(conn):
    store = opened(conn, hours_ago=1)
    desk(conn, store).manage(both((1.28, 1.31, 1.25, 1.28), QUIET))
    assert rows(conn, "fill") == 1


def test_trade_closes_before_a_high_impact_event(conn):
    store = opened(conn, exit_by=NOW - timedelta(minutes=5))
    desk(conn, store).manage(both(QUIET))
    assert store.events[-1]["reason"] == "event"


def test_posaidon_own_trade_is_left_alone(conn):
    conn.execute("INSERT INTO position (instrument, side, units, entry_price, stop_price, target_price) VALUES ('GBPUSD', 'BUY', 1, 1.29, 1.285, 1.4)")
    store = Store()
    d = desk(conn, store)
    d.manage(both(QUIET)), d.open(trade("short", 1.28, 1.29, 1.26))
    assert rows(conn, "fill") == 0 and store.events[-1]["reason"] == "a trade in the other direction is open"


def test_only_strategy_trades_are_picked(conn):
    good = trade()
    assert desk(conn, Store([good, trade(strategy="connection test (x)")])).approved() == [good]


def test_stale_price_stops_everything(monkeypatch, conn):
    monkeypatch.setattr(pt, "market_open", lambda now: True)
    monkeypatch.setattr(pt, "last_price", lambda: (1.28, NOW - timedelta(hours=1)))
    store = Store([trade()])
    assert pt.trade_on_paper(store, both(QUIET), "h", "e") == 1 and not store.events and rows(conn, "position") == 0


