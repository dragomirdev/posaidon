# Databricks notebook source
"""
30_decision_cycle.py – one decision on the bar that has just closed

Purpose
    Last task of the desk job, after the bars and features are updated and
    synced. Runs once per bar of the desk's timeframe (every 5 minutes on the
    5m chart, once a day on the daily chart). For the bar that has just
    closed it:
      1. waits until the bar is in Lakebase (synced table features_live),
      2. manages the open trade: stop, target, trailing stop, end of session,
      3. asks the rule engine for a candidate if no trade is open,
      4. asks the voting agents (Llama, Claude, OpenAI or any mix, as set in
         the agents parameter) to vote on the candidate,
      5. lets the decision desk decide: any disagreement means HOLD,
      6. records the decision and votes,
      7. asks the independent risk service (the posaidon-risk app), which
         writes its own verdict to risk_check and can veto or halve the size,
      8. sends the order to the paper account, or asks the human first - only
         if the risk service's row in risk_check approves it.

Safety
    - The agents are called before the write transaction starts, so a slow
      agent never holds database locks.
    - Every price level comes from rules.py; the agents only vote.
    - One decision per bar: Lakebase rejects a second row for the same bar.
    - The desk cannot approve its own trades: only the risk service may write
      risk_check (Lakebase role posaidon_risk), and if the risk service cannot
      be reached the desk does not trade (fail closed).
    - The live strategy version must declare the desk's timeframe; otherwise
      the cycle stops, because its stops and targets were tuned for another
      bar length.

Parameters (job widgets)
    agents      : JSON map of agent name -> Model Serving endpoint. The value
                  is either the endpoint name of an agent with tools, or
                  {"endpoint": "...", "kind": "model"} for a plain chat model
                  that votes from the prompt alone, for example
                  {"llama_judgement": {"endpoint": "databricks-meta-llama-3-3-70b-instruct",
                                       "kind": "model"},
                   "claude_judgement": {"endpoint": "posaidon-claude", "kind": "model"}}
                  The presets for Llama, Claude, OpenAI or both are in
                  databricks.yml.
    mode        : paper (orders go to the paper account) or human (the human
                  takes or skips each trade first)
    units       : standard trade size in units of GBP, for example 10000
    risk_app    : name of the risk service app, posaidon-risk (the account
                  equity for the limits is the risk app's own setting)
    lakebase_host, lakebase_endpoint : the Lakebase project's connection details
    timeframe   : the desk's timeframe: 5m, 15m, 1h, 4h or 1d

Requires
    %pip install psycopg[binary]
"""

# COMMAND ----------
# MAGIC %pip install -q "psycopg[binary]" --upgrade databricks-sdk

# COMMAND ----------
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd
from mlflow.deployments import get_deploy_client

import broker as brk
import lakebase
import risk_client
import rules
import timeframes

INSTRUMENT = "GBPUSD"
STRATEGY_ID = "gbpusd_ema_5_8_13"
AGENTS = {name: (v if isinstance(v, dict) else {"endpoint": v, "kind": "agent"})
          for name, v in json.loads(dbutils.widgets.get("agents")).items()}
MODE = dbutils.widgets.get("mode")
UNITS = int(dbutils.widgets.get("units"))
RISK_APP = dbutils.widgets.get("risk_app")
TIMEFRAME = timeframes.check(dbutils.widgets.get("timeframe"))
BAR = timeframes.bar_length(TIMEFRAME)
VOTER_INSTRUCTIONS = (                 # system message for plain chat models
    "You are one voting member of a GBP/USD paper-trading desk. The rule engine has "
    "proposed a candidate trade with fixed entry, stop and target. Judge only whether "
    "the indicators support it. Vote BUY or SELL only if you agree with the candidate's "
    "side, otherwise HOLD. Answer with one JSON object and nothing else.")
MIN_CONFIDENCE = Decimal("0.6")       # average confidence the desk needs to trade
HISTORY_BARS = 40                     # look-back the rule engine needs (15 + margin)
BROKER = brk.PaperBroker()
lakebase.configure_from_widgets(dbutils)


# -----------------------------------------------------------------------------
# last_closed_bar
# Works out which bar has just closed. On the daily chart the feed decides
# when the day ends, so the newest complete bar in Lakebase is used instead.
#
# Parameters
#   conn : an open psycopg connection to Lakebase (autocommit)
#   now  : the current time (UTC)
#
# Returns
#   The open time (UTC) of the most recent bar whose time has ended.
# -----------------------------------------------------------------------------
def last_closed_bar(conn, now: datetime) -> pd.Timestamp:
    if TIMEFRAME != "1d":
        return timeframes.last_closed_bar(now, TIMEFRAME)
    latest = conn.execute("SELECT max(bar_ts) FROM features_live WHERE instrument = %s",
                          (INSTRUMENT,)).fetchone()[0]
    return pd.Timestamp(latest).tz_convert("UTC")


# -----------------------------------------------------------------------------
# wait_for_bar
# Waits until the synced table features_live has the bar, because the Delta to
# Lakebase sync takes a few seconds.
#
# Parameters
#   conn    : an open psycopg connection to Lakebase (autocommit)
#   bar_ts  : the bar to wait for
#   timeout : seconds to wait before giving up
#
# Returns
#   True if the bar arrived, False after the timeout (the cycle is skipped).
# -----------------------------------------------------------------------------
def wait_for_bar(conn, bar_ts: pd.Timestamp, timeout: int = 90) -> bool:
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        found = conn.execute("SELECT 1 FROM features_live WHERE instrument = %s AND bar_ts = %s",
                             (INSTRUMENT, bar_ts.to_pydatetime())).fetchone()
        if found:
            return True
        time.sleep(3)
    return False


# -----------------------------------------------------------------------------
# load_live_strategy
# Reads the live version of the strategy from the synced table strategy_live.
#
# Parameters
#   conn : an open psycopg connection to Lakebase
#
# Returns
#   A tuple (version, params) with the parameters as a dict.
# -----------------------------------------------------------------------------
def load_live_strategy(conn):
    row = conn.execute("SELECT version, params FROM strategy_live "
                       "WHERE strategy_id = %s AND status = 'live'", (STRATEGY_ID,)).fetchone()
    if row is None:
        raise RuntimeError(f"no live version of {STRATEGY_ID}")
    return int(row[0]), json.loads(row[1])


# -----------------------------------------------------------------------------
# load_bars
# Reads the bar that has just closed and the bars before it.
#
# Parameters
#   conn   : an open psycopg connection to Lakebase
#   bar_ts : the bar that has just closed
#   n      : how many earlier bars to return
#
# Returns
#   A tuple (history, bar): history is a list of earlier bars, oldest first;
#   bar is the bar that has just closed. Each bar is a dict of its columns.
# -----------------------------------------------------------------------------
def load_bars(conn, bar_ts: pd.Timestamp, n: int):
    cur = conn.execute(
        """SELECT bar_ts, open, high, low, close, ema_5, ema_8, ema_13, atr_14,
                  adx_14, plus_di, minus_di, session_flag
           FROM features_live
           WHERE instrument = %s AND bar_ts <= %s
           ORDER BY bar_ts DESC LIMIT %s""",
        (INSTRUMENT, bar_ts.to_pydatetime(), n + 1))
    cols = [c.name for c in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()][::-1]
    return rows[:-1], rows[-1]


# -----------------------------------------------------------------------------
# open_position_row
# Reads the open trade, if there is one.
#
# Parameters
#   conn : an open psycopg connection to Lakebase
#
# Returns
#   The open position as a dict, or None.
# -----------------------------------------------------------------------------
def open_position_row(conn):
    cur = conn.execute("SELECT * FROM position WHERE status = 'open' AND instrument = %s",
                       (INSTRUMENT,))
    row = cur.fetchone()
    return dict(zip([c.name for c in cur.description], row)) if row else None


# -----------------------------------------------------------------------------
# ask_agents
# Asks every voting agent for its vote on the candidate. Each agent is a Model
# Serving endpoint that reads the rules and the market through its MCP tools.
#
# Parameters
#   candidate : the rules.Candidate to vote on
#   bar       : the bar that has just closed, with its features
#   version   : live strategy version, for the agents' context
#   as_of     : the bar's close time, ISO 8601 UTC
#
# Returns
#   A list of votes, each a dict with agent_name, model_version, vote,
#   confidence, reason and trace_id. An agent that fails or answers badly is
#   left out, which makes the desk hold.
# -----------------------------------------------------------------------------
def ask_agents(candidate, bar, version, as_of):
    client = get_deploy_client("databricks")
    question = {
        "instrument": INSTRUMENT, "timeframe": TIMEFRAME, "as_of": as_of,
        "strategy_version": version,
        "candidate": {"side": candidate.side, "entry": str(candidate.entry),
                      "stop": str(candidate.stop), "target": str(candidate.target)},
        "features": {k: float(bar[k]) for k in ("close", "ema_5", "ema_8", "ema_13",
                                                "atr_14", "adx_14", "plus_di", "minus_di")},
    }
    prompt = ("Vote on this GBP/USD candidate. Use your tools to check the live rules and the "
              "market. Reply with JSON only: {\"vote\": \"BUY|SELL|HOLD\", "
              "\"confidence\": 0.0-1.0, \"reason\": \"...\"}\n" + json.dumps(question))
    votes = []
    for agent_name, agent in AGENTS.items():
        endpoint = agent["endpoint"]
        messages = [{"role": "user", "content": prompt}]
        if agent.get("kind") == "model":            # plain chat model: no tools, no trace
            inputs = {"messages": [{"role": "system", "content": VOTER_INSTRUCTIONS}] + messages,
                      "max_tokens": 400, "temperature": 0}
        else:                                       # agent endpoint with MCP tools
            inputs = {"messages": messages, "databricks_options": {"return_trace": True}}
        try:
            resp = client.predict(endpoint=endpoint, inputs=inputs)
            reply = _parse_vote(_reply_text(resp))
            if reply["vote"] not in ("BUY", "SELL", "HOLD"):
                raise ValueError(reply["vote"])
            votes.append({
                "agent_name": agent_name,
                "model_version": endpoint,
                "vote": reply["vote"],
                "confidence": max(Decimal("0"), min(Decimal("1"), Decimal(str(reply["confidence"])))),
                "reason": str(reply.get("reason", ""))[:2000],
                "trace_id": ((resp.get("databricks_output") or {}).get("trace", {})
                             .get("info", {}).get("trace_id")) or resp.get("id"),
            })
        except Exception as exc:                      # a missing vote means HOLD
            print(f"agent {agent_name} gave no valid vote: {exc}")
    return votes


# -----------------------------------------------------------------------------
# _reply_text
# Takes the agent's text answer out of a Model Serving response, which can be
# in chat-completions or agent (messages) format.
#
# Parameters
#   resp : the response dict from client.predict()
#
# Returns
#   The text of the agent's last message.
# -----------------------------------------------------------------------------
def _reply_text(resp: dict) -> str:
    if "choices" in resp:
        content = resp["choices"][0]["message"]["content"]
    elif "messages" in resp:
        content = resp["messages"][-1]["content"]
    else:
        content = resp["output"][-1]["content"]
    if isinstance(content, list):                    # content given as parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content


# -----------------------------------------------------------------------------
# _parse_vote
# Reads the vote JSON out of a model's answer. Claude and GPT models often wrap
# JSON in ```json code marks or add a sentence around it; this takes the first
# {...} object in the text, so such a vote is not lost.
#
# Parameters
#   text : the model's answer as text
#
# Returns
#   The vote as a dict with vote, confidence and reason.
#
# Raises
#   ValueError if the text holds no JSON object.
# -----------------------------------------------------------------------------
def _parse_vote(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"no JSON in answer: {text[:200]!r}")
    return json.loads(text[start:end + 1])


# -----------------------------------------------------------------------------
# decide
# The decision desk. Trades only if every agent answered, every vote agrees
# with the candidate, and the average confidence is high enough.
#
# Parameters
#   candidate : the rules.Candidate, or None
#   votes     : the list returned by ask_agents()
#
# Returns
#   BUY, SELL or HOLD.
# -----------------------------------------------------------------------------
def decide(candidate, votes) -> str:
    if candidate is None or len(votes) < len(AGENTS):
        return "HOLD"
    if any(v["vote"] != candidate.side for v in votes):
        return "HOLD"                                 # disagreement means no trade
    average = sum(v["confidence"] for v in votes) / len(votes)
    return candidate.side if average >= MIN_CONFIDENCE else "HOLD"


# -----------------------------------------------------------------------------
# notify_human
# In human mode, sends the approved trade to the human to take or skip, for
# example as a Telegram message or a TradingView watchlist alert. The human's
# answer is recorded by human_actions.record_choice().
#
# Parameters
#   cycle_id  : the decision to act on
#   candidate : the approved rules.Candidate
#   units     : the size allowed by the risk service
#
# Returns
#   Nothing.
# -----------------------------------------------------------------------------
def notify_human(cycle_id, candidate, units) -> None:
    print(f"[to human] {cycle_id}: {candidate.side} {units} GBPUSD at {candidate.entry}, "
          f"stop {candidate.stop}, target {candidate.target}")   # replace with your channel


# =============================================================================
# The cycle
# =============================================================================
now = datetime.now(timezone.utc)

with lakebase.connect(autocommit=True) as reader:
    bar_ts = last_closed_bar(reader, now)
    if not timeframes.in_session(bar_ts, TIMEFRAME):
        dbutils.notebook.exit(f"{bar_ts} is outside the session")
    if not wait_for_bar(reader, bar_ts):
        raise TimeoutError(f"bar {bar_ts} did not reach Lakebase in time")
    version, params = load_live_strategy(reader)
    if params["timeframe"] != TIMEFRAME:
        raise RuntimeError(f"live version {version} is for {params['timeframe']} bars, "
                           f"but the desk runs on {TIMEFRAME}: promote a {TIMEFRAME} version")
    history, bar = load_bars(reader, bar_ts, HISTORY_BARS)
    position = open_position_row(reader)

is_last_bar = not timeframes.in_session(bar_ts + BAR, TIMEFRAME)
session_day = (bar_ts + BAR).tz_convert("America/New_York").date()

with lakebase.connect() as conn:
    # ---- 1. The day's row and the open trade ----------------------------------
    with conn.transaction():
        conn.execute("INSERT INTO session_day (session_date) VALUES (%s) "
                     "ON CONFLICT (session_date) DO NOTHING", (session_day,))
    risk_client.refresh(RISK_APP, session_day)     # raises if the risk service is down
    with conn.transaction():
        halted = conn.execute("SELECT halt_level FROM session_day WHERE session_date = %s",
                              (session_day,)).fetchone()[0] >= 3
        if position:
            pos = rules.Position(position["side"], position["entry_price"], position["stop_price"],
                                 position["target_price"], position["trailing_stop"])
            pos, exit_price, reason = rules.manage_position(pos, bar, params,
                                                            end_session=is_last_bar)
            if halted and exit_price is None:
                exit_price, reason = rules.d(bar["close"]), "risk_halt"
            if exit_price is not None:
                brk.close_position(conn, BROKER, position, exit_price, reason)
            else:
                conn.execute("UPDATE position SET stop_price = %s, trailing_stop = %s "
                             "WHERE position_id = %s",
                             (pos.stop, pos.trailing_stop, position["position_id"]))

    # ---- 2. Candidate and votes (no transaction open while the agents think) --
    candidate = None
    if position is None and not halted and not is_last_bar:
        candidate = rules.propose_candidate(history, bar, params)
    as_of = (bar_ts + BAR).strftime("%Y-%m-%dT%H:%M:%SZ")
    votes = ask_agents(candidate, bar, version, as_of) if candidate else []
    decision = decide(candidate, votes)

    # ---- 3. Record the decision and the votes ---------------------------------
    with conn.transaction():
        cycle_id = conn.execute(
            """INSERT INTO decision_cycle (session_date, bar_ts, instrument, strategy_id,
                   strategy_version, candidate_side, entry, stop, target, final_decision)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING cycle_id""",
            (session_day, bar_ts.to_pydatetime(), INSTRUMENT, STRATEGY_ID, version,
             candidate.side if candidate else None,
             candidate.entry if candidate else None,
             candidate.stop if candidate else None,
             candidate.target if candidate else None,
             decision)).fetchone()[0]
        for v in votes:
            conn.execute(
                """INSERT INTO agent_vote (cycle_id, agent_name, model_version, vote,
                       confidence, reason, trace_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (cycle_id, v["agent_name"], v["model_version"], v["vote"],
                 v["confidence"], v["reason"], v["trace_id"]))

    # ---- 4. Independent risk check, then route the trade -------------------------
    if decision != "HOLD":
        risk_client.check(RISK_APP, cycle_id, session_day, UNITS)
        # trust only the row the risk service wrote, never the HTTP answer alone
        row = conn.execute("SELECT approved, units_allowed FROM risk_check WHERE cycle_id = %s",
                           (cycle_id,)).fetchone()
        conn.commit()
        if row is None:
            print(f"{cycle_id}: no risk check recorded - no trade (fail closed)")
        elif row[0] and MODE == "paper":
            with conn.transaction():
                brk.open_position(conn, BROKER, cycle_id, candidate.side, int(row[1]),
                                  candidate.entry, candidate.stop, candidate.target)
                conn.execute("UPDATE session_day SET trades_count = trades_count + 1 "
                             "WHERE session_date = %s", (session_day,))
        elif row[0] and MODE == "human":
            notify_human(cycle_id, candidate, int(row[1]))

print(f"{bar_ts}: candidate={candidate.side if candidate else None} decision={decision}")
