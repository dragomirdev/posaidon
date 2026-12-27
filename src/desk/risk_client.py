"""
risk_client.py – how the decision cycle talks to the independent risk service

Purpose
    The decision cycle never decides about risk itself. It asks the
    posaidon-risk app (app_risk/) over HTTP, and then trusts only what the risk
    service wrote to Lakebase:
      - refresh(): at the start of every cycle, so the day's result and halt
        level are current before open trades are managed
      - check(): for a proposed trade; the risk service writes the verdict to
        risk_check
    Fails closed: if the risk service cannot be reached or answers with an
    error, refresh() raises (the cycle stops) and check() returns None (no
    trade).

Configuration
    The app name, posaidon-risk by default. The app's URL is looked up through
    the Databricks SDK, and requests carry the caller's Databricks token.
"""
import requests
from databricks.sdk import WorkspaceClient

_ws = WorkspaceClient()
TIMEOUT_S = 30


# -----------------------------------------------------------------------------
# _post
# Sends one authenticated request to the risk service app.
#
# Parameters
#   app_name : the app's name, for example posaidon-risk
#   path     : /refresh or /check
#   body     : the JSON body
#
# Returns
#   The JSON answer. Raises on any network or HTTP error.
# -----------------------------------------------------------------------------
def _post(app_name: str, path: str, body: dict) -> dict:
    url = _ws.apps.get(name=app_name).url.rstrip("/") + path
    headers = _ws.config.authenticate()          # {"Authorization": "Bearer ..."}
    r = requests.post(url, json=body, headers=headers, timeout=TIMEOUT_S)
    r.raise_for_status()
    return r.json()


# -----------------------------------------------------------------------------
# refresh
# Asks the risk service to recalculate today's result and halt level.
#
# Parameters
#   app_name    : the risk app's name
#   session_day : the trading day (date)
#
# Returns
#   {"daily_pnl_pct": ..., "limit_level": ...}. Raises if the risk service
#   cannot be reached: without it the desk must not trade.
# -----------------------------------------------------------------------------
def refresh(app_name: str, session_day) -> dict:
    return _post(app_name, "/refresh", {"session_date": str(session_day)})


# -----------------------------------------------------------------------------
# check
# Asks the risk service to check one proposed trade. The decision must already
# be committed, because the risk check references it.
#
# Parameters
#   app_name    : the risk app's name
#   cycle_id    : the decision to check
#   session_day : the trading day (date)
#   units       : the size the desk wants
#
# Returns
#   The verdict as a dict, or None if the risk service could not be reached
#   (fail closed: no trade).
# -----------------------------------------------------------------------------
def check(app_name: str, cycle_id: str, session_day, units: int) -> dict | None:
    try:
        return _post(app_name, "/check",
                     {"cycle_id": str(cycle_id), "session_date": str(session_day), "units": units})
    except Exception as exc:                      # network, timeout, HTTP error
        print(f"risk service unavailable, no trade: {exc}")
        return None
