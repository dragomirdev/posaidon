"""
app_rag/retrieval.py – time-filtered search and upcoming events

Purpose
    The heart of Posaidon's RAG layer. Gives the agents two read-only
    functions:
      - search_market_context(): hybrid search over posaidon.gold.rag_chunks_index
        that only returns passages published at or before a given moment.
      - get_upcoming_events(): scheduled GBP and USD releases after a given
        moment, without their actual values.

Safety
    The as_of filter is applied in the query, and every result is checked again
    before it is returned, so a configuration mistake cannot leak the future.

Used by
    app/app.py (the MCP server), 05_prefetch_events.py and 06_evaluate.py.

Requires
    databricks-ai-search, databricks-sdk; environment variable
    DATABRICKS_WAREHOUSE_ID for get_upcoming_events().
"""
import logging
import os
from datetime import datetime, timezone

from databricks.ai_search.client import AISearchClient
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem

ENDPOINT = "posaidon-search"                      # AI Search endpoint
INDEX = "posaidon.gold.rag_chunks_index"           # Delta Sync index
COLUMNS = ["chunk_id", "doc_id", "text", "published_ts", "published_epoch",
           "source", "currency", "event_type"]    # columns returned with each hit

log = logging.getLogger("posaidon.retrieval")
_index = None                                     # created on first use, then reused
_ws = WorkspaceClient()


# -----------------------------------------------------------------------------
# _get_index
# Returns the AI Search index object, creating the client on first use.
# Reusing one client avoids a new connection on every search inside the
# 5-minute cycle.
#
# Parameters
#   none
#
# Returns
#   The index handle for posaidon.gold.rag_chunks_index.
# -----------------------------------------------------------------------------
def _get_index():
    global _index
    if _index is None:
        _index = AISearchClient().get_index(endpoint_name=ENDPOINT, index_name=INDEX)
    return _index


# -----------------------------------------------------------------------------
# _rows
# Turns a raw similarity_search response into a list of dicts.
#
# Parameters
#   result : the response from index.similarity_search(); column names are in
#            result["manifest"]["columns"] (with "score" last) and the rows in
#            result["result"]["data_array"]
#
# Returns
#   One dict per hit, keyed by column name.
# -----------------------------------------------------------------------------
def _rows(result: dict) -> list[dict]:
    cols = [c["name"] for c in result["manifest"]["columns"]]
    return [dict(zip(cols, r)) for r in result["result"].get("data_array", [])]


# -----------------------------------------------------------------------------
# search_market_context
# Finds the passages most relevant to a question, as known at a given moment.
# Runs a hybrid search (keywords and meaning) and returns only passages
# published at or before as_of. This is what makes live votes checkable and
# backtests free of look-ahead bias.
#
# Parameters
#   query    : the agent's question in plain language, for example
#              "Bank of England policy tone"
#   as_of    : the moment of the decision, timezone-aware. Live: the close of
#              the current 5-minute bar. Backtest: the bar being replayed
#   currency : "GBP" or "USD" to keep passages about that currency (plus those
#              tagged BOTH); "BOTH" for no currency filter
#   k        : maximum number of passages to return
#   guard    : re-check every result against as_of after the search. Keep True;
#              False is only for the leak test in 06_evaluate.py, which tests
#              the filter on its own
#
# Returns
#   Up to k dicts with chunk_id, doc_id, source, published_ts, published_epoch,
#   score and text, best match first.
#
# Raises
#   ValueError if as_of has no time zone.
# -----------------------------------------------------------------------------
def search_market_context(query: str, as_of: datetime, currency: str = "BOTH",
                          k: int = 5, guard: bool = True) -> list[dict]:
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware (UTC)")
    cutoff = int(as_of.timestamp())

    # The voting desk's agents keep their own past cases in the same index. They are not market context.
    filters = {"published_epoch <=": cutoff,
               "event_type": ["central_bank", "macro_release", "news", "strategy", "decision"]}
    if currency in ("GBP", "USD"):
        filters["currency"] = [currency, "BOTH"]

    rows = _rows(_get_index().similarity_search(
        query_text=query,
        columns=COLUMNS,
        filters=filters,
        num_results=k,
        query_type="hybrid",          # keywords and meaning
    ))

    if guard:                           # second line of defence: never trust the filter alone
        leaked = [r["chunk_id"] for r in rows if int(r["published_epoch"]) > cutoff]
        if leaked:
            log.error("look-ahead leak blocked at as_of=%s: %s", as_of.isoformat(), leaked)
            rows = [r for r in rows if int(r["published_epoch"]) <= cutoff]

    return [{
        "chunk_id": r["chunk_id"],
        "doc_id": r["doc_id"],
        "source": r["source"],
        "published_ts": str(r["published_ts"]),
        "published_epoch": int(r["published_epoch"]),
        "score": r.get("score"),
        "text": r["text"],
    } for r in rows]


# -----------------------------------------------------------------------------
# get_upcoming_events
# Lists scheduled GBP and USD releases in the hours after a given moment. Reads
# posaidon.silver.market_events through a SQL warehouse. The actual value of a
# release is left out, because it is unknown until the release.
#
# Parameters
#   as_of : the moment to look ahead from, timezone-aware
#   hours : how far ahead to look, in hours
#
# Returns
#   One dict per event, earliest first, with event_id, event_ts, type, country,
#   title, forecast and previous.
# -----------------------------------------------------------------------------
def get_upcoming_events(as_of: datetime, hours: int = 6) -> list[dict]:
    stmt = _ws.statement_execution.execute_statement(
        warehouse_id=os.environ["DATABRICKS_WAREHOUSE_ID"],
        statement="""
            SELECT event_id, event_ts, type, country, title, forecast, previous
            FROM posaidon.silver.market_events
            WHERE event_ts >  :as_of
              AND event_ts <= :as_of + make_interval(0, 0, 0, 0, :hours, 0, 0)
              AND country IN ('GB', 'US')
            ORDER BY event_ts""",
        parameters=[
            StatementParameterListItem(
                name="as_of", type="TIMESTAMP",
                value=as_of.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
            StatementParameterListItem(name="hours", type="INT", value=str(hours)),
        ],
        wait_timeout="30s",
    )
    cols = [c.name for c in stmt.manifest.schema.columns]
    return [dict(zip(cols, r)) for r in (stmt.result.data_array or [])]
