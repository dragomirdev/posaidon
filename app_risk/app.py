"""
app_risk/app.py – the independent risk service (Databricks App posaidon-risk)

Purpose
    The desk's safety brake, separate from everything that wants to trade.
    The decision cycle asks it two things over HTTP:
      POST /refresh  {"session_date": "2026-12-23"}
          recalculates today's result and raises the halt level if a limit
          is reached; called at the start of every cycle
      POST /check    {"cycle_id": "...", "session_date": "...", "units": 10000}
          checks one proposed trade, writes the verdict to risk_check and
          returns it
    GET /health answers "ok".

Why an app, and why its own identity
    - It runs as its own process, so a fault in the decision cycle cannot
      skip it, and the desk does not trade unless a risk_check row exists.
    - It runs as the app's own service principal, which has the Lakebase role
      posaidon_risk. Only that role may insert into risk_check and change the
      day's result and halt level in session_day (see
      src/desk/02b_lakebase_roles.sql).
    - The account equity used for the limits is the app's own setting
      (RISK_EQUITY_USD), not a number sent by the desk.
    - The desk sends only the cycle ID and the size it wants; the risk service
      reads positions and the latest close from Lakebase itself.

Configuration (app.yaml)
    LAKEBASE_HOST, LAKEBASE_ENDPOINT, LAKEBASE_DATABASE : as for the desk app
    RISK_EQUITY_USD : account equity for the daily-loss limits

Run
    Started by the bundle and by the morning job (free-account apps stop after
    24 hours). Callers authenticate with their Databricks token, as for any
    Databricks App.
"""
import os
from datetime import date
from decimal import Decimal

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import lakebase
import risk_service

EQUITY = Decimal(os.environ.get("RISK_EQUITY_USD", "1000"))
app = FastAPI(title="posaidon-risk")


class RefreshRequest(BaseModel):
    session_date: date


class CheckRequest(BaseModel):
    cycle_id: str
    session_date: date
    units: int


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/refresh")
def refresh(req: RefreshRequest) -> dict:
    with lakebase.connect() as conn:
        with conn.transaction():
            pnl, level = risk_service.refresh_day(conn, req.session_date, EQUITY)
    return {"daily_pnl_pct": str(pnl), "limit_level": level}


@app.post("/check")
def check(req: CheckRequest) -> dict:
    if req.units <= 0:
        raise HTTPException(status_code=400, detail="units must be positive")
    with lakebase.connect() as conn:
        with conn.transaction():
            v = risk_service.check_trade(conn, req.cycle_id, req.session_date, EQUITY, req.units)
    return {"cycle_id": req.cycle_id, "daily_pnl_pct": str(v.daily_pnl_pct),
            "limit_level": v.limit_level, "approved": v.approved,
            "units": v.units, "veto_reason": v.veto_reason}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("DATABRICKS_APP_PORT", "8000")))
