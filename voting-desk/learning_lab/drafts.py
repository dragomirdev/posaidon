"""The drafts table, and which strategies are live: the ones in the code plus the drafts the human approved."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone

from strategy_desk.strategies import STRATEGIES, Strategy

from . import spec, tune

CODE = list(STRATEGIES)         # as written in the code, before any approved draft is added

TABLES = {
    "strategy_drafts": """draft_id STRING, created_at TIMESTAMP, agent STRING, strategy STRING, version INT, definition STRING,
        reason STRING, status STRING, why STRING, results STRING, needed_t DOUBLE""",
    # One row per test of a draft on new prices, and one per human decision. The newest row counts; nothing is overwritten.
    "draft_checks": """draft_id STRING, at TIMESTAMP, trades INT, avg_r DOUBLE, net_pips DOUBLE, live_trades INT, live_avg_r DOUBLE""",
    "draft_decisions": "draft_id STRING, at TIMESTAMP, decision STRING, decided_by STRING",
    "lab_notes": "at TIMESTAMP, agent STRING, note STRING, facts STRING",
}


def create_tables(store):
    for name, columns in TABLES.items():
        store.sql(f"CREATE TABLE IF NOT EXISTS {store.desk}.{name} ({columns}) USING DELTA")


def add(store, table: str, row: dict):
    """One row. `store.insert` only knows the voting desk's own tables."""
    columns = [c.split() for c in TABLES[table].split(",")]
    row = {c: row.get(c) for c, _ in columns}
    struct = ", ".join(f"{c}: {t}" for c, t in columns)
    store.sql(f"INSERT INTO {store.desk}.{table} ({', '.join(row)}) SELECT r.* FROM "
              f"(SELECT from_json(:row, 'struct<{struct}>') AS r)", row=json.dumps(row))


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


COLUMNS = ("draft_id", "created_at", "agent", "strategy", "version", "definition", "reason", "status", "why", "results", "decision", "was_approved")


def load(store) -> list[dict]:
    """Every draft, oldest first, with the human's latest decision."""
    rows = store.sql(f"""
        SELECT d.draft_id, date_format(d.created_at, "yyyy-MM-dd'T'HH:mm:ssXXX"), d.agent, d.strategy, d.version, d.definition, d.reason,
               d.status, d.why, d.results, h.decision, coalesce(h.was_approved, false)
        FROM {store.desk}.strategy_drafts d
        LEFT JOIN (SELECT draft_id, max_by(decision, at) AS decision, max(decision = 'approve') AS was_approved
                   FROM {store.desk}.draft_decisions GROUP BY draft_id) h ON h.draft_id = d.draft_id
        ORDER BY d.created_at""")
    out = [dict(zip(COLUMNS, r)) for r in rows]
    for d in out:
        d["definition"], d["version"] = json.loads(d["definition"]), int(d["version"])
        d["was_approved"] = d["was_approved"] in (True, "true")            # a SQL warehouse returns text
        d["created_at"] = datetime.fromisoformat(d["created_at"].replace("Z", "+00:00"))
    return out


def build(d: dict) -> Strategy:
    """The strategy a draft describes, checked again, because a table can be edited by hand."""
    if d["agent"] == "strategy_scout":
        return spec.strategy(spec.check_name(d["strategy"]), d["version"], spec.check_spec(d["definition"]))
    base = next(s for s in CODE if s.name == d["strategy"])
    current = tune.params(base)
    for k, v in d["definition"].items():
        if current.get(k) != v:
            tune.check_change(tune.changed(base, {x: y for x, y in d["definition"].items() if x != k}, 0), k, v)
    return tune.changed(base, d["definition"], d["version"])


def live(drafts: list[dict]) -> list[Strategy]:
    """The strategies in the code. An approved change replaces the version it improves, an approved new one is added.
    A new one that was approved and later declined opens nothing more, but stays listed so that its open trade still closes."""
    out = {s.name: s for s in CODE}
    for d in drafts:
        if d["decision"] == "approve" and (d["strategy"] not in out or d["version"] > out[d["strategy"]].version):
            out[d["strategy"]] = build(d)
        elif d["was_approved"] and d["strategy"] not in out:
            s = build(d)
            out[s.name] = replace(s, signals=lambda bars: [], rules=f"Switched off. {s.rules}")
    return list(out.values())


def use_approved(store) -> None:
    """Puts the approved drafts into the running program's list of strategies. Without a Learning lab nothing changes."""
    if not store.sql(f"SHOW TABLES IN {store.desk} LIKE 'strategy_drafts'"):
        return
    STRATEGIES[:] = live(load(store))
    print("Strategies: " + ", ".join(f"{s.name} v{s.version}" for s in STRATEGIES))
