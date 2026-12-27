# Databricks notebook source
"""
00_check_network.py – can the free workspace reach your data sources?

Purpose
    The free Databricks account only lets code reach a limited set of trusted
    internet addresses. Run this first: if your market data feed cannot be
    reached, the desk cannot get its bars, and nothing else matters.

What it does
    Tries an HTTPS request to each address and prints whether it got an
    answer. Any HTTP status (even 401 or 404) means the address is
    reachable; a timeout or connection error means it is blocked.

Parameters (job widgets)
    urls : comma-separated list of addresses to test; your data feed's API
           address first
"""
import requests

DEFAULT_URLS = [
    "https://api.stlouisfed.org/fred/series?series_id=GDP",      # FRED (Part 7)
    "https://www.bankofengland.co.uk/rss/news",                  # Bank of England (Part 7)
    "https://www.federalreserve.gov/feeds/press_all.xml",        # Federal Reserve (Part 7)
]


# -----------------------------------------------------------------------------
# reachable
# Tests whether one address answers from inside the workspace.
#
# Parameters
#   url : the address to test
#
# Returns
#   A tuple (ok, detail): ok is True if any HTTP answer came back; detail is
#   the status code or the error message.
# -----------------------------------------------------------------------------
def reachable(url: str):
    try:
        r = requests.get(url, timeout=10, headers={"User-Agent": "posaidon-check"})
        return True, f"HTTP {r.status_code}"
    except requests.RequestException as exc:
        return False, type(exc).__name__


urls = [u.strip() for u in dbutils.widgets.get("urls").split(",") if u.strip()] or DEFAULT_URLS
for url in urls:
    ok, detail = reachable(url)
    print(f"{'REACHABLE' if ok else 'BLOCKED  '}  {detail:<22} {url}")
