"""Switches off what the desk no longer needs, so that it does not use up the free quota while it waits for the next hour.

The hourly job calls this last. A SQL warehouse stays on for 10 minutes after its last query, and the Free Edition does not let
you shorten that. An app stays on for 24 hours after its start. Both start again when they are needed: the warehouse by itself,
an app with its Start button. A problem here is printed and never fails the job.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

APPS = ("agent-bricks-voting-desk", "posaidon-desk-mcp", "posaidon-rag-mcp")
APP_MAY_RUN = timedelta(hours=1)
WAIT = 5                            # seconds between a stop and the check that it worked


def _value(x) -> str:
    return getattr(x, "value", x) or ""


def stop_warehouse(w, warehouse: str) -> str:
    if _value(w.warehouses.get(warehouse).state) not in ("RUNNING", "STARTING"):
        return "SQL warehouse: already off"
    from databricks.sdk.service.sql import QueryFilter, QueryStatus
    busy = w.query_history.list(max_results=1, filter_by=QueryFilter(
        warehouse_ids=[warehouse], statuses=[QueryStatus.QUEUED, QueryStatus.RUNNING]))
    if busy.res:
        return "SQL warehouse: left on, somebody's query is running"
    for _ in range(3):              # Databricks can ignore a stop that comes right after a query
        w.warehouses.stop(warehouse)
        time.sleep(WAIT)
        if _value(w.warehouses.get(warehouse).state) in ("STOPPING", "STOPPED"):
            return "SQL warehouse: switched off"
    return "SQL warehouse: did not go off when asked, so it stays on for 10 more minutes"


def stop_app(w, name: str, now: datetime) -> str | None:
    app = next((a for a in w.apps.list() if a.name == name), None)
    if not app or not app.compute_status or _value(app.compute_status.state) != "ACTIVE":
        return None
    since = datetime.fromisoformat(app.update_time.replace("Z", "+00:00"))
    if now - since < APP_MAY_RUN:
        return f"{name}: left on, started less than an hour ago"
    w.apps.stop(name)
    return f"{name}: switched off"


def switch_off(w, warehouse: str, apps=APPS, now: datetime | None = None) -> list[str]:
    now, done = now or datetime.now(timezone.utc), []
    for step in [lambda: stop_warehouse(w, warehouse)] + [lambda a=a: stop_app(w, a, now) for a in apps]:
        try:
            line = step()
        except Exception as e:  # noqa: BLE001 - saving quota must never cost a vote
            line = f"could not switch off: {type(e).__name__}: {e}"[:300]
        if line:
            done.append(line)
            print(line)
    return done
