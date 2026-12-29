"""Run the strategy desk once, a few minutes after an hour closes.

  run_strategies.py --bronze posaidon.bronze --desk posaidon.voting_desk --warehouse ID            propose, then vote
  ... --no-vote      only write the proposals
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


def once(w, bronze: str, desk: str, warehouse: str, review=False, vote=True) -> int:
    """Returns how many votes failed."""
    store, hourly = SqlStore(w, warehouse, bronze, desk), fetch_hourly()
    if review:
        store.create_tables()
        for r in save_reviews(store, hourly):
            print(f"{r['strategy']} v{r['version']}: {r['status']}. {r['why']}")
    found, note = scan(hourly, datetime.now(timezone.utc), statuses(store))
    print(note, f"{save_proposals(store, found)} proposal(s) added.")
    return vote_on_waiting(store, DatabricksModel(w)) if vote else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--bronze", required=True)
    p.add_argument("--desk", required=True)
    p.add_argument("--warehouse", required=True)
    p.add_argument("--review", action="store_true")
    p.add_argument("--no-vote", action="store_true")
    a = p.parse_args()
    from databricks.sdk import WorkspaceClient
    if once(WorkspaceClient(), a.bronze, a.desk, a.warehouse, a.review, not a.no_vote):
        sys.exit(1)
