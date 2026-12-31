"""
lakebase.py – connection to the Lakebase database

Purpose
    One place that opens a psycopg connection to the Lakebase (PostgreSQL)
    database of the live session, with a short-lived OAuth token instead of a
    stored password. Used by the decision service, the risk service app, the desk
    MCP app and the nightly copy job.

Configuration (environment variables, from the Lakebase project's Connect dialog)
    LAKEBASE_HOST     : the endpoint's host name
    LAKEBASE_ENDPOINT : projects/<project-id>/branches/<branch-id>/endpoints/<endpoint-id>
    LAKEBASE_DATABASE : the Postgres database, usually databricks_postgres

Notes
    This uses the Lakebase projects API of the Databricks SDK (w.postgres),
    which is what the free Databricks account offers. The token lasts one
    hour, so a new connection gets a new token every time.

Requires
    databricks-sdk, psycopg[binary]
"""
import os
import time

import psycopg
from databricks.sdk import WorkspaceClient

_ws = WorkspaceClient()


# -----------------------------------------------------------------------------
# connect
# Opens a connection to the live session database. The token is generated for
# the identity running the code (a person, a job or an app's service
# principal), so Lakebase permissions follow that identity.
#
# Parameters
#   autocommit : True for read-only callers; False (default) when the caller
#                groups several writes into one transaction
#
# Returns
#   An open psycopg connection with search_path set to trading_live.
# -----------------------------------------------------------------------------
def connect(autocommit: bool = False) -> psycopg.Connection:
    credential = _ws.postgres.generate_database_credential(
        endpoint=os.environ["LAKEBASE_ENDPOINT"])
    return psycopg.connect(
        host=os.environ["LAKEBASE_HOST"],
        port=5432,
        dbname=os.environ.get("LAKEBASE_DATABASE", "databricks_postgres"),
        user=_ws.current_user.me().user_name,
        password=credential.token,
        sslmode="require",
        autocommit=autocommit,
        options="-c search_path=trading_live",
    )


# -----------------------------------------------------------------------------
# configure_from_widgets
# For notebooks: copies the Lakebase settings from the job's parameters into
# the environment variables connect() reads.
#
# Parameters
#   dbutils : the notebook's dbutils object
#
# Returns
#   Nothing.
# -----------------------------------------------------------------------------
def configure_from_widgets(dbutils) -> None:
    os.environ["LAKEBASE_HOST"] = dbutils.widgets.get("lakebase_host")
    os.environ["LAKEBASE_ENDPOINT"] = dbutils.widgets.get("lakebase_endpoint")


# -----------------------------------------------------------------------------
# enable_if_disabled
# For the hourly jobs. After a day over the free quota, Databricks can leave the
# database disabled, and every connection then fails until someone enables it.
# This does that. It does nothing if the database is only asleep: a connection
# wakes it. If the check itself fails, connect() reports the real problem.
#
# Returns
#   True if the database was disabled and is now enabled.
# -----------------------------------------------------------------------------
def enable_if_disabled() -> bool:
    name = os.environ["LAKEBASE_ENDPOINT"]
    path = f"/api/2.0/postgres/{name}"

    def disabled() -> bool:
        return bool(_ws.api_client.do("GET", path).get("status", {}).get("disabled"))

    try:
        if not disabled():
            return False
        _ws.api_client.do("PATCH", path, query={"update_mask": "spec.disabled"}, body={
            "name": name, "spec": {"endpoint_type": "ENDPOINT_TYPE_READ_WRITE", "disabled": False}})
        for _ in range(12):
            if not disabled():
                print("Lakebase was disabled, so this run switched it back on.")
                return True
            time.sleep(5)
        print("Lakebase was disabled and is still not back on after a minute.")
    except Exception as e:  # noqa: BLE001
        print(f"Could not check or enable Lakebase: {type(e).__name__}: {e}"[:400])
    return False
