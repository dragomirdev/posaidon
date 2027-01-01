# Posaidon – an AI trading desk on Databricks

Posaidon is an experimental, multi-agent trading desk for **GBP/USD**, built entirely on the Databricks™ platform and designed to run on the **free Databricks account (Free Edition)**. A rule engine proposes a trade, one or more AI models vote **BUY, SELL or HOLD**, a risk service has the final word, and every decision, vote and trade is recorded so it can be explained later.

![Posaidon architecture: 9 data agents, 9 voting agents and 5 Learning lab agents around the Lakehouse, Lakebase, decision service, RAG knowledge layer and AI/BI dashboard](docs/posaidon_architecture.png)

*The full architecture (Parts 2 and 6–8). An editable vector version is in [`docs/posaidon_architecture.svg`](docs/posaidon_architecture.svg).*

It is the companion code to my LinkedIn newsletter series *Building an Automated Trading System* (newsletter: **Cloud, Data & AI Architecture**):

| Part | Article |
|---|---|
| 2 | [When the AI Agents Agree, I Review at the End of the Day](https://www.linkedin.com/pulse/when-ai-agents-agree-i-review-end-day-dragomir-kovacevic-rsoce/) – code and steps: [the 9 data agents and the 9 voting agents](docs/agents_guide.md) |
| 5 | [Posaidon: Building a Trading Lakehouse on Databricks](https://www.linkedin.com/pulse/automated-trading-part-5-posaidon-building-lakehouse-kovacevic-kii2e/) |
| 6 | [Improving the AI Trading Desk: Lakebase for the Live Session, Lakehouse for History](https://www.linkedin.com/pulse/improving-ai-trading-desk-lakebase-live-session-dragomir-kovacevic-kw7ce/) – code: [1 of 2](https://www.linkedin.com/pulse/posaidon-part-6-implementation-1-2-tables-features-rules-kovacevic-kkhge/), [2 of 2](https://www.linkedin.com/pulse/posaidon-part-6-implementation-2-risk-decisions-models-kovacevic-nwcxe/) |
| 7 | [Giving Posaidon a Memory: RAG for the AI Trading Desk](https://www.linkedin.com/pulse/giving-posaidon-memory-rag-ai-trading-desk-dragomir-kovacevic-5m1ze/) |
| 8 | [Watching Posaidon: the AI Trading Desk Dashboard](https://www.linkedin.com/pulse/watching-posaidon-ai-trading-desk-dashboard-dragomir-kovacevic-owace/) |
| 9 | [Ask Posaidon: Teaching an AI Trading Desk What Its Own Numbers Mean](https://www.linkedin.com/pulse/ask-posaidon-teaching-ai-trading-desk-what-its-own-mean-kovacevic-zcnce/) – code and steps: [the ontology and Ask Posaidon](ontology/README.md) |
| 10 | [The Morning Report I Didn't Have to Code](https://www.linkedin.com/pulse/part-10-morning-report-i-didnt-have-code-dragomir-kovacevic-ulwze/) – code and steps: [the daily voting report](voting-report/README.md) |
| 11 | [Who Watches the Trading Desk?](https://www.linkedin.com/pulse/part-11-who-watches-trading-desk-dragomir-kovacevic-wctpe/) – code and steps: [Lakewatch](lakewatch/README.md) |
| 12 | [A TOGAF® Picture for a Team of 1](https://www.linkedin.com/pulse/part-12-togaf-picture-team-1-dragomir-kovacevic-ygawe/) – the files: [architecture](architecture/README.md) |

> ⚠️ **For demonstration only.** Posaidon is an educational experiment on a paper account. Nothing in this repository is financial advice, investment advice or a recommendation to buy or sell anything. I am not a financial adviser, and I take no responsibility in any shape or form for any decision, trade, investment or loss made by anyone on the basis of this code. Trading foreign exchange carries a high level of risk and you can lose more than you put in. Run it in **paper mode** only, and speak to a qualified adviser before you risk real money.

---

## Contents

**New: [the 9 data agents and the 9 voting agents, where to go and what to do](docs/agents_guide.md).** They run on their own schedule, separately from the decision cycle described below.

**New: [Ask Posaidon](ontology/README.md) (Part 9).** Ask the desk questions in plain English, such as "What was the best algorithm?". The page shows how to set it up and [how to open it](ontology/README.md#open-ask-posaidon).

**New: [the daily voting report](voting-report/README.md) (Part 10).** A Lakeflow Designer flow that emails you each morning what the voting desk did the day before.

**New: [Lakewatch](lakewatch/README.md) (Part 11).** 3 rules that raise an alert when a trade skips the vote, a voting weight is changed by hand, or the hourly voting job goes quiet.

**New: [the architecture folder](architecture/README.md) (Part 12).** The TOGAF® picture of the whole system: principles, requirements, building blocks, roadmap, decisions and risks. Start with [what can be added next](architecture/evolution.md).

![Data flow in 10 steps: 9 data agents collect facts into Bronze, code cleans them into Silver and Gold, Lakebase and RAG serve them, 4 strategies propose trades, 9 separate AI agents vote, the trade is made on paper, and 5 Learning lab agents learn from the result](docs/data_flow_diagram.png)

*How information flows through 3 separate teams of agents: 9 data agents collect, 9 voting agents vote, and 5 Learning lab agents draft improvements. An editable vector version is in [`docs/data_flow_diagram.svg`](docs/data_flow_diagram.svg).*

1. [How it works](#1-how-it-works) — including [one decision, step by step](#11-one-decision-step-by-step), [the independent risk service](#12-the-independent-risk-service) and [the nightly copy to Delta](#13-after-2200-the-register-is-copied-to-delta)
2. [Repository layout](#2-repository-layout)
3. [What you need](#3-what-you-need)
4. [The one configuration file: `databricks.yml`](#4-the-one-configuration-file-databricksyml)
5. [Secrets](#5-secrets)
6. [Installation, step by step](#6-installation-step-by-step)
7. [Choosing the AI voters: Llama, Claude, OpenAI](#7-choosing-the-ai-voters-llama-claude-openai)
8. [Changing the chart timeframe](#8-changing-the-chart-timeframe)
9. [Market data: Yahoo Finance or your own feed](#9-market-data-yahoo-finance-or-your-own-feed)
10. [The RAG layer (Part 7)](#10-the-rag-layer-part-7)
11. [The dashboard and the replay (Part 8)](#11-the-dashboard-and-the-replay-part-8)
12. [Running on the free Databricks account](#12-running-on-the-free-databricks-account)
13. [Daily operation](#13-daily-operation)
14. [Troubleshooting](#14-troubleshooting)
15. [Disclaimer and trademarks](#15-disclaimer-and-trademarks)

---

## 1. How it works

The full architecture is in [the diagram at the top of this page](#posaidon--an-ai-trading-desk-on-databricks). Three separate teams of agents work in it:

- **Team A, 9 data agents**, collect the data. They follow fixed rules and use no AI model.
- **Team B, 9 voting agents**, are AI agents. There is one for each of the same 9 topics, and each votes on every trade the voting desk proposes.
- **Team C, 5 Learning lab agents**, improve the rules every weeknight. Four use an AI model, and the Backtester follows fixed rules.

The diagram uses the desk names from Part 2 of the series:

| Desk in the diagram | What it is in this repository |
|---|---|
| **Intelligence desk** | The 9 data agents in [`intelligence-desk/`](intelligence-desk), whose facts are cleaned into Silver and Gold before anyone votes on them. The desk below also has its own collectors: `10_bars_ingest.py` for prices and `src/rag/02_collect.py` for documents |
| **Strategy desk** | The rule engine, `src/desk/rules.py` |
| **Decision desk** | Combines the AI votes in `src/desk/30_decision_cycle.py` |
| **Risk layer** | The [independent risk service](#12-the-independent-risk-service), the app `posaidon-risk` |
| **Execution desk** | The broker API, in paper mode, `src/desk/broker.py` |

The [voting desk](voting-desk) from Part 2 is the separate band below the decision service. It has its own strategies and its own vote. Its agents read cleaned Gold facts and search the RAG passages, never Bronze. It can take an approved trade through the same loss limits to the same paper broker and Lakebase register. Its risk check runs **inside its own jobs, not in the `posaidon-risk` app**, so it is less independent than the one described in 1.2. See [Paper trades](voting-desk/README.md#paper-trades), and don't run it at the same time as `posaidon-desk-cycle`.

This is the voting desk's app after someone asked it about a long trade:

<img src="docs/voting_desk_app.png" width="720" alt="Voting desk app after Ask about a long trade: NO TRADE, score -0.55 where +0.35 is needed, agreement 6% where 60% is needed, then the Challenger's case and the first agent's vote">

*30 December 2026: the 9 AI agents turned this long GBP/USD trade down, with a score of -0.55 (+0.35 needed) and 6% agreement (60% needed). It was asked about by hand,
not signalled by a strategy. The picture shows the first of the 9 votes. [How to read the answer](voting-desk/README.md#example-asking-about-a-long-trade) and
[how to ask the desk yourself](docs/agents_guide.md#step-5-ask-the-9-ai-agents-for-a-vote). An example, not trading advice.*

- **Lakehouse (Delta Lake + Unity Catalog)**, catalog `posaidon`: market data, features, strategy versions, history and research.
- **Lakebase (managed PostgreSQL)**, schema `trading_live`: the live session — decisions, votes, risk checks, orders and positions. The register is append-only, enforced by database triggers.
- **Strategy rules are versioned configuration**: YAML files in Git → `config.strategy_config` → a version moves from `draft` to `backtested` to `live`, and only a human promotes it.
- **AI voters** are Model Serving endpoints. By default one voter, **Meta Llama 3.3 70B Instruct** (free, Databricks-hosted). Claude and OpenAI can be added with one setting.
- **RAG layer** (Part 7): central-bank statements, economic data and the desk's own decision history, searchable through Databricks AI Search, always filtered to what was known at decision time (no look-ahead).
- **Dashboard** (Part 8): one Databricks AI/BI dashboard with three pages — Desk, Agents, Research.


### 1.1 One decision, step by step

Every bar of the chosen timeframe (once an hour by default, between 14:30 and 22:00 UK), the job `posaidon-desk-cycle` runs the four steps of the **decision service** at the bottom of the diagram, below RAG serving.

#### Step 1 — the Strategy desk: a rule engine (plain code, no AI)

The rule engine (`src/desk/rules.py`, called from `30_decision_cycle.py`) reads two synced tables from Lakebase with an ordinary **SQL query** — this is the arrow labelled *SQL read*:

| Lakebase table | Copied from (Delta) | What the rule engine takes from it |
|---|---|---|
| `strategy_live` | `config.strategy_config` | The parameters of the version with status `live` (the `params` JSON) |
| `features_live` | `gold.features_<tf>` | The latest closed bars with EMA 5/8/13, ATR 14 and ADX 14 |

From these it decides whether there is a **candidate trade**: EMA 5 above EMA 8 above EMA 13 gives a BUY candidate, the reverse a SELL; no candidate outside the session or on a breakout bar. For a candidate it works out the entry, stop and target **from the strategy version, not from fixed code**:

| Setting in `strategies/*.yaml` | Meaning | Version 4 (1-hour bars) |
|---|---|---|
| `atr_period` | ATR (Average True Range) = the average size of the last *n* bars, a measure of how much GBP/USD is moving | 14 |
| `stop_loss_atr_multiple` | Stop-loss distance = multiple × ATR. With ATR at 12 pips the stop is 30 pips away; in a calmer market with ATR at 8 it is 20 pips. The stop widens when the market is volatile and tightens when it is quiet. | 2.5 |
| `take_profit_pips` | Fixed profit target from the entry | 35 |
| `trailing.activation_pips` / `distance_pips` | Once the trade is this far in profit, the stop follows the price at this distance | 20 / 10 |
| `breakout_avoidance_candles` | No entry on a bar that closes beyond the range of the previous *n* bars | 15 |
| `live_session` | Trading window, in New York time | 09:30–17:00 (14:30–22:00 UK) |

So "2.5 × ATR" in the diagram is version 4's setting. Promote a new version with a different multiple and the rule engine uses it from the next bar, with no code change.

#### Step 2 — the AI voters, and where their information comes from

If there is a candidate, every voter in the `agents` setting is asked: *"Here is the candidate, here are the indicators — BUY, SELL or HOLD?"* There are two kinds of voter, and they get their information differently:

| | `"kind": "model"` — a plain chat model **(default)** | An **agent** endpoint (your own, with tools) |
|---|---|---|
| Example | `databricks-meta-llama-3-3-70b-instruct`, `posaidon-claude`, `posaidon-gpt` | An agent you build on Llama, Claude or GPT and deploy as a serving endpoint |
| What it gets | Everything in the **prompt**: the candidate (side, entry, stop, target) and the indicator values from `features_live` | The prompt, **plus** tools it can call itself through MCP |
| Lakebase MCP tools | No | Yes (see below) |
| RAG context | No | Yes (see below) |
| Set in `databricks.yml` | `{"llama_judgement": {"endpoint": "…", "kind": "model"}}` | `{"my_agent": "my-agent-endpoint"}` (a plain string) |

The two incoming arrows on step 2 in the diagram are for **agent** voters. MCP (Model Context Protocol) is simply the standard way an agent calls tools; Posaidon has four MCP servers, and one agent can be connected to all of them at once:

| MCP server | Tools | Reads from | Arrow in the diagram |
|---|---|---|---|
| Managed Unity Catalog functions, schema `posaidon.config` | `get_live_strategy()` | Delta (`config.strategy_config`) | *MCP tools* |
| Managed Unity Catalog functions, schema `posaidon.gold` | `get_latest_features()` | Delta (`gold.features_<tf>`) | *MCP tools* |
| Desk app `posaidon-desk-mcp` | `get_open_position()`, `get_risk_status()` | Lakebase (live register) | *MCP tools* |
| RAG app `posaidon-rag-mcp` | `search_market_context(query, as_of)`, `get_upcoming_events(as_of)` | AI Search index + Lakebase event cache | *RAG context (as_of)* |

What happens inside one vote of an agent voter:

1. The decision cycle sends the agent the candidate, the indicators and the **decision time `as_of`** (the close of the bar).
2. The agent decides which tools it needs. Typically it checks the open position and today's loss level (desk app), and asks the RAG app for context: *"What did the Bank of England say about rates?"* with `as_of` set to the decision time.
3. The RAG app returns only passages **published at or before `as_of`**, each with a `chunk_id`, and upcoming releases from the event cache that `posaidon-rag-prefetch` filled at 14:25 UK. The agent never sees news from after the bar — the same rule that makes backtests honest.
4. The agent answers in JSON: `vote`, `confidence`, `reason` and `evidence_ids` (the chunk IDs it relied on).
5. The vote is written to `agent_vote` in Lakebase with the MLflow trace ID, so every tool call and every passage behind a vote can be looked up later. `agents/vote_writer.py` (Part 7) adds two checks for agent voters: chunk IDs the agent did not actually retrieve are dropped as invented, and a vote without any valid citation has its confidence lowered to at most 0.3.

To create an agent voter: build an agent in the Databricks workspace (for example with the Mosaic AI Agent Framework or Agent Bricks) on the model you want, add the MCP servers — `https://<workspace>/api/2.0/mcp/functions/posaidon/config/get_live_strategy`, `https://<workspace>/api/2.0/mcp/functions/posaidon/gold/get_latest_features`, and the two apps' URLs followed by `/mcp` (a workspace admin may first need to switch on *Managed MCP Servers* on the workspace **Previews** page; the URLs are listed under **Agents → MCP Servers**) — give it the instructions from `agents/vote_writer.py`, deploy it as a serving endpoint, and put its name in `agents`.

> **Current status of the code.** The default plain-model voters are fully wired and are what the replay and the dashboard screenshots use. For agent voters, `30_decision_cycle.py` already sends the question, asks for the MLflow trace and records the vote; the citation checks in `agents/vote_writer.py` are provided as a separate module and still need to be called from the decision cycle. Treat agent voters as the next step to build and test on your workspace.

#### Steps 3 and 4 — decision desk and record

- **Decision desk:** trades only if every voter answered, every vote agrees with the candidate's side, and the average confidence is at least 0.6. One HOLD or one opposite vote means no trade.
- **Risk layer (independent risk service):** checks today's loss against the 1%, 2% and 3% limits and can veto any trade — see [1.2](#12-the-independent-risk-service) for how it works and why the desk cannot get round it.
- **Record:** the decision, every vote, the risk check, the paper order and the position are written to the Lakebase register (append-only). After 22:00 they are copied to `history.*` in Delta, where the dashboard and the research jobs read them.

### 1.2 The independent risk service

The risk service is **not a person and not an AI**. It is a small piece of plain code, the desk's safety brake, and it runs as its **own Databricks App, `posaidon-risk`** (folder `app_risk/`).

**What it does.** It works out today's result — trades closed today plus all open trades, including any held overnight, valued at the latest close from `features_live` — as a percentage of the account equity, and applies three fixed limits:

| Today's loss | Level | Effect |
|---|---|---|
| 1% | 1 | Trading continues at **half size** |
| 2% | 2 | **No new trades** for the rest of the day — the trade is vetoed |
| 3% | 3 | **Open trades are closed** and the session is halted |

Levels only go up during a day: if the loss recovers from 2.1% to 1.5%, the desk stays stopped until the next day.

**How the decision cycle uses it**

1. At the start of every cycle the desk calls `POST /refresh` on the risk app. The risk service recalculates the day's result and raises the halt level if a limit is reached. If the risk app cannot be reached, the cycle stops.
2. The desk manages the open trade. If the halt level is 3, it closes the trade (exit reason `risk_halt`).
3. When the desk decides BUY or SELL, it first commits the decision and the votes, then calls `POST /check` with only the decision ID and the size it wants.
4. The risk service writes its verdict — approved or vetoed, the level, the reason and the size allowed — to `risk_check` in Lakebase.
5. The desk reads that row back and trades **only if the risk service's row says approved**, at the size in that row. If there is no row (the app was down, timed out or failed), the desk does not trade. This is called *failing closed*.

**What makes it independent**

| Protection | How |
|---|---|
| Not an AI | Plain code. The agents cannot argue with it, and it does not read their reasons. |
| Limits outside the strategy | The limits are written only in `app_risk/risk_service.py`. The strategy register rejects any YAML file that tries to set loss limits, so no strategy version — whether you write it or an agent drafts it — can loosen them. |
| Own process | A separate app. A fault in the decision cycle cannot skip the check, because the desk cannot trade without the risk service's row. |
| Own identity | The app runs as its own service principal, which is the only member of the Lakebase role `posaidon_risk`. |
| Only writer of risk decisions | Once you have run it, `src/desk/02b_lakebase_roles.sql` grants INSERT on `risk_check` and UPDATE on the day's result, halt level and status in `session_day` to `posaidon_risk` only. Database triggers enforce the same rule even for an identity with full table privileges, and stop the halt level from ever going down. |
| Its own inputs | The account equity for the limits is the app's own setting (`RISK_EQUITY_USD` in `app_risk/app.yaml`), and it reads positions and prices from Lakebase itself. The desk sends only a decision ID and a size. |
| Last word | Even when every voter agrees with the rule engine, a veto means no trade (the red *veto* arrow in the diagram). |

The agents can see the risk status read-only through the desk app's `get_risk_status()` tool, so they know how close the day is to a limit, but they cannot change it.

> **One caveat.** The triggers check membership of `posaidon_risk`. A Postgres *superuser* counts as a member of every role, so run the desk jobs as an ordinary identity (yourself or a service principal), never as a superuser, and never grant `posaidon_risk` to the identity that runs the decision cycle.

> **The voting desk is an exception.** Its jobs write its own rows to `risk_check` with the same limits. Once `02b_lakebase_roles.sql` has been run, the database refuses those rows and the voting desk opens no paper trades.

### 1.3 After 22:00: the register is copied to Delta

"Register copied to Delta" is a nightly copy job. It takes the day's trading log out of Lakebase and saves it into the Lakehouse's permanent Delta tables.

**The register** is the set of operational tables in Lakebase. During the live session, 14:30–22:00 UK, the decision service writes every step into them:

| Table | What it holds |
|---|---|
| `decision_cycle` | one row per decision |
| `agent_vote` | each agent's vote, confidence and reason |
| `risk_check` | approved or vetoed, and why |
| `human_action` | whether you took or skipped the trade |
| `broker_order`, `fill` | orders and fills on the paper account |
| `position`, `session_day` | open trades and the day's P&L |

It is called a register because it is append-only: database triggers stop anyone editing or deleting rows, so it is a reliable record of what happened.

**Copied to Delta** means the job [`src/desk/40_copy_register.py`](src/desk/40_copy_register.py). It runs after 22:00 UK on trading days, reads that day's rows from each of those Lakebase tables, adds a `trade_date` column, and merges them into matching Delta tables in the Lakehouse: `posaidon.history.decision_cycle`, `posaidon.history.agent_vote`, and so on. Because it merges on each table's key, running it twice for the same day changes nothing.

**Why the copy is needed:** the two stores do different jobs.

- **Lakebase** is fast and transactional. It is built for the live session, where every bar needs quick reads and safe writes.
- **The Lakehouse** keeps the long history. The overnight learning lab backtests on it, the AI/BI dashboard reads it, and the nightly RAG job turns it into memory. None of those read Lakebase.

The copy is nightly rather than continuous because the register is small, at most a few hundred rows a day. Nothing needs it before the overnight jobs, so one batch after the close is simpler and cheaper on the free account.

The copy does not delete anything from Lakebase. The day's rows stay there as well, so it is a copy, not a move.

**What the Learning lab does with it.** As soon as the copy is finished, the same nightly job (22:20 UK) runs `src/desk/41_decision_outcome.sql`. It compares each recent decision with what the price did 1 hour and 4 hours later, and saves the score in `research.decision_outcome`. Moves that are not known yet are filled in on a later night. The job loads the latest prices first, so this works even while `posaidon-desk-cycle` is paused.

**The voting desk is scored too.** Its register holds only approved trades, so the last step, `src/desk/42_voting_desk_outcomes.py`, copies every decision and the agents' final votes from the `voting_desk` tables, including trades the agents turned down. It measures from the last 5-minute close before the decision. These scores say whether the price went the agents' way, not what the trade earned: they ignore its stop, target and trailing stop. Without a voting desk the step does nothing.

**Then the lab learns from the scores, a little each night.** `src/desk/43_adjust_weights.py` gives voting desk agents that were right more often slightly more voting weight, and the others slightly less: at most 0.05 a day, and always between 0.5 and 1.5. It never changes a strategy's rules or a risk limit. [How it works](voting-desk/README.md#the-learning-lab-adjusts-the-weights).

**Last, the 5 Learning lab agents from Part 2 run** (`src/desk/44_learning_lab.py`). The Post-Trade Analyst writes a lesson, the Algorithm Improver suggests one changed number, the Strategy Scout describes one new strategy, the Backtester tests both, and the Reporter writes the day's summary. Their suggestions are drafts for the voting desk's strategies. One trades on paper only after you approve it in the notebook `voting-desk/approve_draft`. [The 5 agents and how a draft is judged](voting-desk/README.md#the-5-learning-lab-agents).

The lab also runs the backtests in `src/desk/50_backtest.py`, which read the Gold features and not the register. You start those yourself, because they have no schedule.

**What happens next, overnight.** The RAG nightly job ([`src/rag/02b_decision_memory.sql`](src/rag/02b_decision_memory.sql)) takes yesterday's rows from `history.decision_cycle`, joins them with `research.decision_outcome`, and writes one short document per decision into `bronze.documents_raw`: what the decision was, how the price moved after 1 hour and 4 hours, and how many agents were right. These follow the normal path (silver → `gold.rag_chunks` → Delta Sync → AI Search index) and become the agents' memory. Two points:

- RAG gets a summary, not everything. Individual votes, risk checks and orders stay in `history.*`.
- The memories are delayed on purpose. Each is dated 4 hours after its bar and only appears the next day, so an agent can never "remember" an outcome it could not have known at decision time.

In the diagram this is the dashed teal arrow from Lakebase up to *Decision history*, and the short dashed cyan arrow from *Decision history* into Bronze `documents_raw`.

---

## 2. Repository layout

```
posaidon/
  databricks.yml                 # THE configuration file: all settings, jobs, apps, dashboard
  strategies/
    gbpusd_ema_5_8_13.yaml       # version 3, 5-minute bars
    gbpusd_ema_5_8_13_v4_1h.yaml # version 4, 1-hour bars (start here on the free account)
  src/desk/                      # Parts 6 and 8: the trading desk
    00_check_network.py          # can the workspace reach your data feed?
    01_lakehouse_tables.sql      # Delta schemas and tables in catalog posaidon
    02_lakebase_tables.sql       # operational tables in Lakebase (schema trading_live)
    02b_lakebase_roles.sql       # roles: only the risk service may write risk decisions
    03_synced_tables.py          # strategy_live and features_live synced tables (run once)
    04_uc_tools.sql              # Unity Catalog functions get_live_strategy, get_latest_features
    05_switch_timeframe.py       # move the desk to another chart timeframe
    06_model_endpoints.py        # optional: Claude and OpenAI serving endpoints
    09_morning_start.py          # starts the apps before the session
    10_bars_ingest.py            # feed -> bronze -> silver (Yahoo Finance by default)
    11_features.py               # silver -> gold.features_<timeframe>
    12_sync_tables.py            # refresh a synced table in Lakebase
    20_register_strategy.py      # YAML in Git -> config.strategy_config
    21_promote_strategy.py       # backtested -> live (human only)
    30_decision_cycle.py         # one decision per bar: rules, votes, risk, paper order
    40_copy_register.py          # Lakebase register -> Delta history, every evening
    41_decision_outcome.sql      # what the market did 1 and 4 hours after each decision
    42_voting_desk_outcomes.py   # the same for the voting desk: copies its decisions and votes, then scores them
    50_backtest.py               # replays a strategy version over history (MLflow)
    60_replay_agents.py          # demo data: replays 30 days of bars through the voters
    broker.py, human_actions.py, indicators.py, lakebase.py,
    risk_client.py, rules.py, timeframes.py    # shared modules (risk_client calls the risk app)
  src/dashboards/
    posaidon_desk.lvdash.json    # the AI/BI dashboard (generated)
  tools/
    build_dashboard.py           # regenerates the dashboard JSON
  app_risk/                      # Databricks App posaidon-risk: the independent risk service
    app.py, risk_service.py, lakebase.py, app.yaml, requirements.txt
  app_desk/                      # Databricks App: MCP server for the live register
    app.py, app.yaml, lakebase.py, requirements.txt
  src/rag/                       # Part 7: the RAG layer
    01_tables.sql                # Delta tables for documents and chunks
    01b_lakebase_rag.sql         # Lakebase changes (event cache, evidence_ids)
    02_collect.py                # BoE / Fed / FRED -> bronze.documents_raw
    02b_decision_memory.sql      # yesterday's decisions -> searchable memory
    02c_agent_memory.py          # the voting desk agents' scored votes -> their own past cases
    03_prepare.py                # clean, chunk, sync the index
    04_create_index.py           # AI Search endpoint and index (run once)
    05_prefetch_events.py        # event context cache before the session
    06_evaluate.py               # recall, leak test, groundedness
    07_grants_rag_app.sql        # permissions for the RAG app's service principal
    eval_questions.json          # golden test set
  app_rag/                       # Databricks App: MCP server with the RAG tools
    app.py, retrieval.py, app.yaml, requirements.txt
  agents/
    vote_writer.py               # votes that cite their evidence (Part 7)
  intelligence-desk/             # Part 2: 9 data agents that fill Bronze, and the cleaning step to Silver, Gold and Lakebase
  voting-desk/                   # Part 2: 9 AI agents that vote on a trade, 4 strategies that propose one (advice only)
  ontology/                      # Unity Catalog metric views, pages and the Genie Agent "Ask Posaidon"
  voting-report/                 # the daily voting report: a Lakeflow Designer flow, block by block, and the same in SQL
  architecture/                  # Part 12: the TOGAF® picture, with principles, requirements, roadmap, decisions and risks
  docs/
    agents_guide.md              # where to go and what to do for those two
    posaidon_architecture.png    # the architecture diagram used in this README (and .svg)
    data_flow_diagram.png        # how information flows through the two sets of agents (and .svg)
```

---

## 3. What you need

| Item | Notes |
|---|---|
| A Databricks account | The free **Databricks Free Edition** is enough for personal research and paper trading. |
| The Databricks CLI | Version 0.250 or newer: `brew install databricks/tap/databricks` (macOS) or see the Databricks docs. |
| Git and Python 3.11+ | Python only for `tools/build_dashboard.py`; everything else runs in Databricks. |
| An IDE (optional) | I use PyCharm™ with the Databricks plugin; any editor works. |
| API keys (optional) | Anthropic and/or OpenAI, only if you want Claude or GPT to vote. A FRED API key for the RAG layer. |

Log the CLI in to your workspace once:

```bash
databricks auth login --host https://<your-workspace>.cloud.databricks.com
databricks current-user me        # checks the login
```

---

## 4. The one configuration file: `databricks.yml`

Every setting you are expected to change is a **bundle variable** at the top of `databricks.yml`. Change the `default:` value, or pass it on the command line (`databricks bundle deploy --var="timeframe=4h"`), then deploy again.

| Variable | Default | What it does |
|---|---|---|
| `timeframe` | `1h` | Chart timeframe: `5m`, `15m`, `1h`, `4h` or `1d`. Change together with `desk_schedule` (section 8). |
| `desk_schedule` | `30 0 9-17 ? * MON-FRI` | Quartz schedule of the desk job for that timeframe. |
| `desk_schedule_tz` | `America/New_York` | Time zone of the schedule (keeps 14:30–22:00 UK through clock changes). |
| `data_source` | `yahoo` | `yahoo` = free delayed Yahoo Finance data (demo); `custom` = your own feed in `_fetch_custom()`. |
| `warehouse_id` | – (required) | Your SQL warehouse ID. The free account has one 2X-Small warehouse: **SQL Warehouses → your warehouse → Overview → ID**. |
| `lakebase_catalog` | – (required) | The Unity Catalog catalog you registered for the Lakebase database. |
| `lakebase_branch` | – (required) | `projects/<project-id>/branches/<branch-id>` from the Lakebase project. |
| `lakebase_host` | – (required) | Host from the Lakebase project's **Connect** dialog. |
| `lakebase_endpoint` | – (required) | `projects/<project-id>/branches/<branch-id>/endpoints/<endpoint-id>`. |
| `postgres_database` | `databricks_postgres` | The Lakebase Postgres database. |
| `agents` | Llama only | **Which AI models vote** (JSON). See section 7. |
| `model_providers` | `claude` | External models to create: `claude`, `openai` or `claude,openai`. |
| `claude_model` | `claude-sonnet-4-5` | Anthropic model ID for the `posaidon-claude` endpoint. Check Anthropic's current model list. |
| `openai_model` | `gpt-5` | OpenAI model ID for the `posaidon-gpt` endpoint. Check OpenAI's current model list. |
| `judge_endpoint` | Llama endpoint | Model used as the groundedness judge in the RAG evaluation. |
| `apps` | `posaidon-desk-mcp,posaidon-rag-mcp` | Apps the morning job starts (free-account apps stop after 24 hours). |

Two more places hold settings that a bundle variable cannot reach:

| File | Setting |
|---|---|
| `app_desk/app.yaml` | `LAKEBASE_HOST`, `LAKEBASE_ENDPOINT`, `LAKEBASE_DATABASE` — copy them from the Lakebase **Connect** dialog. |
| `app_risk/app.yaml` | The same three Lakebase values, plus `RISK_EQUITY_USD`: the account equity the 1% / 2% / 3% limits are measured against (default 1000). Only the risk service has this setting. |
| `strategies/*.yaml` | The trading rules themselves (EMAs, stop, target, trailing stop, session, spread). A change becomes a **new version**: increase `version`, register, backtest, then promote. |

Tip: keep your own values out of Git by putting them in a target instead of the defaults:

```yaml
targets:
  dev:
    default: true
    variables:
      warehouse_id: 1234567890abcdef
      lakebase_catalog: posaidon_lakebase
      # ...
```

---

## 5. Secrets

Secrets live in one Databricks secret scope called `posaidon`. Create it once:

```bash
databricks secrets create-scope posaidon
```

| Secret | Needed for | Command |
|---|---|---|
| `anthropic_api_key` | Claude as a voter (optional) | `databricks secrets put-secret posaidon anthropic_api_key` |
| `openai_api_key` | OpenAI GPT as a voter (optional) | `databricks secrets put-secret posaidon openai_api_key` |
| `fred_api_key` | RAG: US economic data from FRED (free key at fred.stlouisfed.org) | `databricks secrets put-secret posaidon fred_api_key` |
| `lakebase_dsn` | RAG: event prefetch into Lakebase | `databricks secrets put-secret posaidon lakebase_dsn` (a PostgreSQL connection string) |

Keys are never written in code: the serving endpoints read them as `{{secrets/posaidon/<name>}}`.

---

## 6. Installation, step by step

Do the steps in this order. Each step is small, and each one tells you whether the next can work.

### Step 1 — Get the code and set your values

```bash
git clone https://github.com/dragomirdev/posaidon.git
cd posaidon
```

Open `databricks.yml` and fill in `warehouse_id` (the Lakebase values come in step 4).

### Step 2 — Deploy the bundle and check the network

```bash
databricks bundle validate
databricks bundle deploy          # creates the jobs, the two apps and the dashboard
databricks bundle run network_check
```

The free account can only reach a limited set of trusted internet addresses. `posaidon-network-check` tells you at once whether your data feed is reachable. Yahoo Finance worked in my free workspace in December 2026. If your feed is blocked, stop here.

### Step 3 — Create the Delta tables

Run `src/desk/01_lakehouse_tables.sql` in the SQL editor (or attach it to the SQL warehouse). It creates catalog `posaidon` with the schemas `bronze`, `silver`, `gold`, `config`, `history` and `research`.

> On the free account you may need to create the catalog in **Catalog → +** first if `CREATE CATALOG` is not allowed for your user.

### Step 4 — Create Lakebase and its tables

1. **Compute → Lakebase → Create project** (the free account allows one project with scale-to-zero).
2. Open the project's **Connect** dialog and note the host, the branch and the endpoint name.
3. Register the project's database as a catalog in Unity Catalog (**Catalog → + → Create catalog → Lakebase**); note its name.
4. Put the values into `databricks.yml` (`lakebase_*`), `app_desk/app.yaml` and `app_risk/app.yaml`.
5. Run `src/desk/02_lakebase_tables.sql`, then `src/desk/02b_lakebase_roles.sql`, in the Lakebase SQL editor (schema `trading_live`).

### Step 5 — Synced tables and Unity Catalog tools

Run once, in this order:

1. `src/desk/03_synced_tables.py` (notebook) — creates `strategy_live` and `features_live` in Lakebase.
2. `src/desk/04_uc_tools.sql` (SQL editor) — creates `get_live_strategy()` and `get_latest_features()`.

### Step 6 — Deploy again, separate the risk service, set the timeframe

```bash
databricks bundle deploy
databricks bundle run switch_timeframe
```

The deploy creates the three apps, including `posaidon-risk`. Now give each identity its Lakebase role, using the template at the end of `src/desk/02b_lakebase_roles.sql`:

1. Open each app's page (**Compute → Apps**) and note its service principal's application ID.
2. In the Lakebase project, add a Postgres role for each of them (**Roles → Add role**).
3. Run the `GRANT` lines: `posaidon_risk` to the risk app only, `posaidon_desk` to the identity that runs `posaidon-desk-cycle`, `posaidon_reader` to the two MCP apps and the nightly job.

The default is 1-hour bars with Yahoo Finance data, the lightest setting for the free account.

### Step 7 — Register, backtest and promote a strategy

```bash
databricks bundle run strategy_register              # YAML -> config.strategy_config (draft)
databricks bundle run strategy_backtest              # version 4 on 1-hour bars, 400 days
```

Look at the backtest in MLflow (**Experiments**) and on the dashboard's Research page. Only if you are satisfied, promote it yourself — this job is restricted to you on purpose:

```bash
databricks bundle run strategy_promote --params version=4,approver=<your-name>
```

### Step 8 — Choose the AI voters

Keep the Llama default, or add Claude and/or OpenAI as described in section 7.

### Step 9 — Connect the agents' tools (MCP)

Only needed for **agent** voters. The default plain-model voters get everything in the prompt and need no tools. To use tools and RAG, build an agent connected to the four MCP servers and use its endpoint as a voter — see [1.1, Step 2](#step-2--the-ai-voters-and-where-their-information-comes-from).

### Step 10 — Run the desk in paper mode

The job `posaidon-desk-cycle` now runs on its schedule (once per bar between 09:30 and 17:00 New York, which is 14:30–22:00 UK). It is in `paper` mode: orders are recorded, never sent. Let it run for several sessions and compare `research.backtest_trade` with `history.position` before you change anything.

### Step 11 — Optional: the RAG layer and the dashboard

See sections 10 and 11.

---

## 7. Choosing the AI voters: Llama, Claude, OpenAI

The setting `agents` in `databricks.yml` decides **who votes**. Every voter gets the same question with the same market context and answers BUY, SELL or HOLD with a confidence and a one-line reason. The desk trades only when **every** voter agrees with the rule engine's candidate and the average confidence is at least 0.6; one HOLD or one opposite vote means no trade, and the risk service still has the final word.

**Default — Llama only (free, Databricks-hosted):**

```yaml
agents:
  default: '{"llama_judgement": {"endpoint": "databricks-meta-llama-3-3-70b-instruct", "kind": "model"}}'
```

**Three parties — Llama, Claude and OpenAI:**

1. Store your keys: `anthropic_api_key` and `openai_api_key` in scope `posaidon` (section 5).
2. Set `model_providers` to `claude,openai` (optionally change `claude_model` / `openai_model`).
3. Deploy, then create the endpoints once:
   ```bash
   databricks bundle deploy
   databricks bundle run model_endpoints     # creates posaidon-claude and posaidon-gpt and tests each
   ```
4. Set `agents` and deploy again:
   ```yaml
   agents:
     default: >-
       {"llama_judgement":  {"endpoint": "databricks-meta-llama-3-3-70b-instruct", "kind": "model"},
        "claude_judgement": {"endpoint": "posaidon-claude", "kind": "model"},
        "gpt_judgement":    {"endpoint": "posaidon-gpt",    "kind": "model"}}
   ```

Other presets:

| Voters | `agents` value |
|---|---|
| Claude only | `{"claude_judgement": {"endpoint": "posaidon-claude", "kind": "model"}}` |
| OpenAI only | `{"gpt_judgement": {"endpoint": "posaidon-gpt", "kind": "model"}}` |
| Claude + OpenAI | `{"claude_judgement": {"endpoint": "posaidon-claude", "kind": "model"}, "gpt_judgement": {"endpoint": "posaidon-gpt", "kind": "model"}}` |
| Your own agent with tools | `{"my_agent": "my-agent-endpoint-name"}` (a plain string = an agent endpoint) |

| | Llama (default) | Claude | OpenAI GPT |
|---|---|---|---|
| Served by | Databricks Foundation Model APIs | Your Anthropic key, via a Databricks external model endpoint | Your OpenAI key, via a Databricks external model endpoint |
| Cost | Included in the free account, within its rate limit | Billed by Anthropic per token | Billed by OpenAI per token |
| Endpoint | `databricks-meta-llama-3-3-70b-instruct` | `posaidon-claude` | `posaidon-gpt` |

Notes for the free account: the Databricks-hosted Claude and GPT models are **not available** on Free Edition, which is why Claude and OpenAI go through external model endpoints on your own keys. Check on the **Serving** page that your workspace allows external models. Other hosted models you can try as a voter (if listed under **Serving**): `databricks-gpt-oss-120b`, `databricks-llama-4-maverick`. Three voters mean three calls per decision, so the free rate limit (about 2,400 queries an hour for Llama) is reached sooner.

---

## 8. Changing the chart timeframe

Change `timeframe` **and** `desk_schedule` together, deploy, and run the switch job:

| `timeframe` | `desk_schedule` | `desk_schedule_tz` | Runs per weekday |
|---|---|---|---|
| `5m` | `30 0/5 9-17 ? * MON-FRI` | `America/New_York` | 108 |
| `15m` | `30 0/15 9-17 ? * MON-FRI` | `America/New_York` | 36 |
| `1h` (default) | `30 0 9-17 ? * MON-FRI` | `America/New_York` | 9 |
| `4h` | `30 0 0/4 ? * MON-FRI` | `UTC` | 6 |
| `1d` | `30 5 17 ? * MON-FRI` | `America/New_York` | 1 |

```bash
databricks bundle deploy
databricks bundle run switch_timeframe
```

Each timeframe has its own Silver and Gold tables (`silver.fx_bars_1h`, `gold.features_1h`, …), and each strategy version is tied to one timeframe — register and backtest a version for the new timeframe before promoting it. On the free account, start on `1h`; the 5-minute desk is the biggest draw on the fair-usage quota.

---

## 9. Market data: Yahoo Finance or your own feed

`src/desk/10_bars_ingest.py` is the only file that knows the data provider.

- **`data_source: yahoo`** (default): ticker `GBPUSD=X` through the `yfinance` package. Free, delayed and unofficial — fine for a demo and paper trading, **not** for real money. Yahoo keeps about 60 days of 5- and 15-minute bars and about 730 days of hourly bars; 4-hour bars are built from hourly bars.
- **`data_source: custom`**: put your provider's API call into `_fetch_custom()`. It must return a list of dicts with `bar_ts` (ISO 8601 UTC), `open`, `high`, `low`, `close`, `volume`. Store any API key in the `posaidon` secret scope and read it with `dbutils.secrets.get`. Run `posaidon-network-check` with your provider's address first.

---

## 10. The RAG layer (Part 7)

Optional, but it gives the voters something to disagree about: what central banks and economic data said **before** the decision.

1. Run `src/rag/01_tables.sql` (SQL editor) and `src/rag/01b_lakebase_rag.sql` (Lakebase).
2. Add the secrets `fred_api_key` and `lakebase_dsn` (section 5). Without the first, the FRED series are skipped. Check the feed URLs in `02_collect.py` for your region.
3. Run `src/rag/02_collect.py` and `src/rag/03_prepare.py` once by hand, then `src/rag/04_create_index.py` once (one AI Search endpoint with one unit — the free-account limit). Skip the index if you only run the voting desk: it searches `gold.rag_vectors` with SQL. The index is always on and uses about 96 units a day, so delete it when you don't need it and run the script again when you do.
4. Grant the RAG app's service principal read access with `src/rag/07_grants_rag_app.sql` (replace the principal name with the one shown on the app's page).
5. The jobs `posaidon-rag-ingest` (every 15 minutes on weekdays), `posaidon-rag-prefetch` (14:25 UK) and `posaidon-rag-nightly` (decision memory, re-index, evaluation) then run on their own.

The rule that matters: every search passes the decision's `as_of` time, and only passages published at or before it are returned. `06_evaluate.py` runs a leak test every night; a single leak fails the job.

On the free account, `posaidon-rag-ingest` every 15 minutes uses quota; pause it in **Jobs** if you only need the desk, or change its schedule to hourly.

**The voting desk uses the same index.** For it, a light schedule is enough: one job that runs `02c_agent_memory.py`, `02_collect.py` and `03_prepare.py` in that order, 3 times a day on weekdays (for example 06:40, 12:40 and 19:40 UK, after the Bank of England and the Fed publish). Use it instead of `posaidon-rag-ingest`, not as well as it.

---

## 11. The dashboard and the replay (Part 8)

The bundle deploys the AI/BI dashboard **Posaidon desk** with three pages:

| Page | Shows | Tables |
|---|---|---|
| Desk | Trades, result, decisions per session, exit reasons, risk checks | `history.position`, `history.decision_cycle`, `history.risk_check` |
| Agents | Votes per model, confidence, share right after 4 hours, agreement with the rule engine, reasons | `history.agent_vote`, `research.decision_outcome` |
| Research | Net pips and win rate per strategy version, backtest runs | `research.backtest_run`, `config.strategy_config` |

Open it under **Dashboards → Posaidon desk** and **Publish** it. To change a query or a widget, edit `tools/build_dashboard.py`, then:

```bash
python tools/build_dashboard.py
databricks bundle deploy
```

**Filling it before the first session:** import `src/desk/60_replay_agents.py` as a notebook and run it on serverless compute. It loads 30 days of hourly GBP/USD bars from Yahoo, builds EMA 5/8/13 candidates, asks every voter in its `agents` widget, and writes decisions, votes and outcomes marked `replay-…`. It calls the models one at a time with a 1.6-second pause (parallel calls hang on serverless, and a tight loop hits the rate limit); about 8 minutes per voter. Its last cell (commented out) deletes the replay rows.

---

## 12. Running on the free Databricks account

| Area | Limit on Free Edition (December 2026) | How Posaidon fits |
|---|---|---|
| Compute | Serverless only; fair-usage quota; at most 5 concurrent job tasks | Jobs run only around the session; the desk job has `max_concurrent_runs: 1`. If the quota is exceeded, compute stops for the day — data is kept. |
| SQL warehouse | One, 2X-Small | Used by the SQL tasks, the dashboard and the apps. It stays on for 10 minutes after each query, and the free account can't shorten that, so the voting desk's hourly job switches it off itself. |
| Lakebase | One project, scale-to-zero; the older database instances are not available | The code uses the Lakebase **projects** API. |
| Synced tables | Not continuous | Refreshed on demand: `strategy_live` on promotion and each morning, `features_live` after each bar. |
| Apps | Up to 3; each stops 24 hours after it starts | Posaidon uses exactly three: `posaidon-risk`, `posaidon-desk-mcp` and `posaidon-rag-mcp`. The morning job (`posaidon-desk-morning`) starts all three before the session. If the risk app is not running, the desk does not trade. The optional voting desk app needs a slot of its own; its notebook does not. |
| Model Serving | Limited endpoints, no GPUs; hosted Claude/GPT blocked | Llama by default; Claude/OpenAI via external endpoints on your keys. |
| Internet | Only trusted addresses | Run `posaidon-network-check` first; Yahoo Finance worked. |
| AI Search | One endpoint, one unit | Only the RAG app and its evaluation use it, and it can't be paused. The voting desk does without. |
| Use | Non-commercial | Personal research and paper trading only. |

Ways to save quota: stay on `1h` bars, pause `posaidon-rag-ingest`, keep one voter, and run the replay notebook only once.

---

## 13. Daily operation

| Time (UK) | What runs |
|---|---|
| 14:00 | `posaidon-desk-morning`: starts the three apps (risk, desk MCP, RAG MCP), syncs `strategy_live` |
| 14:25 | `posaidon-rag-prefetch`: event context for the session (RAG) |
| 14:30–22:00 | `posaidon-desk-cycle`: once per bar — bars, features, sync, decision |
| 22:20 | `posaidon-desk-nightly`: prices refreshed, register copied to Delta, outcomes computed, voting desk scored, its agents' weights adjusted, and the 5 Learning lab agents |
| 23:30 | `posaidon-rag-nightly`: decision memory, re-index, evaluation |
| next morning | Open the **Posaidon desk** dashboard |

Human-only actions: promoting a strategy version (`posaidon-strategy-promote`), approving a Learning lab draft (`voting-desk/approve_draft`) and any change to the rules. Nothing goes live without you.

---

## 14. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `NotImplementedError: Connect your market data provider` | `data_source` is `custom` but `_fetch_custom()` is empty. Set `data_source: yahoo` or fill it in. |
| Yahoo returns no data | Address blocked in your workspace (run `network_check`), or the timeframe asks for more history than Yahoo keeps. |
| Agent calls hang | Calls from worker threads hang on serverless; the code calls models one at a time. Check the rate limit on the **Serving** page. |
| `posaidon-claude` / `posaidon-gpt` fails its test | Wrong key in the secret scope, wrong model ID, or external models are not allowed in your workspace. |
| App stopped | Free-account apps stop after 24 hours; run `databricks bundle run desk_morning` or start the app on its page. |
| Dashboard says "No data" | Normal before the first sessions; run the replay notebook (section 11). Trade widgets fill only after real paper trades. |
| `Cannot cast NaN to DECIMAL` | Write with explicit schemas (as the replay notebook does); ANSI mode does not allow NaN in DECIMAL columns. |
| `risk service unavailable, no trade` | The `posaidon-risk` app is stopped or failing. Start it (`databricks bundle run desk_morning` or its app page) and check its logs. The desk is failing closed, as designed. |
| `only the risk service (role posaidon_risk) may write to risk_check` | The decision cycle tried to write a risk check itself, or the risk app's identity is not a member of `posaidon_risk`. Check the `GRANT` lines from step 6. |
| `CREATE CATALOG` not permitted | Create the catalog `posaidon` in the Catalog UI first, then run the SQL. |

---

## 15. Disclaimer and trademarks

**Demo purposes only.** Everything in this repository, the architecture, the code and every number and diagram, is a demonstration built for a paper-trading account. It is not financial advice, investment advice or a recommendation to buy or sell anything. I am not a financial adviser, and I take no responsibility in any shape or form for any decision, trade, investment or loss made by anyone on the basis of this code. Trading foreign exchange carries a high level of risk and you can lose more than you put in; test any system on a paper account first, and speak to a qualified adviser before you risk real money. The software is provided "as is", without warranty of any kind.

Databricks™, Delta Lake, Lakebase, Lakeflow, Unity Catalog, AI/BI, AI Search and MLflow are trademarks of Databricks, Inc. Claude® is a trademark of Anthropic. OpenAI and GPT are trademarks of OpenAI. Llama is a trademark of Meta Platforms, Inc. Yahoo Finance is a trademark of Yahoo. PyCharm™ is a trademark of JetBrains s.r.o. PostgreSQL is a trademark of the PostgreSQL Community Association. TOGAF® is a registered trademark of The Open Group.

---

*Dragomir Kovacevic, BSc, MSc – Solution Architect, London.*
