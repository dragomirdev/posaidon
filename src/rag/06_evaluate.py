# Databricks notebook source
"""
06_evaluate.py – evaluation and the leak test

Purpose
    Checks that the RAG layer is good enough and leak-free. Runs every night
    and before any change to the chunking, the index or the embedding model
    goes live. Four parts:
      1. Recall: for each question in eval_questions.json, are the expected
         documents in the top five?
      2. Leak test: 300 searches at random moments of the past year, with the
         guard switched off, so the filter itself is tested.
      3. Groundedness: an LLM judge checks whether yesterday's vote reasons
         are supported by the passages they cite.
      4. Results go to posaidon.research.rag_eval and MLflow. Any leak fails the
         job, which blocks the release.

Parameters (job widgets)
    warehouse_id:   SQL warehouse used by retrieval.get_upcoming_events().
    judge_endpoint: Chat model serving endpoint used as the groundedness judge.

Requires
    %pip install databricks-ai-search mlflow
"""

# COMMAND ----------
# MAGIC %pip install -q databricks-ai-search

# COMMAND ----------
import json
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

import mlflow
from mlflow.deployments import get_deploy_client
from pyspark.sql import functions as F

sys.path.append("../../app_rag")
import retrieval

os.environ["DATABRICKS_WAREHOUSE_ID"] = dbutils.widgets.get("warehouse_id")
JUDGE_ENDPOINT = dbutils.widgets.get("judge_endpoint")
RUN_ID = str(uuid.uuid4())                 # one ID for all rows of this run
NOW = datetime.now(timezone.utc)

# ---- 1. Recall on the golden set -----------------------------------------
rows, recalls = [], []
for q in json.load(open("eval_questions.json")):
    as_of = datetime.fromisoformat(q["as_of"].replace("Z", "+00:00"))
    hits = retrieval.search_market_context(q["question"], as_of, q.get("currency", "BOTH"),
                                           k=5, guard=False)
    expected = set(q["expected_doc_ids"])
    found = {h["doc_id"] for h in hits}
    recall = len(expected & found) / len(expected) if expected else None
    if recall is not None:
        recalls.append(recall)
    rows.append({
        "question_id": q["question_id"], "run_id": RUN_ID, "question": q["question"],
        "as_of": as_of, "expected_doc_ids": sorted(expected),
        "retrieved_ids": [h["chunk_id"] for h in hits], "recall_at_5": recall,
        "grounded": None,
        "leak_found": any(h["published_epoch"] > as_of.timestamp() for h in hits),
        "evaluated_at": NOW,
    })

# ---- 2. Leak test on random moments, guard off ---------------------------
probe_queries = ["Bank of England interest rate decision", "US inflation surprise",
                 "Federal Reserve policy outlook", "UK GDP release"]
start = NOW - timedelta(days=365)
leaks = 0
for _ in range(300):
    as_of = start + timedelta(minutes=random.randrange(0, 365 * 24 * 60))
    hits = retrieval.search_market_context(random.choice(probe_queries), as_of,
                                           k=10, guard=False)
    leaks += sum(1 for h in hits if h["published_epoch"] > as_of.timestamp())

# ---- 3. Groundedness of yesterday's votes --------------------------------
judge = get_deploy_client("databricks")
chunks = spark.table("posaidon.gold.rag_chunks")
votes = (spark.table("posaidon.history.agent_vote")
         .where(F.col("trade_date") == F.date_sub(F.current_date(), 1))
         .where(F.size("evidence_ids") > 0)
         .select("vote_id", "reason", "evidence_ids").limit(50).collect())


# -----------------------------------------------------------------------------
# is_grounded
# Asks the LLM judge whether a vote's reason is supported by its evidence.
#
# Parameters
#   reason   : the reason the agent gave for its vote
#   passages : the texts of the passages the vote cited
#
# Returns
#   True if the judge answers that every statement in the reason is supported by
#   the passages, otherwise False.
# -----------------------------------------------------------------------------
def is_grounded(reason: str, passages: list[str]) -> bool:
    prompt = ("Passages:\n" + "\n---\n".join(passages) +
              f"\n\nClaim:\n{reason}\n\n"
              "Is every statement in the claim supported by the passages? "
              "Answer YES or NO only.")
    out = judge.predict(endpoint=JUDGE_ENDPOINT, inputs={
        "messages": [{"role": "user", "content": prompt}], "max_tokens": 5})
    return out["choices"][0]["message"]["content"].strip().upper().startswith("YES")


grounded = []
for v in votes:
    texts = [r.text for r in chunks.where(F.col("chunk_id").isin(v.evidence_ids))
                                   .select("text").collect()]
    grounded.append(is_grounded(v.reason, texts))

# ---- 4. Record and gate ----------------------------------------------------
schema = ("question_id string, run_id string, question string, as_of timestamp, "
          "expected_doc_ids array<string>, retrieved_ids array<string>, "
          "recall_at_5 double, grounded boolean, leak_found boolean, evaluated_at timestamp")
(spark.createDataFrame(rows, schema)
      .withColumn("recall_at_5", F.col("recall_at_5").cast("decimal(4,3)"))
      .write.mode("append").saveAsTable("posaidon.research.rag_eval"))

with mlflow.start_run(run_name=f"rag-eval-{NOW:%Y-%m-%d}"):
    mlflow.log_metric("recall_at_5", sum(recalls) / len(recalls) if recalls else 0.0)
    mlflow.log_metric("groundedness", sum(grounded) / len(grounded) if grounded else 0.0)
    mlflow.log_metric("leaks", leaks)

if leaks or any(r["leak_found"] for r in rows):
    raise RuntimeError(f"Leak test failed: {leaks} future passages returned. Release blocked.")
