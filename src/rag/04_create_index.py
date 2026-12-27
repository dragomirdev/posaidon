# Databricks notebook source
"""
04_create_index.py – create the AI Search endpoint and index (run once)

Purpose
    Creates a standard AI Search endpoint and a Delta Sync index on
    posaidon.gold.rag_chunks. Databricks embeds the text column with a hosted
    embedding model, so no embedding code is needed. The index is TRIGGERED:
    03_prepare.py asks it to sync after each run.

Notes
    The method names are those the AI Search SDK carried over from the earlier
    Vector Search package; check them against the SDK version in your workspace.

Requires
    %pip install databricks-ai-search
"""

# COMMAND ----------
# MAGIC %pip install -q databricks-ai-search

# COMMAND ----------
from databricks.ai_search.client import AISearchClient

client = AISearchClient()
ENDPOINT = "posaidon-search"                  # name of the AI Search endpoint
INDEX = "posaidon.gold.rag_chunks_index"       # Unity Catalog name of the index

# ---- Endpoint: create it only if it does not exist yet ----------------------
existing = [e["name"] for e in client.list_endpoints().get("endpoints", [])]
if ENDPOINT not in existing:
    client.create_endpoint(name=ENDPOINT, endpoint_type="STANDARD")

# ---- Index: kept in step with gold.rag_chunks -------------------------------
client.create_delta_sync_index(
    endpoint_name=ENDPOINT,
    index_name=INDEX,
    source_table_name="posaidon.gold.rag_chunks",
    pipeline_type="TRIGGERED",                 # synced by 03_prepare.py after each run
    primary_key="chunk_id",
    embedding_source_column="text",
    embedding_model_endpoint_name="databricks-gte-large-en",
    columns_to_sync=["chunk_id", "doc_id", "text", "published_ts", "published_epoch",
                     "source", "currency", "event_type"],
)
