"""Reads Bronze and writes the decision register: through a SQL warehouse, or from local files for a dry run."""
from __future__ import annotations

import csv
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIELDS = ["agent", "source", "series_id", "record_key", "observed_at", "value", "unit", "title", "payload",
          "description", "ingested_at"]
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


def _row(d: dict) -> dict:
    d["observed_at"], d["ingested_at"] = _time(d["observed_at"] or None), _time(d["ingested_at"])
    d["value"] = float(d["value"]) if d["value"] not in (None, "") else None
    return d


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


class LocalStore:
    """bronze-sample.csv in, decisions.jsonl out. The newest `ingested_at` stands in for the last good run."""
    live = False

    def __init__(self, csv_file: str, out: str | None = None):
        csv.field_size_limit(10 ** 9)
        with open(csv_file, encoding="utf-8-sig", newline="") as f:
            self.rows = [_row(r) for r in csv.DictReader(f)]
        for r in self.rows:
            r["description"] = json.loads(r["payload"]).get("description")
        self.out = Path(out) if out else None

    def bronze(self, now):
        rows = [r for r in self.rows if r["ingested_at"] <= now]
        last: dict = {}
        for r in rows:
            last[r["agent"]] = max(last.get(r["agent"], r["ingested_at"]), r["ingested_at"])
        return rows, last

    def weights(self):
        return {}

    def save(self, result):
        records(result)
        if self.out:
            self.out.parent.mkdir(parents=True, exist_ok=True)
            with self.out.open("a") as f:
                f.write(json.dumps(result, default=str) + "\n")


class SqlStore:
    live = True

    def __init__(self, workspace, warehouse_id: str, bronze: str, desk: str, save: bool = True):
        self.w, self.warehouse, self.bronze_schema, self.desk, self.saving = workspace, warehouse_id, bronze, desk, save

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

    def bronze(self, now):
        at = now.isoformat()
        utc = "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX"
        rows = self.sql(
            f"""SELECT agent, source, series_id, record_key, date_format(observed_at, "{utc}"), value, unit, title,
                       CASE WHEN source = 'derived' THEN payload END, left(get_json_object(payload, '$.description'), 400),
                       date_format(ingested_at, "{utc}")
                FROM {self.bronze_schema}.intelligence_raw
                WHERE ingested_at <= CAST(:at AS TIMESTAMP) AND observed_at IS NOT NULL
                QUALIFY row_number() OVER (PARTITION BY agent, source, series_id ORDER BY observed_at DESC, ingested_at DESC) <= 500""",
            at=at)
        runs = self.sql(
            f"""SELECT agent, date_format(max(finished_at), "{utc}") FROM {self.bronze_schema}.intelligence_runs
                WHERE status IN ('ok', 'partial') AND finished_at <= CAST(:at AS TIMESTAMP) GROUP BY agent""", at=at)
        return [_row(dict(zip(FIELDS, r))) for r in rows], {a: _time(t) for a, t in runs}

    def weights(self):
        if not self.saving:
            return {}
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
        if self.saving:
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
