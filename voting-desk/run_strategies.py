"""Run the strategy desk once, a few minutes after an hour closes.

  run_strategies.py --gold posaidon.gold --desk posaidon.voting_desk --warehouse ID            propose, then vote
  ... --no-vote      only write the proposals
  ... --lakebase-host HOST --lakebase-endpoint PATH      read the facts from Lakebase, risk-check approved trades and open them on paper
  ... --keep-on  leave the SQL warehouse and the apps on afterwards (see switch_off.py)
  ... --review       back-test every strategy again and save the result first (do this about once a month)
"""
import argparse
import sys
from datetime import datetime, timezone

from learning_lab.drafts import use_approved
from run_vote import vote_on_waiting
from strategy_desk.bars import from_gold
from strategy_desk.desk import clear_of_news, label, save_proposals, save_reviews, scan, statuses
from strategy_desk.strategies import STRATEGIES
from switch_off import switch_off
from voting_desk.llm import DatabricksModel
from voting_desk.store import SqlStore


def once(w, gold: str, desk: str, warehouse: str, review=False, vote=True, lakebase: tuple | None = None) -> int:
    """Returns how many steps failed. `lakebase` is (host, endpoint); without it no paper trade is opened."""
    store, now = SqlStore(w, warehouse, gold, desk, lakebase), datetime.now(timezone.utc)
    use_approved(store)              # strategies the human approved in the Learning lab
    bars = from_gold(store, now)
    if review:
        store.create_tables()
        for r in save_reviews(store, bars):
            print(f"{r['strategy']} v{r['version']}: {r['status']}. {r['why']}")

    found, note = scan(bars, now, {})
    print(note)
    if found:
        known, by_name = statuses(store), {s.name: s for s in STRATEGIES}
        for p in list(found):
            s = by_name[p.strategy.split(" ")[0]]
            p.strategy = label(s, known.get(f"{s.name} v{s.version}"))
            why = clear_of_news(store, now, s.news_minutes) if s.news_minutes else None
            if why:
                print(f"{s.name} stays out: {why}")
                found.remove(p)
        print(f"{save_proposals(store, found)} proposal(s) added.")

    failed = 0
    if lakebase:
        from paper_trading import trade_on_paper
        # Exits come first: they must not wait for the agents.
        failed += trade_on_paper(store, bars, *lakebase, new_trades=False)
    if vote:
        failed += vote_on_waiting(store, DatabricksModel(w))
        if lakebase:
            failed += trade_on_paper(store, bars, *lakebase)
    return failed


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--gold", required=True, help="schema of agent_facts, strategy_bars_1h and the RAG passages")
    p.add_argument("--desk", required=True)
    p.add_argument("--warehouse", required=True)
    p.add_argument("--review", action="store_true")
    p.add_argument("--no-vote", action="store_true")
    p.add_argument("--keep-on", action="store_true", help="do not switch off the SQL warehouse and idle apps at the end")
    p.add_argument("--lakebase-host")
    p.add_argument("--lakebase-endpoint")
    a = p.parse_args()
    if bool(a.lakebase_host) != bool(a.lakebase_endpoint):
        p.error("give both --lakebase-host and --lakebase-endpoint, or neither")
    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient()
    try:
        failed = once(w, a.gold, a.desk, a.warehouse, a.review, not a.no_vote,
                      (a.lakebase_host, a.lakebase_endpoint) if a.lakebase_host else None)
    finally:
        if not a.keep_on:
            switch_off(w, a.warehouse)
    if failed:
        sys.exit(1)
