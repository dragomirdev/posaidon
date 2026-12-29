"""Run the strategy desk once, a few minutes after an hour closes.

  run_strategies.py --bronze posaidon.bronze --desk posaidon.voting_desk --warehouse ID            propose, then vote
  ... --no-vote      only write the proposals
  ... --lakebase-host HOST --lakebase-endpoint PATH      also risk-check approved trades and open them on paper
  ... --review       back-test every strategy again and save the result first (do this about once a month)
"""
import argparse
import sys
from datetime import datetime, timezone

from run_vote import vote_on_waiting
from strategy_desk.bars import fetch_hourly
from strategy_desk.desk import save_proposals, save_reviews, scan, statuses
from voting_desk.llm import DatabricksModel
from voting_desk.store import SqlStore


def once(w, bronze: str, desk: str, warehouse: str, review=False, vote=True, lakebase: tuple | None = None) -> int:
    """Returns how many steps failed. `lakebase` is (host, endpoint); without it no paper trade is opened."""
    store, hourly = SqlStore(w, warehouse, bronze, desk), fetch_hourly()
    if review:
        store.create_tables()
        for r in save_reviews(store, hourly):
            print(f"{r['strategy']} v{r['version']}: {r['status']}. {r['why']}")
    found, note = scan(hourly, datetime.now(timezone.utc), statuses(store))
    print(note, f"{save_proposals(store, found)} proposal(s) added.")
    if not lakebase:
        return vote_on_waiting(store, DatabricksModel(w)) if vote else 0
    from paper_trading import trade_on_paper
    # Exits come first: they must not wait for the agents.
    failed = trade_on_paper(store, hourly, *lakebase, new_trades=False)
    if vote:
        failed += vote_on_waiting(store, DatabricksModel(w))
        failed += trade_on_paper(store, hourly, *lakebase)
    return failed


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--bronze", required=True)
    p.add_argument("--desk", required=True)
    p.add_argument("--warehouse", required=True)
    p.add_argument("--review", action="store_true")
    p.add_argument("--no-vote", action="store_true")
    p.add_argument("--lakebase-host")
    p.add_argument("--lakebase-endpoint")
    a = p.parse_args()
    if bool(a.lakebase_host) != bool(a.lakebase_endpoint):
        p.error("give both --lakebase-host and --lakebase-endpoint, or neither")
    from databricks.sdk import WorkspaceClient
    if once(WorkspaceClient(), a.bronze, a.desk, a.warehouse, a.review, not a.no_vote,
            (a.lakebase_host, a.lakebase_endpoint) if a.lakebase_host else None):
        sys.exit(1)
