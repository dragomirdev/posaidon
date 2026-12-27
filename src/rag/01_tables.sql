-- =============================================================================
-- 01_tables.sql
-- Creates the Delta tables for Posaidon's RAG layer in the posaidon catalog.
-- Run once in a SQL warehouse. Every statement is safe to re-run.
-- =============================================================================
USE CATALOG posaidon;

-- -----------------------------------------------------------------------------
-- bronze.documents_raw
-- What it is : the landing table for every document Posaidon collects.
-- Purpose    : keep each item exactly as it arrived, so any later step can be
--              replayed or audited. Nothing here is cleaned or changed.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bronze.documents_raw (
  ingest_ts  TIMESTAMP NOT NULL,   -- when Posaidon received the item (UTC)
  source_id  STRING    NOT NULL,   -- the source's own ID: feed guid, URL or series:date
  source     STRING    NOT NULL,   -- where it came from: boe, fed, fred, ons, strategy, decision_memory
  url        STRING,               -- link to the original page, if there is one
  payload    STRING    NOT NULL    -- the raw item as JSON: title, summary, body, published
);

-- -----------------------------------------------------------------------------
-- silver.documents
-- What it is : one clean row per version of each document.
-- Purpose    : the trusted list of documents, with a reliable UTC publication
--              time and a licence flag. A revision becomes a new version row,
--              so the history of what was known, and when, is never lost.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.documents (
  doc_id        STRING    NOT NULL, -- stable ID: SHA-256 of source and source_id
  version       INT       NOT NULL, -- 1 for the first content seen, 2 for the first revision, ...
  published_ts  TIMESTAMP NOT NULL, -- original publication time (UTC); drives the as_of filter
  source        STRING    NOT NULL, -- same values as bronze.documents_raw.source
  title         STRING,             -- document title
  url           STRING,             -- link to the original page
  language      STRING,             -- language code, for example en
  currency      STRING,             -- which side of GBP/USD it concerns: GBP, USD or BOTH
  event_type    STRING,             -- central_bank, macro_release, news, strategy or decision
  licence_ok    BOOLEAN   NOT NULL, -- TRUE only if the source's terms allow storing and reprocessing
  body          STRING,             -- cleaned full text: title, summary and page text
  content_hash  STRING    NOT NULL, -- SHA-256 of body; detects revisions
  ingest_ts     TIMESTAMP NOT NULL, -- when this version first arrived in Bronze
  CONSTRAINT documents_pk PRIMARY KEY (doc_id, version)
);

-- -----------------------------------------------------------------------------
-- gold.rag_chunks
-- What it is : the passages the agents search, roughly 300 to 800 tokens each.
-- Purpose    : the source table of the AI Search index. Each passage carries
--              the time, currency and event tags the filters use. Change data
--              feed is on because the Delta Sync index needs it.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gold.rag_chunks (
  chunk_id         STRING    NOT NULL, -- SHA-256 of doc_id, version and chunk_no; cited in votes
  doc_id           STRING    NOT NULL, -- the document the passage comes from
  version          INT       NOT NULL, -- the document version the passage comes from
  chunk_no         INT       NOT NULL, -- position of the passage in the document, from 0
  text             STRING    NOT NULL, -- the passage itself; embedded by the index
  published_ts     TIMESTAMP NOT NULL, -- publication time inherited from the document (UTC)
  published_epoch  BIGINT    NOT NULL, -- the same time in Unix seconds; used by the as_of filter
  source           STRING    NOT NULL, -- inherited from the document
  currency         STRING    NOT NULL, -- GBP, USD or BOTH; used by the currency filter
  event_type       STRING    NOT NULL, -- inherited from the document
  token_count      INT       NOT NULL, -- approximate size of the passage in tokens
  CONSTRAINT rag_chunks_pk PRIMARY KEY (chunk_id)
) TBLPROPERTIES (delta.enableChangeDataFeed = true);

-- -----------------------------------------------------------------------------
-- research.rag_eval
-- What it is : the results of every evaluation run, one row per test question.
-- Purpose    : show whether retrieval is good enough and leak-free before a
--              change to the chunking, index or embedding model goes live.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS research.rag_eval (
  question_id       STRING    NOT NULL, -- ID of the question in eval_questions.json
  run_id            STRING    NOT NULL, -- ID of the evaluation run; one run covers all questions
  question          STRING,             -- the question text sent to the search
  as_of             TIMESTAMP,          -- the moment the question is asked from (UTC)
  expected_doc_ids  ARRAY<STRING>,      -- documents a good search should find
  retrieved_ids     ARRAY<STRING>,      -- chunk IDs the search actually returned
  recall_at_5       DECIMAL(4,3),       -- share of expected documents found in the top five
  grounded          BOOLEAN,            -- LLM-judge verdict, when a vote reason was checked
  leak_found        BOOLEAN,            -- TRUE if any result was published after as_of
  evaluated_at      TIMESTAMP           -- when the run took place (UTC)
);

-- -----------------------------------------------------------------------------
-- history.agent_vote (existing table from Part 6)
-- Change  : add the evidence column, so the nightly copy of the register keeps
--           the chunk IDs behind every vote for the learning lab.
-- -----------------------------------------------------------------------------
ALTER TABLE history.agent_vote
  ADD COLUMN evidence_ids ARRAY<STRING>;   -- chunk IDs the agent cited for this vote
