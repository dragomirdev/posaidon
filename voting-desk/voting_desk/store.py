"""Reads the cleaned facts from Lakebase or Gold, and writes the decision register through a SQL warehouse."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .library import Library, embedder

FACTS = ["agent", "line_no", "kind", "source", "series_id", "observed_at", "value", "unit", "text", "detail",
         "collector_ok_at", "built_at"]          # the columns of Gold agent_facts, and of its live copy in Lakebase
TABLES = {
    "proposals": """proposal_id STRING, created_at TIMESTAMP, status STRING, pair STRING, direction STRING, entry DOUBLE,
        stop DOUBLE, target DOUBLE, strategy STRING, timeframe STRING, hold_hours DOUBLE, reasoning STRING""",
    "votes": """decision_id STRING, round INT, agent STRING, vote DOUBLE, confidence DOUBLE, view STRING, abstained BOOLEAN,
        evidence STRING, reason STRING, model STRING, voted_at TIMESTAMP""",
    "decisions": """decision_id STRING, proposal_id STRING, decided_at TIMESTAMP, outcome STRING, reason STRING, score DOUBLE,
        agreement DOUBLE, voters INT, exit_by TIMESTAMP, challenge STRING, challenge_severity STRING, warnings STRING,
        direction STRING, entry DOUBLE, stop DOUBLE, target DOUBLE, strategy STRING, full_record STRING""",
    "paper_trades": """decision_id STRING, at TIMESTAMP, event STRING, reason STRING, direction STRING, strategy STRING,
        units INT, price DOUBLE, pnl_usd DOUBLE, position_id STRING""",
    "strategy_reviews": """strategy STRING, version INT, status STRING, why STRING, first_bar TIMESTAMP, last_bar TIMESTAMP,
        cost_pips DOUBLE, trades INT, win_rate DOUBLE, avg_r DOUBLE, t_stat DOUBLE, net_pips DOUBLE, max_drawdown_r DOUBLE,
        first_half_avg_r DOUBLE, second_half_avg_r DOUBLE, reviewed_at TIMESTAMP""",
    "agent_weights": "agent STRING, weight DOUBLE, set_at TIMESTAMP, reason STRING",
}


def _time(x):
    if x is None or isinstance(x, datetime):
        return x
    t = datetime.fromisoformat(x.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _fact(row) -> dict:
    f = dict(zip(FACTS, row))
    f.update({k: _time(f[k]) for k in ("observed_at", "collector_ok_at", "built_at")})
    f["line_no"], f["value"] = int(f["line_no"]), None if f["value"] is None else float(f["value"])
    return f


def records(r: dict) -> tuple[list[dict], dict]:
    """The rows of `votes` and `decisions` for one decision."""
    at = r["decided_at"].isoformat()
    votes = [{"decision_id": r["decision_id"], "round": n, "agent": v["agent"], "vote": v["vote"],
              "confidence": v["confidence"], "view": v["view"], "abstained": v["abstained"],
              "evidence": json.dumps([r["evidence"][v["agent"]][int(e[1:]) - 1] for e in v["evidence"]]),
              "reason": v["reason"], "model": r["models"]["voters"], "voted_at": at}
             for n in (1, 2) for v in r[f"round{n}"]]
    p, d, c = r["proposal"], r["decision"], r["challenge"] or {}
    return votes, {
        "decision_id": r["decision_id"], "proposal_id": p["proposal_id"], "decided_at": at, "outcome": d["outcome"],
        "reason": d["reason"], "score": d["score"], "agreement": d["agreement"], "voters": d["voters"],
        "exit_by": d["exit_by"].isoformat() if d["exit_by"] else None, "challenge": c.get("argument"),
        "challenge_severity": c.get("severity"), "warnings": json.dumps(d["warnings"]),
        **{k: p[k] for k in ("direction", "entry", "stop", "target", "strategy")},
        "full_record": json.dumps(r, default=str)}


class SqlStore:
    live = True

    def __init__(self, workspace, warehouse_id: str, gold: str, desk: str, lakebase: tuple | None = None):
        """`gold` is the schema of agent_facts and of the RAG passages. `lakebase` is (host, endpoint) of the live copy, if any."""
        self.w, self.warehouse, self.gold, self.desk, self.lakebase = workspace, warehouse_id, gold, desk, lakebase
        self.library = Library(self.sql, gold, embedder(workspace) if workspace else None)

    def sql(self, statement: str, **params) -> list[list]:
        from databricks.sdk.service.sql import StatementParameterListItem, StatementState as S
        api = self.w.statement_execution
        r = api.execute_statement(statement, self.warehouse, wait_timeout="50s",
                                  parameters=[StatementParameterListItem(name=k, value=v) for k, v in params.items()])
        while r.status.state in (S.PENDING, S.RUNNING):
            time.sleep(2)
            r = api.get_statement(r.statement_id)
        if r.status.state != S.SUCCEEDED:
            raise RuntimeError(f"SQL {r.status.state.value}: {r.status.error.message if r.status.error else ''}"[:800])
        rows, chunk = [], r.result
        while chunk:
            rows += chunk.data_array or []
            chunk = api.get_statement_result_chunk_n(r.statement_id, chunk.next_chunk_index) \
                if chunk.next_chunk_index is not None else None
        return rows

    def create_tables(self):
        self.sql(f"CREATE SCHEMA IF NOT EXISTS {self.desk}")
        for name, columns in TABLES.items():
            self.sql(f"CREATE TABLE IF NOT EXISTS {self.desk}.{name} ({columns}) USING DELTA")

    def facts(self) -> list[dict]:
        """What the agents may read: the cleaned facts, from Lakebase if this run can reach it, else from Gold."""
        if self.lakebase:
            try:
                return self._live_facts()
            except Exception as e:  # noqa: BLE001 - Gold holds the same rows
                print(f"Lakebase facts not available, reading Gold instead: {type(e).__name__}: {e}"[:400])
        utc = "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX"
        cols = [f'date_format({c}, "{utc}")' if c in ("observed_at", "collector_ok_at", "built_at") else c for c in FACTS]
        return [_fact(r) for r in self.sql(f"SELECT {', '.join(cols)} FROM {self.gold}.agent_facts ORDER BY agent, line_no")]

    def _live_facts(self) -> list[dict]:
        import os
        import sys
        os.environ["LAKEBASE_HOST"], os.environ["LAKEBASE_ENDPOINT"] = self.lakebase
        folder = str(Path(__file__).resolve().parents[2] / "src" / "desk")
        if folder not in sys.path:
            sys.path.append(folder)
        import lakebase      # signs in to Databricks when it is loaded
        with lakebase.connect(autocommit=True) as conn:
            rows = conn.execute(f"SELECT {', '.join(FACTS)} FROM trading_live.agent_facts ORDER BY agent, line_no").fetchall()
        if not rows:
            raise RuntimeError("trading_live.agent_facts is empty")
        return [_fact(r) for r in rows]

    def weights(self):
        got = self.sql(f"""SELECT agent, weight FROM {self.desk}.agent_weights
                           QUALIFY row_number() OVER (PARTITION BY agent ORDER BY set_at DESC) = 1""")
        return {a: min(3.0, max(0.0, float(w))) for a, w in got}

    def insert(self, table: str, rows: list[dict]):
        columns = [c.split()[0] for c in TABLES[table].split(",")]
        types = [" ".join(c.split()) for c in TABLES[table].split(",")]
        struct = ", ".join(f"{t.split()[0]}: {t.split()[1]}" for t in types)
        self.sql(f"INSERT INTO {self.desk}.{table} ({', '.join(columns)}) SELECT r.* FROM "
                 f"(SELECT explode(from_json(:rows, 'array<struct<{struct}>>')) AS r)", rows=json.dumps(rows))

    def save(self, result):
        votes, decision = records(result)
        self.insert("votes", votes)
        self.insert("decisions", [decision])     # last: a decision row means its votes are complete

    def pending(self) -> list[dict]:
        """Proposals from a strategy that are at most 1 hour old and have no decision yet."""
        columns = [c.split()[0] for c in TABLES["proposals"].split(",")]
        got = self.sql(f"""SELECT {', '.join(columns)} FROM {self.desk}.proposals p
                           WHERE status = 'pending' AND created_at >= current_timestamp() - INTERVAL 1 HOUR
                             AND NOT EXISTS (SELECT 1 FROM {self.desk}.decisions d WHERE d.proposal_id = p.proposal_id)
                           ORDER BY created_at""")
        return [dict(zip(columns, r)) for r in got]
