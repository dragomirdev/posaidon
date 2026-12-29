"""
app_risk/risk_service.py – the daily-loss limits

Purpose
    The rules of the independent risk service. Works out the day's result and
    maps it to a limit level. The limits are written here and nowhere else:
    they are not in any strategy file, and the strategy register rejects a
    strategy file that tries to set them, so no strategy version and no agent
    can loosen them.

The three limits (loss in percent of account equity, for the day)
    1%  : trading continues at half size
    2%  : no new trades for the rest of the day
    3%  : open trades are closed and the session is halted
    Levels never go down during a day, even if the result recovers.

Used by
    app_risk/app.py, the posaidon-risk app, and voting-desk/paper_trading.py,
    which runs these same rules inside its job. Nothing else writes risk checks.
"""
from dataclasses import dataclass
from decimal import Decimal

INSTRUMENT = "GBPUSD"
LIMITS = [(Decimal("3"), 3), (Decimal("2"), 2), (Decimal("1"), 1)]   # loss %, level


@dataclass(frozen=True)
class RiskVerdict:
    daily_pnl_pct: Decimal   # day's result in percent (negative = loss)
    limit_level: int         # 0 none, 1/2/3 = limit reached
    approved: bool           # may the trade go ahead?
    units: int               # size allowed (halved at level 1)
    veto_reason: str | None  # why not, if vetoed


# -----------------------------------------------------------------------------
# latest_close
# Reads the latest GBP/USD close from the synced table features_live, so the
# risk service values open trades from the market data, not from a number the
# caller sends.
#
# Parameters
#   conn : an open psycopg connection to Lakebase
#
# Returns
#   The latest close as a Decimal.
# -----------------------------------------------------------------------------
def latest_close(conn) -> Decimal:
    row = conn.execute(
        "SELECT close FROM features_live WHERE instrument = %s ORDER BY bar_ts DESC LIMIT 1",
        (INSTRUMENT,)).fetchone()
    if row is None:
        raise RuntimeError("no bars in features_live")
    return Decimal(row[0])


# -----------------------------------------------------------------------------
# day_result_pct
# Calculates the day's result: trades closed today plus open trades marked at
# the latest close, as a percentage of account equity. A trade held overnight
# counts in full until it closes, so its loss cannot escape the limits.
#
# Parameters
#   conn        : an open psycopg connection to Lakebase
#   session_day : the trading day (New York date)
#   equity      : account equity at the start of the day, in account currency
#   last_close  : latest GBP/USD close, used to value open trades
#
# Returns
#   The result in percent, negative for a loss, as a Decimal.
# -----------------------------------------------------------------------------
def day_result_pct(conn, session_day, equity: Decimal, last_close: Decimal) -> Decimal:
    row = conn.execute(
        """SELECT
             COALESCE(SUM(pnl) FILTER (WHERE status = 'closed'), 0),
             COALESCE(SUM(CASE WHEN side = 'BUY' THEN (%(px)s - entry_price) * units
                               ELSE (entry_price - %(px)s) * units END)
                      FILTER (WHERE status = 'open'), 0)
           FROM position
           WHERE status = 'open' OR (closed_at AT TIME ZONE 'America/New_York')::date = %(day)s""",
        {"px": last_close, "day": session_day}).fetchone()
    return ((Decimal(row[0]) + Decimal(row[1])) / equity * 100).quantize(Decimal("0.001"))


# -----------------------------------------------------------------------------
# limit_level_for
# Maps the day's result to a limit level.
#
# Parameters
#   pnl_pct : the day's result in percent, negative for a loss
#
# Returns
#   3, 2 or 1 if the 3%, 2% or 1% loss limit is reached, otherwise 0.
# -----------------------------------------------------------------------------
def limit_level_for(pnl_pct: Decimal) -> int:
    for loss, level in LIMITS:
        if pnl_pct <= -loss:
            return level
    return 0


# -----------------------------------------------------------------------------
# refresh_day
# Recalculates the day's result and raises the halt level if a limit has been
# reached. Called at the start of every decision cycle, so a 3% loss halts the
# session (and closes open trades) even when no new trade is proposed.
#
# Parameters
#   conn        : an open psycopg connection to Lakebase, inside a transaction
#   session_day : the trading day
#   equity      : account equity for the limits
#   last_close  : a fresh price, for a run that does not keep features_live up
#                 to date (voting-desk/paper_trading.py); normally left out
#
# Returns
#   (result in percent, limit level now in force).
# -----------------------------------------------------------------------------
def refresh_day(conn, session_day, equity: Decimal, last_close: Decimal | None = None) -> tuple[Decimal, int]:
    conn.execute("INSERT INTO session_day (session_date) VALUES (%s) "
                 "ON CONFLICT (session_date) DO NOTHING", (session_day,))
    pnl = day_result_pct(conn, session_day, equity, latest_close(conn) if last_close is None else last_close)
    stored = conn.execute("SELECT halt_level FROM session_day WHERE session_date = %s",
                          (session_day,)).fetchone()[0]
    level = max(limit_level_for(pnl), int(stored))
    conn.execute(
        """UPDATE session_day
           SET daily_pnl_pct = %(pnl)s,
               halt_level = %(lvl)s,
               status = CASE WHEN %(lvl)s >= 3 THEN 'halted' ELSE status END
           WHERE session_date = %(day)s""",
        {"pnl": pnl, "lvl": level, "day": session_day})
    return pnl, level


# -----------------------------------------------------------------------------
# check_trade
# Decides whether a proposed trade may go ahead, and at what size, and writes
# the verdict to risk_check. Only this function writes risk checks.
#
# Parameters
#   conn        : an open psycopg connection to Lakebase, inside a transaction
#   cycle_id    : the decision being checked (already committed by the desk)
#   session_day : the trading day
#   equity      : account equity for the limits
#   units       : the size the desk wants to trade
#   last_close  : see refresh_day
#
# Returns
#   A RiskVerdict with the result, the level, the decision and the size.
# -----------------------------------------------------------------------------
def check_trade(conn, cycle_id: str, session_day, equity: Decimal, units: int,
                last_close: Decimal | None = None) -> RiskVerdict:
    pnl, level = refresh_day(conn, session_day, equity, last_close)
    if level >= 2:
        verdict = RiskVerdict(pnl, level, False, 0, f"daily loss limit {level}% reached")
    elif level == 1:
        verdict = RiskVerdict(pnl, level, True, max(1, units // 2), None)
    else:
        verdict = RiskVerdict(pnl, level, True, units, None)
    conn.execute(
        """INSERT INTO risk_check (cycle_id, daily_pnl_pct, limit_level, approved, veto_reason, units_allowed)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (cycle_id, verdict.daily_pnl_pct, verdict.limit_level, verdict.approved,
         verdict.veto_reason, verdict.units))
    return verdict
