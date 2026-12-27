# Databricks notebook source
"""
20_register_strategy.py – strategy YAML files from Git into config.strategy_config

Purpose
    Reads every strategy file in the project's strategies/ folder (deployed
    from Git by the bundle), checks it, and registers each new version in
    posaidon.config.strategy_config with status 'draft'. Runs on every bundle
    deployment and can be run by hand. Codex proposes new versions as YAML
    files in a pull request; once merged, this job registers them.

Rules
    - A version is immutable: registering the same strategy_id and version
      with different parameters fails. Change the version number instead.
    - The daily-loss limits are not allowed in a strategy file; they belong to
      the independent risk service.
    - Registering never makes a version live; only 21_promote_strategy.py does.

Parameters (job widgets)
    strategies_dir : folder with the YAML files, for example ../../strategies
    git_commit     : commit being deployed (the bundle passes it in)
    created_by     : person or agent registering the versions

Requires
    pyyaml
"""

# COMMAND ----------
# MAGIC %pip install -q pyyaml

# COMMAND ----------
import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

import timeframes

CATALOG = "posaidon"
REQUIRED = {"strategy_id", "version", "instrument", "timeframe", "ema", "live_session",
            "breakout_avoidance_candles", "atr_period", "stop_loss_atr_multiple",
            "take_profit_pips", "trailing", "spread_pips"}
FORBIDDEN = {"daily_loss_limits", "max_daily_loss", "risk_limits"}


# -----------------------------------------------------------------------------
# validate
# Checks that a strategy file is complete and its values are sensible, before
# anything is written.
#
# Parameters
#   spec : the parsed YAML file as a dict
#   path : the file's path, used in error messages
#
# Returns
#   Nothing. Raises ValueError with a clear message if the file is not valid.
# -----------------------------------------------------------------------------
def validate(spec: dict, path: Path) -> None:
    missing = REQUIRED - spec.keys()
    if missing:
        raise ValueError(f"{path.name}: missing {sorted(missing)}")
    if FORBIDDEN & spec.keys():
        raise ValueError(f"{path.name}: loss limits belong to the risk service, not the strategy")
    if spec["timeframe"] not in timeframes.MINUTES:
        raise ValueError(f"{path.name}: timeframe must be one of {sorted(timeframes.MINUTES)}")
    if sorted(spec["ema"]) != spec["ema"] or len(spec["ema"]) != 3:
        raise ValueError(f"{path.name}: ema must be three periods, shortest first")
    if not 0.5 <= float(spec["stop_loss_atr_multiple"]) <= 10:
        raise ValueError(f"{path.name}: stop_loss_atr_multiple out of range")
    if not 1 <= float(spec["take_profit_pips"]) <= 500:
        raise ValueError(f"{path.name}: take_profit_pips out of range")
    t = spec["trailing"]
    if float(t["distance_pips"]) >= float(t["activation_pips"]):
        raise ValueError(f"{path.name}: trailing distance must be smaller than activation")


# ---- Read, check and register -------------------------------------------------
folder = Path(dbutils.widgets.get("strategies_dir"))
git_commit = dbutils.widgets.get("git_commit")
created_by = dbutils.widgets.get("created_by")
now = datetime.now(timezone.utc)

rows = []
for path in sorted(folder.glob("*.yaml")):
    spec = yaml.safe_load(path.read_text())
    validate(spec, path)
    rows.append({
        "strategy_id": spec["strategy_id"],
        "version": int(spec["version"]),
        "params": json.dumps(spec, sort_keys=True),
        "status": "draft",
        "git_commit": git_commit,
        "created_by": created_by,
        "created_at": now,
    })

if rows:
    spark.createDataFrame(rows).createOrReplaceTempView("new_versions")

    # a version that already exists with different parameters is an error
    changed = spark.sql(f"""
        SELECT n.strategy_id, n.version
        FROM new_versions n
        JOIN {CATALOG}.config.strategy_config c USING (strategy_id, version)
        WHERE c.params <> n.params
    """).collect()
    if changed:
        raise ValueError(f"versions are immutable, bump the version number: {changed}")

    spark.sql(f"""
        MERGE INTO {CATALOG}.config.strategy_config t
        USING new_versions s
        ON t.strategy_id = s.strategy_id AND t.version = s.version
        WHEN NOT MATCHED THEN INSERT
          (strategy_id, version, params, status, git_commit, created_by, created_at)
          VALUES (s.strategy_id, s.version, s.params, s.status, s.git_commit, s.created_by, s.created_at)
    """)
print(f"checked {len(rows)} strategy files")
