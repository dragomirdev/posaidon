# Databricks notebook source
"""
02_collect.py – collect documents into Bronze

Purpose
    Fetches new central-bank statements and economic data and stores each item,
    unchanged, in posaidon.bronze.documents_raw. Runs every 15 minutes on weekdays
    as the first task of the posaidon-rag-ingest job.

Sources
    - Bank of England and Federal Reserve news feeds, with the full page text.
    - FRED (US data), using the initial release of each value, so backtests see
      the number the market saw on the day, not a later revision.

Behaviour
    An item is inserted only when its content is new. A revised document arrives
    as a new row; nothing in Bronze is ever overwritten.

Requires
    %pip install feedparser beautifulsoup4
    Optional: secret posaidon/fred_api_key with a FRED API key.
"""

# COMMAND ----------
# MAGIC %pip install -q feedparser beautifulsoup4

# COMMAND ----------
import json
from datetime import datetime, timezone

import feedparser
import requests
from bs4 import BeautifulSoup

CATALOG = "posaidon"
NOW = datetime.now(timezone.utc)          # one ingest time for the whole run

# source -> feed URL. Check each URL in your region before scheduling.
FEEDS = {
    "boe": "https://www.bankofengland.co.uk/rss/news",
    "fed": "https://www.federalreserve.gov/feeds/press_all.xml",
    # "ons": add the ONS release feeds you use here
}

# FRED series ID -> readable name used in the document title
FRED_SERIES = {
    "CPIAUCSL": "US consumer prices (CPI)",
    "PAYEMS": "US nonfarm payrolls",
    "UNRATE": "US unemployment rate",
}
try:
    FRED_KEY = dbutils.secrets.get("posaidon", "fred_api_key")
except Exception:                         # no key: collect the central banks only
    FRED_KEY, FRED_SERIES = None, {}
    print("no secret posaidon/fred_api_key, so the FRED series are skipped")


# -----------------------------------------------------------------------------
# page_text
# Downloads a statement or press release and returns its readable text. Keeps
# the paragraphs and list items of the page's main content and drops menus,
# scripts and layout.
#
# Parameters
#   url : address of the page to fetch
#
# Returns
#   The page text, paragraphs separated by blank lines, or an empty string if
#   the page could not be fetched.
# -----------------------------------------------------------------------------
def page_text(url: str) -> str:
    try:
        html = requests.get(url, timeout=30, headers={"User-Agent": "posaidon-research"}).text
    except requests.RequestException:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup.body or soup
    return "\n\n".join(p.get_text(" ", strip=True) for p in main.find_all(["p", "li"]))


# -----------------------------------------------------------------------------
# rss_rows
# Turns every entry of a news feed into a Bronze row.
#
# Parameters
#   source : short source name stored with the row, for example "boe"
#   url    : address of the RSS or Atom feed
#
# Yields
#   One dict per feed entry, with the columns of bronze.documents_raw. The
#   payload holds the title, summary, full page text and the publication date
#   exactly as the feed gives it.
# -----------------------------------------------------------------------------
def rss_rows(source: str, url: str):
    for e in feedparser.parse(url).entries:
        yield {
            "ingest_ts": NOW,
            "source_id": e.get("id") or e.link,
            "source": source,
            "url": e.link,
            "payload": json.dumps({
                "title": e.get("title", ""),
                "summary": e.get("summary", ""),
                "body": page_text(e.link),
                "published": e.get("published") or e.get("updated"),
            }),
        }


# -----------------------------------------------------------------------------
# fred_rows
# Turns the first-release values of one FRED series into Bronze rows. Each
# observation becomes a short document such as "US CPI for 2026-10-01 was first
# published as ...". FRED gives only the release date, so the publication time
# is set to the end of that day (UTC): in a backtest the value can appear a few
# hours late, but never early.
#
# Parameters
#   series_id : FRED series ID, for example "CPIAUCSL"
#   name      : readable name of the series, used in the title and text
#
# Yields
#   One dict per observation, with the columns of bronze.documents_raw.
# -----------------------------------------------------------------------------
def fred_rows(series_id: str, name: str):
    r = requests.get(
        "https://api.stlouisfed.org/fred/series/observations",
        params={
            "series_id": series_id,
            "api_key": FRED_KEY,
            "file_type": "json",
            "output_type": 4,              # initial release only: the value as first published
            "observation_start": "2024-01-01",
        },
        timeout=30,
    )
    r.raise_for_status()
    for o in r.json()["observations"]:
        yield {
            "ingest_ts": NOW,
            "source_id": f"{series_id}:{o['date']}:{o['realtime_start']}",
            "source": "fred",
            "url": f"https://fred.stlouisfed.org/series/{series_id}",
            "payload": json.dumps({
                "title": f"{name}, {o['date']}",
                "summary": f"{name} for {o['date']} was first published as {o['value']}.",
                "body": "",
                "published": f"{o['realtime_start']}T23:59:59Z",
                "series_id": series_id,
            }),
        }


# ---- Collect from every source ---------------------------------------------
rows = []
for source, url in FEEDS.items():
    rows.extend(rss_rows(source, url))
for series_id, name in FRED_SERIES.items():
    rows.extend(fred_rows(series_id, name))

# ---- Insert only items whose content is new ----------------------------------
if rows:
    spark.createDataFrame(rows).createOrReplaceTempView("new_docs")
    spark.sql(f"""
        MERGE INTO {CATALOG}.bronze.documents_raw t
        USING new_docs s
        ON  t.source = s.source
        AND t.source_id = s.source_id
        AND sha2(t.payload, 256) = sha2(s.payload, 256)
        WHEN NOT MATCHED THEN INSERT *
    """)
print(f"checked {len(rows)} items")
