"""Creates the tables and the app. Run it from a Databricks notebook, or from a signed-in computer. Safe to run again.

  python install.py --gold posaidon.gold --desk posaidon.voting_desk --source /Workspace/Users/you@example.com/voting-desk
"""
import argparse
from datetime import timedelta

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound
from databricks.sdk.service import apps

from voting_desk.agents import CHALLENGER_MODEL, VOTER_MODEL
from voting_desk.store import TABLES, SqlStore

APP = "agent-bricks-voting-desk"      # the Agents page lists apps whose name starts with "agent-"


def install(w: WorkspaceClient, gold: str, desk: str, source: str, warehouse: str | None = None) -> str:
    warehouse = warehouse or next(iter(w.warehouses.list())).id
    store = SqlStore(w, warehouse, gold, desk)
    store.create_tables()
    print(f"tables ready in {desk}")

    kind, may = apps.AppResourceUcSecurableUcSecurableType, apps.AppResourceUcSecurableUcSecurablePermission
    resources = [apps.AppResource("sql-warehouse", sql_warehouse=apps.AppResourceSqlWarehouse(
        warehouse, apps.AppResourceSqlWarehouseSqlWarehousePermission.CAN_USE))]
    resources += [apps.AppResource(key, uc_securable=apps.AppResourceUcSecurable(model, kind.MODEL_SERVICE, may.EXECUTE))
                  for key, model in (("voter-model", VOTER_MODEL), ("challenger-model", CHALLENGER_MODEL))]
    wanted = apps.App(APP, description="9 AI agents that vote on GBP/USD trades. Advises only, places no orders.",
                      resources=resources)
    try:
        w.apps.get(APP)
        w.apps.update(APP, wanted)
    except NotFound:
        print("creating the app, this takes a few minutes")
        w.apps.create_and_wait(wanted, timeout=timedelta(minutes=20))
    app = w.apps.get(APP)

    # The app's own identity may read the Gold facts, search the RAG passages and append decisions. It gets nothing else.
    who = f"`{app.service_principal_client_id}`"
    store.sql(f"GRANT USE CATALOG ON CATALOG {desk.split('.')[0]} TO {who}")
    for schema in {gold, desk}:
        store.sql(f"GRANT USE SCHEMA ON SCHEMA {schema} TO {who}")
    for table in ("agent_facts", "rag_chunks", "rag_vectors"):
        store.sql(f"GRANT SELECT ON TABLE {gold}.{table} TO {who}")
    for table in TABLES:
        rights = "SELECT, MODIFY" if table in ("votes", "decisions") else "SELECT"
        store.sql(f"GRANT {rights} ON TABLE {desk}.{table} TO {who}")
    print("access granted")

    if app.compute_status and app.compute_status.state == apps.ComputeState.STOPPED:
        w.apps.start_and_wait(APP)
    done = w.apps.deploy_and_wait(APP, apps.AppDeployment(source_code_path=source, mode=apps.AppDeploymentMode.SNAPSHOT),
                                  timeout=timedelta(minutes=20))
    print(f"deployment: {done.status.state.value} {done.status.message}")
    return app.url


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--gold", required=True)
    p.add_argument("--desk", required=True)
    p.add_argument("--source", required=True, help="workspace folder that holds app.py")
    p.add_argument("--warehouse", help="SQL warehouse id; the first one by default")
    a = p.parse_args()
    if a.gold.count(".") != 1 or a.desk.count(".") != 1:
        p.error("give schemas as catalog.schema")
    print(install(WorkspaceClient(), a.gold, a.desk, a.source, a.warehouse))
