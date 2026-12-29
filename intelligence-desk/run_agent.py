"""Run one agent, or all 9.

  Databricks:  run_agent.py --agent news --schema posaidon.bronze
  Dry run:     python run_agent.py --agent all --local ./out
"""
import argparse
import os
import re
import sys

from intelligence_desk.agents import AGENTS
from intelligence_desk.bronze import DeltaSink, JsonSink


KEYS = ("EIA_API_KEY", "BLS_CONTACT_EMAIL", "BLS_API_KEY")   # all optional


def load_secrets(scope: str) -> None:
    from databricks.sdk import WorkspaceClient
    secrets = WorkspaceClient().dbutils.secrets
    for key in KEYS:
        try:
            os.environ[key] = secrets.get(scope, key)
        except Exception:  # noqa: BLE001 - absent key: that one source reports it
            print(f"note: no secret {scope}/{key}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--agent", default="all", choices=["all", *AGENTS])
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--schema", help="Unity Catalog target, e.g. posaidon.bronze")
    where.add_argument("--local", help="folder for a dry run")
    p.add_argument("--secret-scope", help="Databricks secret scope holding the optional keys")
    can_enable = sorted(set().union(*(c.paused for c in AGENTS.values())))
    p.add_argument("--enable", default="", help="paused sources to switch on, joined with +: " + ", ".join(can_enable))
    a = p.parse_args(argv)
    enable = set(re.split(r"[,+\s]+", a.enable)) - {"", "none"}
    if unknown := enable - set(can_enable):
        p.error(f"unknown paused source {sorted(unknown)}; choose from {can_enable}")
    if a.secret_scope:
        load_secrets(a.secret_scope)
    if a.local:
        sink = JsonSink(a.local)
    else:
        from pyspark.sql import SparkSession
        sink = DeltaSink(SparkSession.builder.getOrCreate(), a.schema)
    failed = 0
    for name in AGENTS if a.agent == "all" else [a.agent]:
        res = AGENTS[name](enable=enable).run()
        new = sink.write(res)
        print(f"{name:18} {res.status:8} fetched={len(res.records):5} new={new:5}")
        if res.paused:
            print(f"    paused: {', '.join(res.paused)}")
        for src, err in res.errors.items():
            print(f"    ! {src}: {err}")
        failed += res.status == "failed"
    return 1 if failed else 0


if __name__ == "__main__":
    code = main()
    if code:
        sys.exit(code)
