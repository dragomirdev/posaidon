# Databricks notebook source
"""
05_prefetch_events.py – event context cache at the session start

Purpose
    Five minutes before the session opens (09:25 New York, usually 14:25 UK),
    finds the day's scheduled GBP and USD releases, searches background
    passages for each, and stores them in trading_live.event_context in
    Lakebase. The agents then read event context instantly instead of repeating
    the same searches every five minutes.

Safety
    The searches use the current time as as_of, so the cache only holds what
    was known before the session started.

Parameters (job widgets)
    warehouse_id: SQL warehouse used to read silver.market_events.

Requires
    %pip install databricks-ai-search psycopg[binary]
    Secret posaidon/lakebase_dsn with the Lakebase connection string.
"""

# COMMAND ----------
# MAGIC %pip install -q "psycopg[binary]" databricks-ai-search

# COMMAND ----------
import json
import os
import sys
from datetime import datetime, timezone

import psycopg

sys.path.append("../../app_rag")
import retrieval

os.environ["DATABRICKS_WAREHOUSE_ID"] = dbutils.widgets.get("warehouse_id")
now = datetime.now(timezone.utc)

with psycopg.connect(dbutils.secrets.get("posaidon", "lakebase_dsn")) as conn:
    # one cache row per scheduled release in the session
    for e in retrieval.get_upcoming_events(now, hours=8):
        currency = "GBP" if e["country"] == "GB" else "USD"
        passages = retrieval.search_market_context(
            f"{e['title']}: expectations and recent central bank comments",
            as_of=now, currency=currency, k=5)
        conn.execute(
            """INSERT INTO trading_live.event_context
                 (session_date, event_id, event_ts, title, chunk_ids, context)
               VALUES (%s, %s, %s, %s, %s, %s::jsonb)
               ON CONFLICT (session_date, event_id) DO UPDATE
                 SET chunk_ids = EXCLUDED.chunk_ids,
                     context = EXCLUDED.context,
                     fetched_at = now()""",
            (now.date(), e["event_id"], e["event_ts"], e["title"],
             [p["chunk_id"] for p in passages], json.dumps(passages)),
        )
