# Databricks notebook source
"""
60_replay_agents.py – replay recent history through the voting agents (demo data)

Purpose
    Fills the dashboard's Desk and Agents pages before the desk has traded,
    by replaying recent GBP/USD hourly bars through the agents:
      1. loads GBP/USD 1-hour bars from Yahoo Finance (ticker GBPUSD=X),
      2. works out EMA 5, 8 and 13 on every bar,
      3. for each bar inside the New York session (09:30-17:00), asks every
         voting agent for BUY, SELL or HOLD with a confidence and a reason,
      4. writes the decisions to history.decision_cycle, the votes to
         history.agent_vote, and what the market did 1 and 4 hours later to
         research.decision_outcome.

Clearly marked as replay data
    Every row it writes has a cycle_id that starts with "replay-" and the
    strategy_id "replay_ema_5_8_13", so replay rows never mix with real paper
    trading. The last cell deletes them all again; run it before the desk goes
    live, or whenever you want a clean slate. Running the notebook again first
    removes the previous replay, so it never doubles up.

The candidate (no LLM involved)
    EMA 5 > EMA 8 > EMA 13 -> BUY candidate; EMA 5 < EMA 8 < EMA 13 -> SELL
    candidate; anything else -> no candidate. The final decision follows the
    desk's rule: trade only if every agent agrees with the candidate.

Parameters (widgets)
    agents  : the same JSON map as the desk job, for example
              {"llama_judgement": {"endpoint": "databricks-meta-llama-3-3-70b-instruct", "kind": "model"}}
    days    : how many calendar days to replay (Yahoo keeps 730 days of hourly bars)

Requires
    %pip install yfinance
    Outbound access to Yahoo Finance. The free account allows only trusted
    internet addresses; the first cell tells you at once if Yahoo is blocked.
"""

# COMMAND ----------
# MAGIC %pip install -q yfinance

# COMMAND ----------
import json
import os
import time
import uuid
from datetime import datetime, timezone

import pandas as pd
from mlflow.deployments import get_deploy_client

dbutils.widgets.text("agents", json.dumps({"llama_judgement": {
    "endpoint": "databricks-meta-llama-3-3-70b-instruct", "kind": "model"}}))
dbutils.widgets.text("days", "30")

CAT = "posaidon"
STRATEGY_ID = "replay_ema_5_8_13"
AGENTS = {n: (v if isinstance(v, dict) else {"endpoint": v, "kind": "agent"})
          for n, v in json.loads(dbutils.widgets.get("agents")).items()}
DAYS = int(dbutils.widgets.get("days"))
RUN = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
VOTER_INSTRUCTIONS = (
    "You are one voting member of a GBP/USD paper-trading desk that trades the EMA 5/8/13 "
    "trend on 1-hour bars. Judge the bar from the indicators given: vote BUY when the short "
    "EMAs support a rise, SELL when they support a fall, HOLD when the picture is mixed or flat. "
    "Answer with one JSON object and nothing else: "
    '{"vote": "BUY|SELL|HOLD", "confidence": 0.0-1.0, "reason": "one short sentence"}')


# -----------------------------------------------------------------------------
# load_bars
# Downloads GBP/USD 1-hour bars from Yahoo Finance.
#
# Parameters
#   days : how many calendar days back to fetch
#
# Returns
#   A DataFrame with bar_ts (UTC, bar open), open, high, low, close.
# -----------------------------------------------------------------------------
def load_bars(days: int) -> pd.DataFrame:
    import yfinance as yf
    raw = yf.download("GBPUSD=X", period=f"{days}d", interval="1h",
                      auto_adjust=False, progress=False)
    if raw.empty:
        raise RuntimeError("Yahoo returned no data: the address may be blocked on this account")
    if isinstance(raw.columns, pd.MultiIndex):          # newer yfinance: (field, ticker)
        raw.columns = raw.columns.get_level_values(0)
    df = raw.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
    df.index = pd.to_datetime(df.index, utc=True)
    return df.rename_axis("bar_ts").reset_index()


# -----------------------------------------------------------------------------
# add_signals
# Adds EMA 5, 8 and 13, the EMA candidate, the session flag and the moves
# 1 and 4 bars later (in pips) that the outcome table needs.
#
# Parameters
#   bars : DataFrame from load_bars()
#
# Returns
#   The same rows with ema_5, ema_8, ema_13, candidate, in_session,
#   session_date, move_1h and move_4h added.
# -----------------------------------------------------------------------------
def add_signals(bars: pd.DataFrame) -> pd.DataFrame:
    df = bars.sort_values("bar_ts").reset_index(drop=True)
    for n in (5, 8, 13):
        df[f"ema_{n}"] = df["close"].ewm(span=n, adjust=False).mean()
    up = (df.ema_5 > df.ema_8) & (df.ema_8 > df.ema_13)
    down = (df.ema_5 < df.ema_8) & (df.ema_8 < df.ema_13)
    df["candidate"] = None
    df.loc[up, "candidate"] = "BUY"
    df.loc[down, "candidate"] = "SELL"
    close_ny = (df.bar_ts + pd.Timedelta(hours=1)).dt.tz_convert("America/New_York")
    open_ny = df.bar_ts.dt.tz_convert("America/New_York")
    minutes_open = open_ny.dt.hour * 60 + open_ny.dt.minute
    minutes_close = close_ny.dt.hour * 60 + close_ny.dt.minute
    # the desk's rule: the whole bar lies inside 09:30-17:00 New York on a weekday
    df["in_session"] = (open_ny.dt.weekday < 5) & (minutes_open >= 9 * 60 + 30) & \
                       (minutes_close <= 17 * 60) & (minutes_close > minutes_open)
    df["session_date"] = close_ny.dt.date
    df["move_1h"] = (df.close.shift(-1) - df.close) * 10000
    df["move_4h"] = (df.close.shift(-4) - df.close) * 10000
    df = df.iloc[13:]                                    # let the EMAs settle first
    return df.reset_index(drop=True)


# -----------------------------------------------------------------------------
# ask_agent
# Asks one agent for its vote on one bar.
#
# Parameters
#   name  : the agent's name, as in the agents map
#   agent : {"endpoint": ..., "kind": "model" | "agent"}
#   bar   : one row of the signals DataFrame
#
# Returns
#   A dict with agent_name, model_version, vote, confidence and reason, or
#   None if the agent failed or answered badly (counted as a missing vote).
# -----------------------------------------------------------------------------
def ask_agent(name: str, agent: dict, bar) -> dict | None:
    question = {
        "instrument": "GBPUSD", "timeframe": "1h", "bar_close_utc": str(bar.bar_ts + pd.Timedelta(hours=1)),
        "close": round(float(bar.close), 5), "ema_5": round(float(bar.ema_5), 5),
        "ema_8": round(float(bar.ema_8), 5), "ema_13": round(float(bar.ema_13), 5),
        "rule_engine_candidate": bar.candidate or "none",
    }
    messages = [{"role": "user", "content": "Vote on this bar:\n" + json.dumps(question)}]
    if agent.get("kind") == "model":
        inputs = {"messages": [{"role": "system", "content": VOTER_INSTRUCTIONS}] + messages,
                  "max_tokens": 200, "temperature": 0}
    else:
        inputs = {"messages": [{"role": "user", "content": VOTER_INSTRUCTIONS}] + messages}
    try:
        resp = get_deploy_client("databricks").predict(endpoint=agent["endpoint"], inputs=inputs)
        text = resp["choices"][0]["message"]["content"] if "choices" in resp \
            else resp["messages"][-1]["content"]
        reply = json.loads(text[text.find("{"): text.rfind("}") + 1])
        vote = str(reply["vote"]).upper()
        if vote not in ("BUY", "SELL", "HOLD"):
            raise ValueError(vote)
        return {"agent_name": name, "model_version": agent["endpoint"], "vote": vote,
                "confidence": max(0.0, min(1.0, float(reply.get("confidence", 0.5)))),
                "reason": str(reply.get("reason", ""))[:2000]}
    except Exception as exc:
        print(f"{name} gave no valid vote at {bar.bar_ts}: {exc}")
        return None


# -----------------------------------------------------------------------------
# decide
# The desk's rule: trade only if there is a candidate and every agent voted
# for it. Anything else is HOLD.
#
# Parameters
#   candidate : "BUY", "SELL" or None
#   votes     : the agents' votes for this bar (missing votes left out)
#
# Returns
#   "BUY", "SELL" or "HOLD".
# -----------------------------------------------------------------------------
def decide(candidate, votes) -> str:
    if candidate is None or len(votes) < len(AGENTS):
        return "HOLD"
    return candidate if all(v["vote"] == candidate for v in votes) else "HOLD"


# COMMAND ----------
# ---- 1. Bars and signals ----------------------------------------------------
signals = add_signals(load_bars(DAYS))
session = signals[signals.in_session].reset_index(drop=True)
print(f"{len(signals)} bars loaded, {len(session)} inside the New York session, "
      f"{session.candidate.notna().sum()} with an EMA candidate; agents: {list(AGENTS)}")

# COMMAND ----------
# ---- 2. Ask every agent about every session bar ------------------------------
# One call at a time, about 1.6 seconds apart: the free account allows about
# 2,400 calls an hour to a hosted model, and calls beyond that wait through
# long retries. Calls from worker threads hang on serverless, so no threads.
# 30 days of 1-hour bars (about 200 session bars) take about 8 minutes per agent.
os.environ["MLFLOW_HTTP_REQUEST_TIMEOUT"] = "30"
os.environ["MLFLOW_HTTP_REQUEST_MAX_RETRIES"] = "3"
jobs = [(i, name, agent) for i in range(len(session)) for name, agent in AGENTS.items()]
votes_by_bar = {}
for k, (i, name, agent) in enumerate(jobs, 1):
    v = ask_agent(name, agent, session.iloc[i])
    if v:
        votes_by_bar.setdefault(i, []).append(v)
    if k % 25 == 0:
        print(f"{k}/{len(jobs)} questions asked", flush=True)
    time.sleep(1.6)
print(f"{sum(len(v) for v in votes_by_bar.values())} valid votes out of {len(jobs)} questions")

# COMMAND ----------
# ---- 3. Build the rows ---------------------------------------------------------
now = datetime.now(timezone.utc).replace(tzinfo=None)
cycles, votes, outcomes = [], [], []
for i, bar in session.iterrows():
    cycle_id = f"replay-{RUN}-{bar.bar_ts:%Y%m%d%H}"
    bar_votes = votes_by_bar.get(i, [])
    trade_date = bar.session_date
    cycles.append({
        "cycle_id": cycle_id, "session_date": bar.session_date,
        "bar_ts": bar.bar_ts.tz_convert("UTC").tz_localize(None).to_pydatetime(), "instrument": "GBPUSD",
        "strategy_id": STRATEGY_ID, "strategy_version": 0, "candidate_side": bar.candidate,
        "final_decision": decide(bar.candidate, bar_votes), "decided_at": now,
        "trade_date": trade_date})
    for v in bar_votes:
        votes.append({"vote_id": f"{cycle_id}-{v['agent_name']}", "cycle_id": cycle_id,
                      "agent_name": v["agent_name"], "model_version": v["model_version"],
                      "vote": v["vote"], "confidence": v["confidence"], "reason": v["reason"],
                      "trace_id": None, "trade_date": trade_date})
    if pd.notna(bar.move_4h):
        majority = pd.Series([v["vote"] for v in bar_votes]).mode()
        maj = majority.iloc[0] if len(majority) else None
        right = None if maj is None else bool(
            (maj == "BUY" and bar.move_4h > 0) or (maj == "SELL" and bar.move_4h < 0) or
            (maj == "HOLD" and abs(bar.move_4h) <= 10))
        pnl = None if bar.candidate is None else (bar.move_4h if bar.candidate == "BUY" else -bar.move_4h)
        outcomes.append({"cycle_id": cycle_id,
                         "move_1h_pips": None if pd.isna(bar.move_1h) else round(float(bar.move_1h), 1),
                         "move_4h_pips": round(float(bar.move_4h), 1),
                         "would_have_pnl": None if pnl is None else round(float(pnl), 1),
                         "agents_right": right})
print(f"{len(cycles)} decisions, {len(votes)} votes, {len(outcomes)} outcomes")

# COMMAND ----------
# ---- 4. Replace any earlier replay, then write ---------------------------------
for table in ("history.agent_vote", "research.decision_outcome", "history.decision_cycle"):
    spark.sql(f"DELETE FROM {CAT}.{table} WHERE cycle_id LIKE 'replay-%'")

# explicit column types, so an empty value is written as NULL, never as NaN
spark.createDataFrame(cycles, schema=(
    "cycle_id string, session_date date, bar_ts timestamp, instrument string, strategy_id string, "
    "strategy_version int, candidate_side string, final_decision string, decided_at timestamp, "
    "trade_date date")).createOrReplaceTempView("replay_cycles")
spark.sql(f"""
    INSERT INTO {CAT}.history.decision_cycle
      (cycle_id, session_date, bar_ts, instrument, strategy_id, strategy_version,
       candidate_side, entry, stop, target, final_decision, decided_at, trade_date)
    SELECT cycle_id, session_date, bar_ts, instrument, strategy_id, strategy_version,
           candidate_side, NULL, NULL, NULL, final_decision, decided_at, trade_date
    FROM replay_cycles""")
if votes:
    spark.createDataFrame(votes, schema=(
        "vote_id string, cycle_id string, agent_name string, model_version string, vote string, "
        "confidence double, reason string, trace_id string, trade_date date")
    ).createOrReplaceTempView("replay_votes")
    spark.sql(f"""
        INSERT INTO {CAT}.history.agent_vote
          (vote_id, cycle_id, agent_name, model_version, vote, confidence, reason, trace_id, trade_date)
        SELECT vote_id, cycle_id, agent_name, model_version, vote, CAST(confidence AS DECIMAL(4,3)),
               reason, trace_id, trade_date
        FROM replay_votes""")
if outcomes:
    spark.createDataFrame(outcomes, schema=(
        "cycle_id string, move_1h_pips double, move_4h_pips double, would_have_pnl double, "
        "agents_right boolean")).createOrReplaceTempView("replay_outcomes")
    spark.sql(f"""
        INSERT INTO {CAT}.research.decision_outcome
          (cycle_id, move_1h_pips, move_4h_pips, would_have_pnl, agents_right)
        SELECT cycle_id, CAST(move_1h_pips AS DECIMAL(10,1)), CAST(move_4h_pips AS DECIMAL(10,1)),
               CAST(would_have_pnl AS DECIMAL(10,1)), agents_right
        FROM replay_outcomes""")
display(spark.sql(f"""
    SELECT d.final_decision, v.agent_name, v.vote, count(*) AS n
    FROM {CAT}.history.decision_cycle d
    LEFT JOIN {CAT}.history.agent_vote v USING (cycle_id)
    WHERE d.cycle_id LIKE 'replay-%'
    GROUP BY ALL ORDER BY ALL"""))

# COMMAND ----------
# ---- 5. Clean-up: remove all replay rows (run on its own when you want them gone)
# for table in ("history.agent_vote", "research.decision_outcome", "history.decision_cycle"):
#     spark.sql(f"DELETE FROM {CAT}.{table} WHERE cycle_id LIKE 'replay-%'")
