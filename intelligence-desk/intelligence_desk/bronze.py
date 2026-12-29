"""Writes to the Bronze Delta tables (Databricks), or to local JSON lines for a dry run."""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

from .core import RunResult, utcnow

ROW_SCHEMA = """record_id STRING, agent STRING, source STRING, series_id STRING, record_key STRING,
 region STRING, observed_at TIMESTAMP, value DOUBLE, unit STRING, title STRING, url STRING,
 payload STRING, run_id STRING, ingested_at TIMESTAMP"""
RUN_SCHEMA = """run_id STRING, agent STRING, status STRING, records_fetched INT, records_new BIGINT,
 errors STRING, paused STRING, started_at TIMESTAMP, finished_at TIMESTAMP"""
COLUMNS = [c.split()[0] for c in ROW_SCHEMA.split(",")]


class DeltaSink:
    def __init__(self, spark, schema: str):
        self.spark = spark
        self.table, self.runs = f"{schema}.intelligence_raw", f"{schema}.intelligence_runs"
        spark.sql(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        # Partitioned by agent so that the 9 agents can write at the same time without conflicts.
        spark.sql(f"CREATE TABLE IF NOT EXISTS {self.table} ({ROW_SCHEMA}) USING DELTA PARTITIONED BY (agent)")
        spark.sql(f"CREATE TABLE IF NOT EXISTS {self.runs} ({RUN_SCHEMA}) USING DELTA")

    def write(self, res: RunResult) -> int:
        new = self._merge(res) if res.records else 0
        run = [(res.run_id, res.agent, res.status, len(res.records), new,
                json.dumps(res.errors), json.dumps(res.paused), res.started_at, utcnow())]
        self.spark.createDataFrame(run, RUN_SCHEMA).write.format("delta").mode("append").saveAsTable(self.runs)
        return new

    def _merge(self, res: RunResult) -> int:
        rows = [tuple(r.row()[c] for c in COLUMNS) for r in res.records]
        view = f"incoming_{res.run_id}"
        self.spark.createDataFrame(rows, ROW_SCHEMA).createOrReplaceTempView(view)
        sql = (f"MERGE INTO {self.table} t USING {view} s "
               f"ON t.agent = '{res.agent}' AND t.record_id = s.record_id "
               "WHEN NOT MATCHED THEN INSERT *")
        for attempt in range(5):
            try:
                self.spark.sql(sql)
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 4 or "concurrent" not in str(e).lower():
                    raise
                time.sleep(2 ** attempt + random.random())
        return self.spark.table(self.table).where(
            f"agent = '{res.agent}' AND run_id = '{res.run_id}'").count()


class JsonSink:
    """Dry run: same rows, same de-duplication, no Databricks."""

    def __init__(self, folder: str):
        self.path = Path(folder) / "intelligence_raw.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seen = set()
        if self.path.exists():
            self.seen = {json.loads(x)["record_id"] for x in self.path.open()}

    def write(self, res: RunResult) -> int:
        new = [r for r in res.records if r.record_id not in self.seen]
        with self.path.open("a") as f:
            for r in new:
                f.write(json.dumps(r.row(), default=str) + "\n")
        self.seen |= {r.record_id for r in new}
        return len(new)
