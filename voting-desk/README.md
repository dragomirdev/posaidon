# Voting Desk: 9 AI agents that vote on a trade

The AI half of the Intelligence Desk from Part 2, "When the AI Agents Agree, I Review at the End of the Day".
The 9 data collectors fill the Bronze table, and `refine_bronze` cleans it into Silver and Gold. These 9 AI agents read the
cleaned facts, search a library of central bank documents and their own past cases, vote on a proposed GBP/USD trade, hear
the case against it, and may change their vote once. Fixed rules then decide.

**It cannot place real orders.** A decision of `TRADE` means the vote passed. The hourly Strategy desk job can then open a
paper trade, after the daily loss limits. Nothing reaches a real broker.

## One decision, step by step

1. **Propose.** A strategy adds a row to `proposals`, or you ask for a trial trade on the app's page.
2. **Look up.** Each agent searches the library for its own topic, see [RAG](#where-the-evidence-comes-from).
3. **Vote.** Each agent sees only its own topic, as numbered lines of evidence. It answers with a score from -1 to +1,
   a confidence from 0 to 1, and the lines it used.
4. **Challenge.** The Challenger, on a different model family, makes the strongest case against the trade.
5. **Revise.** Each agent may change its vote once. A case against a trade can only cost it votes, never win them.
6. **Decide.** Code works out the score: `sum(weight x confidence x vote) / sum(weight x confidence)`.

| Rule from Part 2 | Setting |
|---|---|
| Score needed | +0.35 |
| Voting weight that must agree | 60% |
| Agents with fresh data | at least 5 |
| No-trade window | 15 minutes either side of a high-impact event |
| Stale data | the agent abstains, and no model is called |

A trade is also refused when the FX market is closed, the calendar is stale, or the Challenger did not answer.

## Where the evidence comes from

**The agents never read Bronze.** Every hour the raw facts take this path (`intelligence-desk/refine_bronze`, plain code):

| Layer | Table | What happens |
|---|---|---|
| Bronze | `bronze.intelligence_raw` | The 9 collectors add what the sources sent, unchanged |
| Silver | `silver.intelligence_facts` | HTML and stray characters removed, one name and unit per series, bad rows refused: no date, no value, dated in the future, or outside a plausible range. Those go to `silver.intelligence_rejected` with the reason |
| Gold | `gold.agent_facts` | What the GBP/USD strategies' voters need: the newest version of each figure with its changes worked out, the news about sterling, the dollar or the economy, high-impact events and the market regime |
| Lakebase | `trading_live.agent_facts` | A live copy of Gold, replaced in one transaction |

The strategies read Gold too: `gold.strategy_bars_1h` holds about 2 years of checked GBP/USD hours, built the same way from Bronze
and Silver. Only the price at which a paper order fills comes straight from Yahoo, because it must be that minute's price.
If the cleaning has not run, the newest bar is too old and nothing is proposed.

The hourly job reads the Lakebase copy, and reads Gold itself if Lakebase does not answer. The app and the notebook read Gold.

After a day over the free quota, Databricks can leave Lakebase disabled. The hourly jobs check for that and switch it back on.

To save quota, the hourly job ends by switching off what it no longer needs (`switch_off.py`): the SQL warehouse, unless a query is
running, and the three apps, if they have been on for over an hour. The warehouse starts again by itself; an app needs its **Start**
button. Add `--keep-on` to the job's parameters to leave everything on, for example while you run `posaidon-desk-cycle`, which needs its apps.

**RAG.** Before round 1, each agent except the Event Calendar searches the passages in `gold.rag_chunks` (`voting_desk/library.py`), by meaning and by words:

- **Central bank documents.** 6 agents ask one question about the UK and one about the US, each on their own topic, and get the 2 best
  passages for each, at most 100 days old.
- **Past cases.** 8 agents get their 3 most similar earlier votes, with what GBP/USD did in the next 4 hours. An agent finds only
  its own cases. `src/rag/02c_agent_memory.py` writes them after the nightly job has scored the votes.

The search is one SQL query on the vectors that `src/rag/03_prepare.py` keeps in `gold.rag_vectors`. An AI Search index would do the same,
but it is always on and alone uses about 96 units a day, most of the free quota.

A search returns only what was published before the decision. The passages become numbered evidence lines, so a vote can cite them.
If the search fails, the agents vote on their facts alone and the decision carries a warning.

## What differs from the article

- **7 of the 9 agents are not told whether the trade is long or short.** In the first trial the Inflation agent backed
  a long trade and then a short one on the same figures. Now they give a view on GBP/USD and code turns it into a vote.
  Market Regime and Event Calendar do see the trade, because they judge its fit and timing.
- **A clear calendar is not a vote in favour.** The Event Calendar agent can only vote against, or stay neutral.
- **The Chief Trader is code**, because it only does arithmetic.
- **Every agent starts with a weight of 1.** The Learning lab then adjusts the weights a little each night, see below.

## Models

`system.ai.gpt-oss-120b` for the voters and `system.ai.qwen3-next-80b-a3b-instruct` for the Challenger
(Databricks retired its first model, Llama 3.3 70B, in December 2026). Both are in the
Databricks Free Edition, which has no Claude or Codex models. Change them at the top of `voting_desk/agents.py`.
One decision makes up to 19 model calls, more if an answer has to be corrected, and takes under a minute.

## Install

The [guide](../docs/agents_guide.md) shows every screen, including how to vote from a notebook without the app.

You need the Gold table from [`intelligence-desk`](../intelligence-desk) (`load_bronze`, then `refine_bronze`), a SQL warehouse and databricks-sdk 0.180 or later.
Copy this folder to your workspace, put your schemas in `app.yaml`, then:

    pip install -U databricks-sdk
    python install.py --gold posaidon.gold --desk posaidon.voting_desk --source /Workspace/Users/you@example.com/voting-desk

This creates 6 tables and the app `agent-bricks-voting-desk`. The Agents page lists apps whose name starts with `agent-`.
The app may read the Gold facts, search the RAG passages and write to `votes` and `decisions`, and gets nothing else.
The install needs those passages, so set up [the RAG layer](../README.md#10-the-rag-layer-part-7) first.
On the Free Edition an app stops after 24 hours. Press Start on its page to use it again.

## Use

- **Page:** open the app, press Authorize the first time, and ask about a long or a short trade.
- **As an agent:** `POST /invocations` with `{"input": [{"role": "user", "content": "What about a long trade?"}]}`.
- **From the Strategy desk:** see below. To vote on proposals you add by hand, put a row in `proposals` with status
  `pending`, then run `python run_vote.py --gold ... --desk ... --warehouse ID`. Proposals older than 1 hour are ignored.

Every vote, reason and line of evidence is kept in `votes` and `decisions`.

### Example: asking about a long trade

This is the app's answer to **Ask about a long trade** (a BUY of GBP/USD) on 29 December 2026:

![Voting desk app after Ask about a long trade: NO TRADE, score -0.48 where +0.35 is needed, agreement 20% where 60% is needed, then the Challenger and the first votes](../docs/voting_desk_long_trade.png)

**The desk turned the trade down.** The long trade was asked about by hand; no strategy had given a BUY signal.

- **Decision:** the score was -0.48 and a trade needs +0.35. Only 20% of the voting weight agreed, and a trade needs 60%.
- **The Challenger** makes the case against the trade. Here it rated its own case as high.
- **Each agent** shows its vote x its confidence, its reason, and the evidence it used. The picture shows the first 2 of the 9.
- **The warning** says which event dates are missing from the calendar, so you know what the desk could not check.

The answer changes with the data, and can differ a little between two runs on the same data. It is an example, not trading advice.

## The Strategy desk

4 strategies in `strategy_desk/` read GBP/USD bars from Gold and write proposals with an entry, stop, target and reason. They are
plain rules with no AI model, so the same code can be back-tested. The AI part is the vote that follows.

| Strategy | Rules | Closes after |
|---|---|---|
| `trend_ema_adx`, 4h | The BUY conditions from Part 1 (price, EMA 20, 50 and 200 in order, ADX over 25, +DI over -DI, ROC over 0, RSI 50 to 70), mirrored for shorts. Stop 2 ATR, target 1:2. | 120 hours |
| `range_mean_reversion`, 4h | ADX under 20 and a close outside the Bollinger band (20, 2) with RSI under 35 or over 65. Stop 1.5 ATR, target the 20-bar average, at least 1:1. | 48 hours |
| `london_breakout`, 1h | First hourly close between 07:00 and 10:00 London time outside the overnight range. Stop on the other side, target 1:2. | 12 hours |
| `ema_5_8_13`, 1h | The first whole candle, wicks included, above EMA 5, 8 and 13 (below for a short), closing 07:00 to 17:00 UTC, unless it closes beyond the last 15 candles. Stop 2.5 ATR(14) but at least 35 pips, target 35 pips. From a close 20 pips in profit, the stop trails the best close by 11.5 pips. | no time limit |

`ema_5_8_13` is version 6. It has limits of its own: up to 3 trades open at once, no new trade within 30 minutes of a
high-impact event or when the event calendar is out of date, and none after its closed trades have lost 120 pips in a day (UTC).
Version 5 had the same rules on 5-minute candles, but a run every 5 minutes could use up the Free Edition's compute allowance.
Versions 3 and 4 in `strategies/` belong to posaidon's own desk and have different rules.

Run it a few minutes after an hour closes, on weekdays, after `load_bronze` and `refine_bronze`:

    python run_strategies.py --gold posaidon.gold --desk posaidon.voting_desk --warehouse ID

The first run needs `--review`, which creates `strategy_reviews` and saves a back-test of each strategy. Repeat it about once
a month. A signal older than 1 hour is dropped, and running twice in the same hour adds nothing twice.

### Schedule

Signals expire after 1 hour, so run it every hour. In Databricks, create a job with one Python script task: source Workspace,
path `run_strategies.py` in this folder, the 3 parameters above, and a serverless environment with `databricks-sdk>=0.180`,
`pandas>=2.2` and `requests`. Cron `0 20 * ? * MON-FRI`, time zone Europe/London, at most 1 run at a time. That is 10 minutes
after the hourly Bronze load. A run with no signal calls no model and takes under a minute.

### Paper trades

With 2 more parameters, which also make the agents read the Lakebase copy of the facts, `--lakebase-host` and `--lakebase-endpoint` (from your Lakebase project's Connect dialog), an approved
trade goes on to posaidon's own risk limits, paper broker and register. This needs the tables from
`src/desk/02_lakebase_tables.sql`, and `psycopg[binary]` and `databricks-sdk>=0.180` in the job's environment.
Without them, nothing is traded on paper.

1. **Exits first.** The run updates the day's result, then closes each open trade at its stop, its target, its time limit, before
   a high-impact event (not `ema_5_8_13`), or when the 3% limit is reached.
2. **Size.** A new trade risks 0.5% of the 1,000 USD paper account if its stop is hit, and never more than 10,000 units.
3. **Risk check.** `app_risk/risk_service.py` applies the daily limits: half size at a 1% loss, no new trades at 2%, everything
   closed at 3%. The trade opens only if its row in `risk_check` says approved.
4. **Paper order.** It fills at the current price plus 1 pip of cost, and 1 pip more on the way out. At most
   3 trades are open, all in one direction: 3 for `ema_5_8_13`, 1 for each other strategy. That puts up to 1.5% at risk.

Every opening, closing and refusal is a row in `paper_trades`. `decision_cycle.cycle_id` is the voting desk's `decision_id`.

**The risk check is less independent here than in posaidon's design.** It runs inside this job, under the same login, so a
fault in the job could affect both. The separate `posaidon-risk` app avoids that, but needs one of the 3 app slots on the Free
Edition. Move the check there before you consider real money. If you have run `src/desk/02b_lakebase_roles.sql`, the database
refuses risk checks from this job, and it opens nothing.

- The run is hourly, so an exit is found up to an hour late. It is booked at the stop or target price, or at the open after a gap.
- Price moves between the entry and the next full hour are not seen, unless the price is still past the stop at the next run.
- Don't run `posaidon-desk-cycle` at the same time. It manages any open trade by its own rules, including one opened here.

### Back-test, 14 March 2024 to 28 December 2026

Hourly Yahoo bars, 2 pips of cost per trade (1.5 spread, 0.5 slippage). R is the amount risked on one trade.

| Strategy | Trades | Won | Average per trade | Net pips | Worst fall | Gate |
|---|---|---|---|---|---|---|
| `trend_ema_adx` | 173 | 36% | -0.129 R | -1,056 | 30.7 R | not passed |
| `range_mean_reversion` | 53 | 43% | +0.003 R | +108 | 7.7 R | not passed |
| `london_breakout` | 548 | 47% | +0.042 R | +333 | 20.0 R | not passed |
| `ema_5_8_13` | 734 | 60% | -0.019 R | -560 | 32.3 R | not passed |

**No strategy has a proven edge.** The gate needs 100 trades, a profit in both halves of the period, and a result unlikely to
be luck (t of at least 2). The London breakout reached 0.87. EMA 5/8/13 was -0.59.
Its net pips move by a few hundred when only a few candles change, because each trade can block later ones. All proposals still go to the vote, labelled
"back-test not passed", and every such decision carries a paper-only warning.

- The rule numbers were fixed before the first test and not tuned. Trying many settings on the same data would find a
  winner by chance, so test any new version on later data too.
- The back-test skips the news filter, the votes and overnight financing. Overlapping trades are counted separately, except that
  `ema_5_8_13` keeps to its limits on open trades and daily loss.
- TR-007, the trailing stop, is still pending in Part 1. Only `ema_5_8_13` uses one. The 2% daily loss limit (TR-008) is applied to paper trades.
- Carry, momentum after data surprises, and correlation from Part 2 are not built.

## The Learning lab adjusts the weights

If you run posaidon's nightly job, its last step (`src/desk/43_adjust_weights.py`, rules in `voting_desk/learn.py`) compares each
agent's final votes with the price 4 hours later. An agent that is right more than half the time gains weight, and one that is
right less often loses some. The next vote uses the new weights.

- A weight moves by at most 0.05 a day and stays between 0.5 and 1.5, so no agent is silenced or takes over.
- Every agent starts with 20 imaginary cases, half of them right, so a few lucky votes change little.
- Votes within the same 4 hours count as 1 case, because they share the same price move. Moves of 2 pips or less are not counted,
  nor are trial trades you ask for by hand.
- The Event Calendar agent keeps its weight, because a price move cannot mark its view on timing.
- Every change is a new row in `agent_weights` with its reason, and `lab_reports` has a summary for each day.
- To set a weight yourself, add a row. Outside 0.5 to 1.5 the lab leaves it alone. To stop the lab, set its `apply` parameter to `no`.

It does not change a strategy's rules, the thresholds or the risk limits. Those stay with you. Early changes are mostly chance:
it takes weeks of decisions before a weight says much about an agent. The lab shows whether an agent followed the price, not whether
the trades made money.

## The 5 Learning lab agents

The last step of the nightly job (`src/desk/44_learning_lab.py`, code in `learning_lab/`) runs the Learning lab from Part 2.

| Agent | AI model | Each night it |
|---|---|---|
| Post-Trade Analyst | GPT OSS 120B | reads the scored votes and closed paper trades and writes a lesson. The weights above are its plain-code half |
| Algorithm Improver | GPT OSS 120B | suggests one changed number in one strategy |
| Strategy Scout | GPT OSS 120B | describes one new strategy |
| Backtester | none, on purpose: it marks the others' work | tests both drafts on past prices, and earlier drafts on new prices |
| Reporter | GPT OSS 120B | writes the day's summary. Code refuses any figure that is not in the data |

**Nothing they write goes live by itself.** Both suggestions are rows in `strategy_drafts`. Open the notebook `approve_draft`, enter
the draft's ID and choose `approve`: from the next hourly run it trades on paper, still after the vote and the loss limits.
`decline` closes a draft, or takes an approved one out again.

**How a draft is judged**

- The AI agents see results from the older 70% of the prices only. The newer 30% is the exam.
- `rejected`: worse than the live version, or losing, in either part, or fewer than 20 exam trades. `promising`: better in both parts, but not
  proven. `passed`: also at least 100 trades and a t-value above a bar that rises with every draft ever tested, because among many
  tries some look good by luck.
- Drafts that are not rejected are tested again each night on prices from after the day they were written. After 30 such trades with
  a profit, and better than the live version, the report marks a draft READY. This is the test to trust most.
- Expect most drafts to be rejected. That is the lab doing its work.

**Limits.** The Improver can only change the numbers listed in `learning_lab/tune.py`, within a range. The Scout writes rules as data
in a small language (`learning_lab/spec.py`), and no code written by a model is ever run. Neither can touch the loss limits, the vote
or the size of a trade.

**Compute.** At most 4 questions to an AI model a night, 8 if every answer needs a correction, in one session of a few minutes.
A second run on the same day writes no second draft.

## Known limits

- **US payrolls and CPI dates are missing** while the collector for them is paused, so no window protects a trade from
  them. Every decision carries that warning.
- **The agents are not fully repeatable.** On mixed evidence, the same agent can lean the other way on the next run.
- **RAG finds what is similar, not what is true.** A passage can be weeks old or beside the point, and a few past cases prove nothing.
  Whether RAG improves the votes has not been measured.
- **They can misread evidence,** and a score can contradict its own written reason. Check the cited lines before you trust a reason.
- **The votes have not been back-tested.** The thresholds are the starting guesses from Part 2.
- Yahoo prices are for study. Take trading prices from your broker.

## Tests

    python -m pytest -q
