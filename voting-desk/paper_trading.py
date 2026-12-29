"""Takes a trade the voting desk approved through the daily-loss limits to a paper position, and closes it again.

It reuses posaidon's own parts: the 1%, 2% and 3% limits in app_risk/risk_service.py, the paper broker in
src/desk/broker.py and the register in Lakebase. No order leaves Databricks.

Every doubt means no trade: a price that is not fresh, a failed risk check, or no risk_check row in the register.
The limits run inside this job, under the job's own login. The posaidon-risk app keeps them apart, and is the better choice
before any real money.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from strategy_desk.bars import HOUR, last_price
from strategy_desk.strategies import STRATEGIES
from voting_desk.evidence import market_open
from voting_desk.store import _time

REPO = Path(__file__).resolve().parent.parent
sys.path += [str(REPO / "src" / "desk"), str(REPO / "app_risk")]      # both hold the same lakebase.py
import broker as brk  # noqa: E402
import risk_service  # noqa: E402

EQUITY = Decimal("1000")             # USD, as RISK_EQUITY_USD in app_risk/app.yaml
RISK_PER_TRADE = Decimal("0.005")    # lost if the stop is hit. Part 1 allows at most 1%, Part 2 asks for 0.25% to 0.5%
MAX_UNITS = 10_000                   # posaidon's standard size
SIDE_COST = Decimal("0.0001")        # 1 pip on the way in and 1 on the way out, as in the back-test
MAX_AGE = timedelta(minutes=30)      # an approval older than this is missed, not chased
FRESH_PRICE = timedelta(minutes=10)


def d5(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP)


def size(entry: Decimal, stop: Decimal) -> int:
    return min(MAX_UNITS, int(EQUITY * RISK_PER_TRADE / (abs(entry - stop) + SIDE_COST)))


def exit_of(pos: dict, hourly: pd.DataFrame, hold_hours: int, exit_by: datetime | None, price: Decimal,
            now: datetime) -> tuple[Decimal, str] | None:
    """Where and why an open trade ends, or None. Bars count from the first full hour after it opened."""
    sign = 1 if pos["side"] == "BUY" else -1
    stop, target = float(pos["stop_price"]), float(pos["target_price"])
    path = hourly[hourly.index >= pd.Timestamp(pos["opened_at"]).ceil("h")]
    for i, (at, r) in enumerate(path.iterrows(), 1):
        if exit_by and at + HOUR > exit_by:
            break
        worst, best = (r.low, r.high) if sign == 1 else (r.high, r.low)
        if sign * (worst - stop) <= 0:
            return d5(r.open if sign * (r.open - stop) < 0 else stop), "stop"      # a gap fills at the open
        if sign * (best - target) >= 0:
            return d5(target), "target"
        if i >= hold_hours:
            return d5(r.close), "time"
    if sign * (price - pos["stop_price"]) <= 0:
        return price, "stop"
    if exit_by and now >= exit_by:
        return price, "event"
    return None


class PaperDesk:
    def __init__(self, conn, store, price: Decimal, now: datetime):
        self.conn, self.store, self.price, self.now = conn, store, price, now
        self.day = now.astimezone(ZoneInfo("America/New_York")).date()
        self.broker = brk.PaperBroker()

    def note(self, decision_id, event, reason, direction, strategy, units=None, price=None, pnl=None, position=None):
        print(f"PAPER {event}: {direction} {strategy}. {reason}")
        self.store.insert("paper_trades", [dict(
            decision_id=str(decision_id).replace("-", ""), at=self.now.isoformat(), event=event, reason=reason,
            direction=direction, strategy=strategy, units=units, price=None if price is None else float(price),
            pnl_usd=None if pnl is None else float(pnl), position_id=position and str(position))])

    def open_trade(self) -> dict | None:
        """The open position, whoever opened it, with the decision behind it."""
        cur = self.conn.execute(
            """SELECT p.*, c.cycle_id, c.strategy_id FROM position p
               LEFT JOIN broker_order o ON o.position_id = p.position_id AND o.cycle_id IS NOT NULL
               LEFT JOIN decision_cycle c ON c.cycle_id = o.cycle_id
               WHERE p.status = 'open' LIMIT 1""")
        row = cur.fetchone()
        return dict(zip([c.name for c in cur.description], row)) if row else None

    def manage(self, hourly: pd.DataFrame) -> None:
        """Updates the day's result, then closes our open trade if its time has come or the day is halted."""
        with self.conn.transaction():
            _, level = risk_service.refresh_day(self.conn, self.day, EQUITY, self.price)
        pos = self.open_trade()
        hold = {s.name: s.hold_hours for s in STRATEGIES}
        if not pos or pos["strategy_id"] not in hold:       # posaidon's own desk manages its own trades
            return
        got = self.store.sql(f"""SELECT date_format(exit_by, "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX") FROM {self.store.desk}.decisions
                                 WHERE decision_id = :id""", id=pos["cycle_id"].hex)
        end = exit_of(pos, hourly, hold[pos["strategy_id"]], _time(got[0][0]) if got else None, self.price, self.now)
        if not end and level >= 3:
            end = self.price, "risk_halt"
        if not end:
            return
        sign = 1 if pos["side"] == "BUY" else -1
        paid = end[0] - sign * SIDE_COST
        with self.conn.transaction():
            pnl = brk.close_position(self.conn, self.broker, pos, paid, end[1])
            risk_service.refresh_day(self.conn, self.day, EQUITY, self.price)
        self.note(pos["cycle_id"], "closed", end[1], "long" if sign == 1 else "short", pos["strategy_id"], pos["units"],
                  paid, pnl, pos["position_id"])

    def approved(self) -> list[dict]:
        """Fresh TRADE decisions on proposals from the Strategy desk that have not been dealt with yet."""
        keys = ("decision_id", "direction", "stop", "target", "strategy")
        got = self.store.sql(f"""SELECT d.decision_id, d.direction, d.stop, d.target, d.strategy FROM {self.store.desk}.decisions d
            JOIN {self.store.desk}.proposals p ON p.proposal_id = d.proposal_id
            WHERE d.outcome = 'TRADE' AND d.decided_at >= CAST(:since AS TIMESTAMP)
              AND NOT EXISTS (SELECT 1 FROM {self.store.desk}.paper_trades t WHERE t.decision_id = d.decision_id)
            ORDER BY d.score DESC""", since=(self.now - MAX_AGE).isoformat())
        names = {s.name for s in STRATEGIES}
        return [r for r in (dict(zip(keys, g)) for g in got) if r["strategy"].split(" ")[0] in names]

    def open(self, t: dict) -> None:
        """Records the decision, asks for the risk verdict, and opens the trade only if the register says approved."""
        name, version = t["strategy"].split(" ")[0], int(t["strategy"].split(" ")[1].lstrip("v"))
        sign, side = (1, "BUY") if t["direction"] == "long" else (-1, "SELL")
        entry, stop, target = self.price + sign * SIDE_COST, d5(t["stop"]), d5(t["target"])

        def refuse(why):
            self.note(t["decision_id"], "refused", why, t["direction"], name)

        if self.open_trade():
            return refuse("a trade is already open")
        if sign * (self.price - stop) <= 0 or sign * (target - entry) <= 0:
            return refuse("the price has already gone past the stop or the target")
        units = size(entry, stop)
        if units < 1:
            return refuse("the stop is too far away for this account")
        with self.conn.transaction():
            self.conn.execute("INSERT INTO session_day (session_date) VALUES (%s) ON CONFLICT DO NOTHING", (self.day,))
            # The register allows one row per bar_ts, so it holds the time of the decision, not of a bar.
            self.conn.execute(
                """INSERT INTO decision_cycle (cycle_id, session_date, bar_ts, instrument, strategy_id, strategy_version,
                       candidate_side, entry, stop, target, final_decision)
                   VALUES (%s, %s, %s, 'GBPUSD', %s, %s, %s, %s, %s, %s, %s)""",
                (t["decision_id"], self.day, datetime.now(timezone.utc), name, version, side, entry, stop, target, side))
        try:
            with self.conn.transaction():
                risk_service.check_trade(self.conn, t["decision_id"], self.day, EQUITY, units, self.price)
        except Exception as e:  # noqa: BLE001 - whatever went wrong, no verdict means no trade
            print(f"risk check failed: {type(e).__name__}: {e}")
        # Trust only the row in the register.
        row = self.conn.execute("SELECT approved, units_allowed, veto_reason FROM risk_check WHERE cycle_id = %s",
                                (t["decision_id"],)).fetchone()
        if row is None:
            return refuse("no risk check was recorded")
        if not row[0]:
            return refuse(f"risk check: {row[2]}")
        with self.conn.transaction():
            position = brk.open_position(self.conn, self.broker, t["decision_id"], side, int(row[1]), entry, stop, target)
            self.conn.execute("UPDATE session_day SET trades_count = trades_count + 1 WHERE session_date = %s", (self.day,))
        self.note(t["decision_id"], "opened", f"stop {stop}, target {target}", t["direction"], name, int(row[1]), entry,
                  position=position)


def trade_on_paper(store, hourly: pd.DataFrame, host: str, endpoint: str, new_trades: bool = True) -> int:
    """One pass: exits, then new trades. Returns 1 if it could not do its work, else 0."""
    os.environ["LAKEBASE_HOST"], os.environ["LAKEBASE_ENDPOINT"] = host, endpoint
    now = datetime.now(timezone.utc)
    if not market_open(now):
        return 0
    try:
        price, at = last_price()
        if now - at > FRESH_PRICE:
            raise RuntimeError(f"the last price is from {at:%Y-%m-%d %H:%M} UTC")
        import lakebase      # signs in to Databricks when it is loaded
        with lakebase.connect(autocommit=True) as conn:
            desk = PaperDesk(conn, store, d5(price), now)
            desk.manage(hourly)
            for t in desk.approved() if new_trades else []:
                desk.open(t)
        return 0
    except Exception as e:  # noqa: BLE001 - the votes are saved either way; the job reports the failure
        print(f"PAPER FAILED, no new trade: {type(e).__name__}: {e}")
        return 1
