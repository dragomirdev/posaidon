"""
risk_service.py – the independent daily-loss limits

Purpose
    Checks every proposed trade against the day's result and can veto it. The
    limits live here and nowhere else, so no strategy version and no agent can
    loosen them. Runs with its own Lakebase role, separate from the agents.

The three limits (loss in percent of account equity, for the day)
    1%  : trading continues at half size
    2%  : no new trades for the rest of the day
    3%  : open trades are closed and the session is halted

Used by
    30_decision_cycle.py before any order, and the desk MCP app
    (get_risk_status) for read-only checks.
"""
from dataclasses import dataclass
from decimal import Decimal

LIMITS = [(Decimal("3"), 3), (Decimal("2"), 2), (Decimal("1"), 1)]   # loss %, level


@dataclass(frozen=True)
class RiskVerdict:
    daily_pnl_pct: Decimal   # day's result in percent (negative = loss)
    limit_level: int         # 0 none, 1/2/3 = limit reached
    approved: bool           # may the trade go ahead?
    units: int               # size allowed (halved at level 1)
    veto_reason: str | None  # why not, if vetoed


# -----------------------------------------------------------------------------
# day_result_pct
# Calculates the day's result: closed trades plus open trades marked at the
# latest close, as a percentage of account equity.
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
           WHERE (opened_at AT TIME ZONE 'America/New_York')::date = %(day)s""",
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
# check_trade
# Decides whether a proposed trade may go ahead, and at what size. Also raises
# the session's halt level when a limit is reached, so later cycles see it.
#
# Parameters
#   conn        : an open psycopg connection to Lakebase (inside the caller's
#                 transaction)
#   session_day : the trading day (New York date)
#   equity      : account equity at the start of the day
#   last_close  : latest GBP/USD close
#   units       : the size the strategy wants to trade
#
# Returns
#   A RiskVerdict with the result, the level, the decision and the size.
# -----------------------------------------------------------------------------
def check_trade(conn, session_day, equity: Decimal, last_close: Decimal, units: int) -> RiskVerdict:
    pnl = day_result_pct(conn, session_day, equity, last_close)
    level = max(limit_level_for(pnl), _current_halt_level(conn, session_day))
    conn.execute(
        """UPDATE session_day
           SET daily_pnl_pct = %(pnl)s,
               halt_level = GREATEST(halt_level, %(lvl)s),
               status = CASE WHEN %(lvl)s >= 3 THEN 'halted' ELSE status END
           WHERE session_date = %(day)s""",
        {"pnl": pnl, "lvl": level, "day": session_day})
    if level >= 2:
        return RiskVerdict(pnl, level, False, 0, f"daily loss limit {level}% reached")
    if level == 1:
        return RiskVerdict(pnl, level, True, max(1, units // 2), None)
    return RiskVerdict(pnl, level, True, units, None)


# -----------------------------------------------------------------------------
# _current_halt_level
# Reads the highest limit level already reached today. Levels never go down
# during a day, even if the result recovers.
#
# Parameters
#   conn        : an open psycopg connection to Lakebase
#   session_day : the trading day
#
# Returns
#   The stored halt level, 0 to 3.
# -----------------------------------------------------------------------------
def _current_halt_level(conn, session_day) -> int:
    row = conn.execute("SELECT halt_level FROM session_day WHERE session_date = %s",
                       (session_day,)).fetchone()
    return int(row[0]) if row else 0
