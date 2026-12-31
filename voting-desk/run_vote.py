"""Run the voting desk once.

  On Databricks, vote on waiting proposals:  run_vote.py --gold posaidon.gold --desk posaidon.voting_desk --warehouse ID
  On Databricks, ask for a view:             ... --direction long
"""
import argparse
import sys

from voting_desk.decide import Proposal
from voting_desk.desk import as_text, run
from voting_desk.llm import DatabricksModel
from voting_desk.store import SqlStore


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--gold", required=True, help="schema of agent_facts and the RAG passages")
    p.add_argument("--desk", required=True, help="schema of the votes and decisions")
    p.add_argument("--warehouse", required=True, help="SQL warehouse id")
    p.add_argument("--direction", choices=["long", "short"], help="trial proposal instead of the waiting ones")
    p.add_argument("--lakebase-host", help="with --lakebase-endpoint: read the live copy of the facts")
    p.add_argument("--lakebase-endpoint")
    a = p.parse_args()
    lakebase = (a.lakebase_host, a.lakebase_endpoint) if a.lakebase_host and a.lakebase_endpoint else None
    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient()
    store, llm = SqlStore(w, a.warehouse, a.gold, a.desk, lakebase), DatabricksModel(w)
    if a.direction:
        print(as_text(run(store, llm, direction=a.direction)))
        return 0
    return 1 if vote_on_waiting(store, llm) else 0


def vote_on_waiting(store, llm) -> int:
    """Votes on every fresh proposal without a decision. Returns how many failed."""
    waiting, failed = store.pending(), 0
    print(f"{len(waiting)} proposal(s) waiting")
    for row in waiting:
        try:
            numbers = {k: float(row[k]) for k in ("entry", "stop", "target")}
            proposal = Proposal(row["direction"], **numbers, strategy=row["strategy"], reasoning=row["reasoning"] or "",
                                pair=row["pair"], timeframe=row["timeframe"] or "4h",
                                hold_hours=float(row["hold_hours"] or 48), proposal_id=row["proposal_id"])
            print(as_text(run(store, llm, proposal)), "\n")
        except Exception as e:  # noqa: BLE001 - one bad proposal must not stop the rest
            failed += 1
            print(f"proposal {row['proposal_id']} failed: {type(e).__name__}: {e}")
    return failed


if __name__ == "__main__":
    if main():
        sys.exit(1)
