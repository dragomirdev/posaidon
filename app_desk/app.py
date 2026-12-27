"""
app_desk/app.py – MCP server for the live register

Purpose
    Runs as a Databricks App and gives the voting agents two read-only tools
    over MCP: get_open_position and get_risk_status. They read the live
    register in Lakebase, which changes every five minutes, so they cannot be
    served from Delta like get_live_strategy and get_latest_features.

Safety
    The app's service principal has a Lakebase role with SELECT on the
    trading_live tables only. The tools cannot change anything.

Run
    Started by the bundle. Needs LAKEBASE_HOST and LAKEBASE_ENDPOINT; the
    app's source folder includes lakebase.py from src/desk.
"""
import os
from decimal import Decimal

from mcp.server.fastmcp import FastMCP

import lakebase

LIMITS_PCT = [1, 2, 3]
mcp = FastMCP("posaidon-desk", host="0.0.0.0",
              port=int(os.environ.get("DATABRICKS_APP_PORT", "8000")), stateless_http=True)


# -----------------------------------------------------------------------------
# get_open_position  (MCP tool)
# Returns the current GBP/USD trade, so an agent knows whether the desk is
# already in the market and where its stop is.
#
# Parameters
#   none
#
# Returns
#   A dict with side, units, entry, stop, target, trailing stop and open time,
#   or {"open": False} if there is no open trade.
# -----------------------------------------------------------------------------
@mcp.tool(name="get_open_position",
          description="The current GBP/USD trade with its stop, target and trailing level. Read-only.")
def get_open_position() -> dict:
    with lakebase.connect(autocommit=True) as conn:
        row = conn.execute(
            """SELECT side, units, entry_price, stop_price, target_price, trailing_stop, opened_at
               FROM position WHERE status = 'open' AND instrument = 'GBPUSD'""").fetchone()
    if row is None:
        return {"open": False}
    keys = ["side", "units", "entry", "stop", "target", "trailing_stop", "opened_at"]
    return {"open": True, **{k: (str(v) if v is not None else None) for k, v in zip(keys, row)}}


# -----------------------------------------------------------------------------
# get_risk_status  (MCP tool)
# Returns today's result against the daily-loss limits, as last recorded by
# the independent risk service.
#
# Parameters
#   none
#
# Returns
#   A dict with the session date, status, result in percent, the limit level
#   reached and how far the result is from the next limit.
# -----------------------------------------------------------------------------
@mcp.tool(name="get_risk_status",
          description="Today's profit or loss against the 1%, 2% and 3% daily-loss limits. Read-only.")
def get_risk_status() -> dict:
    with lakebase.connect(autocommit=True) as conn:
        row = conn.execute(
            """SELECT session_date, status, daily_pnl_pct, halt_level
               FROM session_day ORDER BY session_date DESC LIMIT 1""").fetchone()
    if row is None:
        return {"session": None}
    pnl, level = Decimal(row[2]), int(row[3])
    next_limit = next((l for l in LIMITS_PCT if l > level), None)
    return {"session_date": str(row[0]), "status": row[1], "daily_pnl_pct": str(pnl),
            "limit_level": level,
            "room_to_next_limit_pct": str(pnl + next_limit) if next_limit else "0"}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
