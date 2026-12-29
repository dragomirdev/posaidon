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

from strategy_desk.bars import BAR, last_price
from strategy_desk.strategies import STRATEGIES, Strategy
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
MAX_OPEN = 3                         # in all, and always in one direction
FRESH_PRICE = timedelta(minutes=10)


def d5(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP)


def size(entry: Decimal, stop: Decimal) -> int:
    return min(MAX_UNITS, int(EQUITY * RISK_PER_TRADE / (abs(entry - stop) + SIDE_COST)))


def exit_of(pos: dict, bars: pd.DataFrame, strategy: Strategy, exit_by: datetime | None, price: Decimal,
            now: datetime) -> tuple[Decimal, str] | None:
    """Where and why an open trade ends, or None. Bars count from the first whole one after it opened."""
    sign = 1 if pos["side"] == "BUY" else -1
    step = BAR[strategy.feed]
    exit_by = exit_by if strategy.closes_before_news else None
    path = bars[bars.index >= pd.Timestamp(pos["opened_at"]).ceil(step)]
    if exit_by:
        path = path[path.index + step <= exit_by]
    done = strategy.exit(path, sign, *(float(pos[k]) for k in ("entry_price", "stop_price", "target_price")), strategy.hold_hours)
    if done:
        return d5(done[0]), done[1]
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

    def open_trades(self) -> list[dict]:
        """The open positions, whoever opened them, with the decision behind each."""
        cur = self.conn.execute(
            """SELECT p.*, c.cycle_id, c.strategy_id FROM position p
               LEFT JOIN broker_order o ON o.position_id = p.position_id AND o.cycle_id IS NOT NULL
               LEFT JOIN decision_cycle c ON c.cycle_id = o.cycle_id
               WHERE p.status = 'open' ORDER BY p.opened_at""")
        return [dict(zip([c.name for c in cur.description], row)) for row in cur.fetchall()]

    def lost_today(self, strategy: str) -> Decimal:
        """Pips lost by the strategy's trades that closed today (UTC); negative if they gained."""
        return -self.conn.execute(
            """SELECT COALESCE(SUM(CASE WHEN p.side = 'BUY' THEN p.exit_price - p.entry_price ELSE p.entry_price - p.exit_price END), 0)
               FROM position p JOIN broker_order o ON o.position_id = p.position_id JOIN decision_cycle c ON c.cycle_id = o.cycle_id
               WHERE p.status = 'closed' AND c.strategy_id = %s AND (p.closed_at AT TIME ZONE 'UTC')::date = %s""",
            (strategy, self.now.date())).fetchone()[0] / brk.PIP

    def manage(self, bars: dict[str, pd.DataFrame]) -> None:
        """Updates the day's result, then closes each of our open trades whose time has come, or all if the day is halted."""
        with self.conn.transaction():
            _, level = risk_service.refresh_day(self.conn, self.day, EQUITY, self.price)
        ours = {s.name: s for s in STRATEGIES}
        for pos in self.open_trades():
            if pos["strategy_id"] in ours:                  # posaidon's own desk manages its own trades
                self.close_if_due(pos, ours[pos["strategy_id"]], bars, level)

    def close_if_due(self, pos: dict, strategy: Strategy, bars: dict[str, pd.DataFrame], level: int) -> None:
        got = self.store.sql(f"""SELECT date_format(exit_by, "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX") FROM {self.store.desk}.decisions
                                 WHERE decision_id = :id""", id=pos["cycle_id"].hex)
        end = exit_of(pos, bars[strategy.feed], strategy, _time(got[0][0]) if got else None, self.price, self.now)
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
        keys = ("decision_id", "direction", "entry", "stop", "target", "strategy")
        got = self.store.sql(f"""SELECT d.decision_id, d.direction, d.entry, d.stop, d.target, d.strategy FROM {self.store.desk}.decisions d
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

        strategy = next(s for s in STRATEGIES if s.name == name)
        if strategy.max_open > 1:         # its stop and target are distances from the price it really gets
            stop, target = d5(entry + stop - d5(t["entry"])), d5(entry + target - d5(t["entry"]))
        still = self.open_trades()
        if any(p["side"] != side for p in still):
            return refuse("a trade in the other direction is open")
        if len(still) >= MAX_OPEN:
            return refuse(f"{MAX_OPEN} trades are already open")
        if sum(p["strategy_id"] == name for p in still) >= strategy.max_open:
            return refuse("this strategy already has its trades open")
        if strategy.day_limit_pips and self.lost_today(name) >= strategy.day_limit_pips:
            return refuse(f"this strategy has lost {strategy.day_limit_pips} pips today")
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


def trade_on_paper(store, bars: dict[str, pd.DataFrame], host: str, endpoint: str, new_trades: bool = True) -> int:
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
            conn.execute("SELECT pg_advisory_lock(5813)")     # the hourly and the 5-minute job take turns
            desk = PaperDesk(conn, store, d5(price), now)
            desk.manage(bars)
            for t in desk.approved() if new_trades else []:
                desk.open(t)
        return 0
    except Exception as e:  # noqa: BLE001 - the votes are saved either way; the job reports the failure
        print(f"PAPER FAILED, no new trade: {type(e).__name__}: {e}")
        return 1
