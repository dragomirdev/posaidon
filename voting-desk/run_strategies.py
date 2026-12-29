"""Run the strategy desk once, just after a bar closes.

  run_strategies.py --bronze posaidon.bronze --desk posaidon.voting_desk --warehouse ID            propose, then vote
  ... --feed 5m      the 5-minute strategy instead of the hourly ones. Reads only prices unless there is a signal
  ... --no-vote      only write the proposals
  ... --lakebase-host HOST --lakebase-endpoint PATH      also risk-check approved trades and open them on paper
  ... --review       back-test every strategy again and save the result first (do this about once a month)
"""
import argparse
import sys
from datetime import datetime, timezone

from run_vote import vote_on_waiting
from strategy_desk.bars import fetch
from strategy_desk.desk import clear_of_news, label, on, save_proposals, save_reviews, scan, statuses
from voting_desk.llm import DatabricksModel
from voting_desk.store import SqlStore


def once(w, bronze: str, desk: str, warehouse: str, review=False, vote=True, lakebase: tuple | None = None, feed="1h") -> int:
    """Returns how many steps failed. `lakebase` is (host, endpoint); without it no paper trade is opened."""
    store, now = SqlStore(w, warehouse, bronze, desk), datetime.now(timezone.utc)
    bars, strategies = {feed: fetch(feed)}, on(feed)
    if review:
        store.create_tables()
        for r in save_reviews(store, {f: bars[f] if f in bars else fetch(f) for f in ("1h", "5m")}):
            print(f"{r['strategy']} v{r['version']}: {r['status']}. {r['why']}")

    found, note = scan(bars[feed], now, {}, strategies)
    print(note)
    if feed == "5m" and not found:
        return 0                     # most runs end here, without waking the warehouse or Lakebase
    if found:
        known, by_name = statuses(store), {s.name: s for s in strategies}
        for p in list(found):
            s = by_name[p.strategy.split(" ")[0]]
            p.strategy = label(s, known.get(f"{s.name} v{s.version}"))
            why = clear_of_news(store, now, s.news_minutes) if s.news_minutes else None
            if why:
                print(f"{s.name} stays out: {why}")
                found.remove(p)
        print(f"{save_proposals(store, found)} proposal(s) added.")

    five = {s.name for s in on("5m")}        # each job votes on its own strategies, so no proposal is voted on twice
    failed = 0
    if lakebase:
        from paper_trading import trade_on_paper
        for f in ("1h", "5m"):
            if f not in bars:
                bars[f] = fetch(f)
        # Exits come first: they must not wait for the agents.
        failed += trade_on_paper(store, bars, *lakebase, new_trades=False)
    if vote:
        failed += vote_on_waiting(store, DatabricksModel(w), lambda name: (name.split(" ")[0] in five) == (feed == "5m"))
        if lakebase:
            failed += trade_on_paper(store, bars, *lakebase)
    return failed


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--bronze", required=True)
    p.add_argument("--desk", required=True)
    p.add_argument("--warehouse", required=True)
    p.add_argument("--feed", choices=["1h", "5m"], default="1h")
    p.add_argument("--review", action="store_true")
    p.add_argument("--no-vote", action="store_true")
    p.add_argument("--lakebase-host")
    p.add_argument("--lakebase-endpoint")
    a = p.parse_args()
    if bool(a.lakebase_host) != bool(a.lakebase_endpoint):
        p.error("give both --lakebase-host and --lakebase-endpoint, or neither")
    from databricks.sdk import WorkspaceClient
    if once(WorkspaceClient(), a.bronze, a.desk, a.warehouse, a.review, not a.no_vote,
            (a.lakebase_host, a.lakebase_endpoint) if a.lakebase_host else None, a.feed):
        sys.exit(1)
