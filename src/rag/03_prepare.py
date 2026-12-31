# Databricks notebook source
"""
03_prepare.py – clean, chunk and sync

Purpose
    Turns raw Bronze items into searchable passages, in four stages:
      1. Silver: one clean row per document version in posaidon.silver.documents,
         with a reliable UTC publication time and a licence flag, without
         the menus and footers that every page of a site repeats.
      2. Gold:   licensed documents split into passages of roughly 300 to 800
         tokens and written to posaidon.gold.rag_chunks (only new or changed ones).
      3. Vectors: embeds the new passages into posaidon.gold.rag_vectors, which
         the voting desk searches with plain SQL.
      4. Sync:   asks the AI Search index, if there is one, to do the same.
    Runs after every collection, and in the nightly job.

Rules that protect the time filter
    - A document without a time-zone-aware timestamp is dropped.
    - A revised document is never dated earlier than the moment Posaidon first
      saw the revision.
"""

# COMMAND ----------
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from pyspark.sql import Window, functions as F
from pyspark.sql.types import (ArrayType, IntegerType, StringType,
                               StructField, StructType, TimestampType)

CATALOG = "posaidon"
spark.conf.set("spark.sql.session.timeZone", "UTC")   # all timestamps in UTC

# Sources whose terms allow storing and reprocessing the text
LICENSED_SOURCES = ["boe", "fed", "fred", "ons", "strategy", "decision_memory", "agent_memory"]

# source -> (currency, event_type) tags used by the search filters
SOURCE_TAGS = {
    "boe": ("GBP", "central_bank"),
    "fed": ("USD", "central_bank"),
    "ons": ("GBP", "macro_release"),
    "fred": ("USD", "macro_release"),
    "strategy": ("BOTH", "strategy"),
    "decision_memory": ("BOTH", "decision"),
    "agent_memory": ("BOTH", "case"),        # becomes case_<agent> below: an agent finds only its own cases
}


# -----------------------------------------------------------------------------
# parse_published  (Spark UDF)
# Converts a publication date from a feed or API into UTC. Accepts ISO 8601
# ("2026-11-06T12:00:00Z") and RSS dates ("Thu, 06 Nov 2026 12:00:00 GMT").
#
# Parameters
#   value : the publication date as text, exactly as the source gave it
#
# Returns
#   A UTC timestamp, or None if the value is missing, cannot be read or has no
#   time zone. None means "no reliable timestamp" and the document is dropped.
# -----------------------------------------------------------------------------
@F.udf(TimestampType())
def parse_published(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


# ---- 1. Silver: one row per document version --------------------------------
tags = spark.createDataFrame(
    [(s, c, e) for s, (c, e) in SOURCE_TAGS.items()],
    "source string, currency string, event_type string")

raw = (spark.table(f"{CATALOG}.bronze.documents_raw")
    .withColumn("p", F.from_json("payload",
        "title string, summary string, body string, published string"))
    .select("ingest_ts", "source", "source_id", "url",
            F.col("p.title").alias("title"),
            F.concat_ws("\n\n", "p.title", "p.summary", "p.body").alias("body"),
            parse_published("p.published").alias("published_ts"))
    .where("published_ts IS NOT NULL")
    .withColumn("doc_id", F.sha2(F.concat_ws(":", "source", "source_id"), 256))
    .withColumn("content_hash", F.sha2("body", 256)))

# keep the first arrival of each distinct content, numbered in arrival order
w_first = Window.partitionBy("doc_id", "content_hash").orderBy("ingest_ts")
w_version = Window.partitionBy("doc_id").orderBy("ingest_ts")
docs = (raw
    .withColumn("rn", F.row_number().over(w_first)).where("rn = 1").drop("rn")
    .withColumn("version", F.row_number().over(w_version))
    # a revision can never be dated before Posaidon first saw it
    .withColumn("published_ts", F.when(F.col("version") == 1, F.col("published_ts"))
                                 .otherwise(F.greatest("published_ts", "ingest_ts")))
    .join(tags, "source", "left")
    .withColumn("event_type", F.when(F.col("source") == "agent_memory",
                                     F.concat(F.lit("case_"), F.substring_index("source_id", ":", 1)))
                               .otherwise(F.col("event_type")))
    .withColumn("licence_ok", F.col("source").isin(*LICENSED_SOURCES))
    .withColumn("language", F.lit("en")))

# Menus, footers and buttons come along with every page of a site. A paragraph that stands in at least 5 documents and
# 30% of a source's documents is one of those, not news. content_hash is of the full text, so this never makes a new version.
paragraphs = (docs.where("version = 1")
    .select("source", "doc_id", F.explode(F.array_distinct(F.split("body", r"\n\s*\n"))).alias("p"))
    .withColumn("p", F.trim("p")))
sizes = docs.where("version = 1").groupBy("source").agg(F.count("*").alias("total"))
repeated = {(r.source, r.p) for r in (paragraphs.groupBy("source", "p").agg(F.countDistinct("doc_id").alias("n"))
            .join(sizes, "source").where("n >= 5 AND n >= 0.3 * total").collect())}


def repair(match):
    """UTF-8 read as Latin-1 turns one dash or quote into 2 or 3 odd characters. This turns them back."""
    try:
        return match.group().encode("latin-1").decode("utf-8")
    except UnicodeDecodeError:
        return match.group()


@F.udf(StringType())
def clean_body(source, body):
    kept = [p.strip() for p in re.split(r"\n\s*\n", body or "") if p.strip() and (source, p.strip()) not in repeated]
    return re.sub(r"[\xc2-\xf4][\x80-\xbf]+", repair, "\n\n".join(kept))


docs = docs.withColumn("body", clean_body("source", "body"))
print(f"{len(repeated)} repeated menu paragraphs left out")

(docs.select("doc_id", "version", "published_ts", "source", "title", "url", "language",
             "currency", "event_type", "licence_ok", "body", "content_hash", "ingest_ts")
     .write.mode("overwrite").saveAsTable(f"{CATALOG}.silver.documents"))


# ---- 2. Gold: passages of roughly 300 to 800 tokens -------------------------
# -----------------------------------------------------------------------------
# _ntok
# Estimates the number of tokens in a piece of text, using the rule of thumb
# that one English word is about 1.3 tokens. Good enough for sizing passages;
# no tokenizer is needed.
#
# Parameters
#   s : the text to measure
#
# Returns
#   The estimated token count, at least 1.
# -----------------------------------------------------------------------------
def _ntok(s: str) -> int:
    return int(len(s.split()) * 1.3) + 1


# -----------------------------------------------------------------------------
# chunk_text
# Splits a document into passages for the search index. Splits on blank lines
# (paragraphs), cuts any paragraph longer than max_tokens into word windows,
# then packs paragraphs together until the next one would exceed max_tokens.
# Each new passage starts with the last overlap_words words of the previous
# one, so a sentence that spans a boundary is not lost.
#
# Parameters
#   text          : the full document text, paragraphs separated by blank lines
#   max_tokens    : upper limit for the size of a passage, in estimated tokens
#   overlap_words : how many words of the previous passage to repeat at the
#                   start of the next one
#
# Returns
#   A list of (chunk_no, passage_text, token_count) tuples, numbered from 0.
# -----------------------------------------------------------------------------
def chunk_text(text, max_tokens=800, overlap_words=50):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    step = int(max_tokens / 1.3)
    pieces = []
    for p in paras:                                # split very long paragraphs
        words = p.split()
        if _ntok(p) > max_tokens:
            pieces += [" ".join(words[i:i + step]) for i in range(0, len(words), step)]
        else:
            pieces.append(p)
    chunks, cur = [], []
    for p in pieces:                               # pack paragraphs up to max_tokens
        if cur and _ntok(" ".join(cur + [p])) > max_tokens:
            chunks.append(" ".join(cur))
            cur = [" ".join(" ".join(cur).split()[-overlap_words:])]   # small overlap
        cur.append(p)
    if cur:
        chunks.append(" ".join(cur))
    return [(i, c, _ntok(c)) for i, c in enumerate(chunks)]


chunk_udf = F.udf(chunk_text, ArrayType(StructType([
    StructField("chunk_no", IntegerType()),
    StructField("text", StringType()),
    StructField("token_count", IntegerType()),
])))

new_chunks = (spark.table(f"{CATALOG}.silver.documents").where("licence_ok")
    .withColumn("c", F.explode(chunk_udf("body")))
    .select(
        F.sha2(F.concat_ws(":", "doc_id", "version", "c.chunk_no"), 256).alias("chunk_id"),
        "doc_id", "version",
        F.col("c.chunk_no").alias("chunk_no"),
        F.col("c.text").alias("text"),
        "published_ts",
        F.unix_timestamp("published_ts").cast("bigint").alias("published_epoch"),
        "source",
        F.coalesce("currency", F.lit("BOTH")).alias("currency"),
        F.coalesce("event_type", F.lit("news")).alias("event_type"),
        F.col("c.token_count").alias("token_count")))

# only new and changed passages are written, so only they are embedded again
new_chunks.createOrReplaceTempView("new_chunks")
spark.sql(f"""
    MERGE INTO {CATALOG}.gold.rag_chunks t
    USING new_chunks s ON t.chunk_id = s.chunk_id
    WHEN MATCHED AND t.text <> s.text THEN UPDATE SET *
    WHEN NOT MATCHED THEN INSERT *
    WHEN NOT MATCHED BY SOURCE THEN DELETE
""")

# ---- 3. Vectors: embed the new passages -------------------------------------
# The voting desk searches these with one SQL query, so no search index has to stay switched on for it.
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import NotFound

EMBEDDING_MODEL = "databricks-gte-large-en"      # the same model as in voting-desk/voting_desk/library.py
w = WorkspaceClient()
spark.sql(f"""CREATE TABLE IF NOT EXISTS {CATALOG}.gold.rag_vectors
              (chunk_id STRING, text_hash STRING, embedding ARRAY<FLOAT>) USING DELTA""")
todo = spark.sql(f"""SELECT c.chunk_id, c.text, sha2(c.text, 256) AS text_hash FROM {CATALOG}.gold.rag_chunks c
                     LEFT ANTI JOIN {CATALOG}.gold.rag_vectors v
                       ON v.chunk_id = c.chunk_id AND v.text_hash = sha2(c.text, 256)""").collect()
vectors = []
for i in range(0, len(todo), 4):                  # the free account refuses 16 passages in one call
    if i:
        time.sleep(1)
    batch = todo[i:i + 4]
    answer = w.serving_endpoints.query(EMBEDDING_MODEL, input=[r.text for r in batch])
    vectors += [(r.chunk_id, r.text_hash, [float(x) for x in d.embedding]) for r, d in zip(batch, answer.data)]
if vectors:
    spark.createDataFrame(vectors, "chunk_id string, text_hash string, embedding array<float>").createOrReplaceTempView("new_vectors")
    spark.sql(f"""MERGE INTO {CATALOG}.gold.rag_vectors t USING new_vectors s ON t.chunk_id = s.chunk_id
                  WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *""")
spark.sql(f"DELETE FROM {CATALOG}.gold.rag_vectors WHERE chunk_id NOT IN (SELECT chunk_id FROM {CATALOG}.gold.rag_chunks)")
print(f"{len(vectors)} passages embedded")

# ---- 4. The AI Search index, if you made one (04_create_index.py) -----------
try:
    w.vector_search_indexes.sync_index(f"{CATALOG}.gold.rag_chunks_index")
except NotFound:
    print("no AI Search index: nothing to sync")
