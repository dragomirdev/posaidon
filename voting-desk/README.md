# Voting Desk: 9 AI agents that vote on a trade

The AI half of the Intelligence Desk from Part 2, "When the AI Agents Agree, I Review at the End of the Day".
The 9 data collectors fill the Bronze table. These 9 AI agents read it, vote on a proposed GBP/USD trade, hear
the case against it, and may change their vote once. Fixed rules then decide.

**It cannot place real orders.** A decision of `TRADE` means the vote passed. The hourly Strategy desk job can then open a
paper trade, after the daily loss limits. Nothing reaches a real broker.

## One decision, step by step

1. **Propose.** A strategy adds a row to `proposals`, or you ask for a trial trade on the app's page.
2. **Vote.** Each agent sees only its own topic, as numbered lines of evidence. It answers with a score from -1 to +1,
   a confidence from 0 to 1, and the lines it used.
3. **Challenge.** The Challenger, on a different model family, makes the strongest case against the trade.
4. **Revise.** Each agent may change its vote once. A case against a trade can only cost it votes, never win them.
5. **Decide.** Code works out the score: `sum(weight x confidence x vote) / sum(weight x confidence)`.

| Rule from Part 2 | Setting |
|---|---|
| Score needed | +0.35 |
| Voting weight that must agree | 60% |
| Agents with fresh data | at least 5 |
| No-trade window | 15 minutes either side of a high-impact event |
| Stale data | the agent abstains, and no model is called |

A trade is also refused when the FX market is closed, the calendar is stale, or the Challenger did not answer.

## What differs from the article

- **7 of the 9 agents are not told whether the trade is long or short.** In the first trial the Inflation agent backed
  a long trade and then a short one on the same figures. Now they give a view on GBP/USD and code turns it into a vote.
  Market Regime and Event Calendar do see the trade, because they judge its fit and timing.
- **A clear calendar is not a vote in favour.** The Event Calendar agent can only vote against, or stay neutral.
- **The Chief Trader is code**, because it only does arithmetic.
- **Every agent starts with a weight of 1.** The Learning lab then adjusts the weights a little each night, see below.

## Models

`system.ai.gpt-oss-120b` for the voters and `system.ai.meta-llama-3-3-70b-instruct` for the Challenger. Both are in the
Databricks Free Edition, which has no Claude or Codex models. Change them at the top of `voting_desk/agents.py`.
One decision makes up to 19 model calls, more if an answer has to be corrected, and takes under a minute.

## Install

The [guide](../docs/agents_guide.md) shows every screen, including how to vote from a notebook without the app.

You need the Bronze tables from [`intelligence-desk`](../intelligence-desk), a SQL warehouse and databricks-sdk 0.180 or later.
Copy this folder to your workspace, put your schemas in `app.yaml`, then:

    pip install -U databricks-sdk
    python install.py --bronze posaidon.bronze --desk posaidon.voting_desk --source /Workspace/Users/you@example.com/voting-desk

This creates 6 tables and the app `agent-bricks-voting-desk`. The Agents page lists apps whose name starts with `agent-`.
The app may read the 2 Bronze tables and write to `votes` and `decisions`, and gets nothing else.
On the Free Edition an app stops after 24 hours. Press Start on its page to use it again.

## Use

- **Page:** open the app, press Authorize the first time, and ask about a long or a short trade.
- **As an agent:** `POST /invocations` with `{"input": [{"role": "user", "content": "What about a long trade?"}]}`.
- **From the Strategy desk:** see below. To vote on proposals you add by hand, put a row in `proposals` with status
  `pending`, then run `python run_vote.py --bronze ... --desk ... --warehouse ID`. Proposals older than 1 hour are ignored.

Every vote, reason and line of evidence is kept in `votes` and `decisions`.

## The Strategy desk

4 strategies in `strategy_desk/` read GBP/USD bars and write proposals with an entry, stop, target and reason. They are
plain rules with no AI model, so the same code can be back-tested. The AI part is the vote that follows.

| Strategy | Rules | Closes after |
|---|---|---|
| `trend_ema_adx`, 4h | The BUY conditions from Part 1 (price, EMA 20, 50 and 200 in order, ADX over 25, +DI over -DI, ROC over 0, RSI 50 to 70), mirrored for shorts. Stop 2 ATR, target 1:2. | 120 hours |
| `range_mean_reversion`, 4h | ADX under 20 and a close outside the Bollinger band (20, 2) with RSI under 35 or over 65. Stop 1.5 ATR, target the 20-bar average, at least 1:1. | 48 hours |
| `london_breakout`, 1h | First hourly close between 07:00 and 10:00 London time outside the overnight range. Stop on the other side, target 1:2. | 12 hours |
| `ema_5_8_13`, 5m | The first whole candle, wicks included, above EMA 5, 8 and 13 (below for a short), closing 07:00 to 17:00 UTC, unless it closes beyond the last 15 candles. Stop 2.5 ATR(14) but at least 35 pips, target 35 pips. From a close 20 pips in profit, the stop trails the best close by 11.5 pips. | no time limit |

`ema_5_8_13` is version 5. It has limits of its own: up to 3 trades open at once, no new trade within 30 minutes of a
high-impact event or when the event calendar is out of date, and none after its closed trades have lost 120 pips in a day (UTC).
Versions 3 and 4 in `strategies/` belong to posaidon's own desk and have different rules.

Run it a few minutes after an hour closes, on weekdays, after the Bronze load:

    python run_strategies.py --bronze posaidon.bronze --desk posaidon.voting_desk --warehouse ID

The first run needs `--review`, which creates `strategy_reviews` and saves a back-test of each strategy. Repeat it about once
a month. A signal older than 1 hour is dropped (10 minutes for `ema_5_8_13`), and running twice in the same hour adds nothing twice.

### Schedule

Signals expire after 1 hour, so run it every hour. In Databricks, create a job with one Python script task: source Workspace,
path `run_strategies.py` in this folder, the 3 parameters above, and a serverless environment with `databricks-sdk>=0.180`,
`pandas>=2.2` and `requests`. Cron `0 20 * ? * MON-FRI`, time zone Europe/London, at most 1 run at a time. That is 10 minutes
after the hourly Bronze load. A run with no signal calls no model and takes under a minute.

`ema_5_8_13` needs a second job: the same script and parameters plus `--feed 5m`, cron `20 0/5 7-16 ? * MON-FRI`, time zone UTC,
at most 1 run at a time. Each job votes only on its own strategies. A run without a signal reads only prices and ends, so it wakes
neither the warehouse nor Lakebase.

- **Free Edition:** that is 120 runs a day, and Databricks does not publish the compute allowance. If you go over it, all your
  compute stops for the rest of the day, the hourly jobs included. If that happens, pause this job.
- The candle that closes at exactly 17:00 UTC is not checked, because the last run is at 16:55.
- Runs take time to start, so the entry is some seconds to minutes after the candle closes.

### Paper trades

With 2 more parameters, `--lakebase-host` and `--lakebase-endpoint` (from your Lakebase project's Connect dialog), an approved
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

- Exits are checked by the hourly job, and by a 5-minute run that has a signal, so an exit is found up to an hour late. It is booked at the stop or target price, or at the open after a gap.
- Price moves between the entry and the next whole bar (1 hour, or 5 minutes for `ema_5_8_13`) are not seen, unless the price is still past the stop at the next run.
- Don't run `posaidon-desk-cycle` at the same time. It manages any open trade by its own rules, including one opened here.

### Back-test, 14 March 2024 to 28 December 2026

Hourly Yahoo bars (5-minute bars for `ema_5_8_13`, of which Yahoo gives only about 60 days), 2 pips of cost per trade (1.5 spread, 0.5 slippage). R is the amount risked on one trade.

| Strategy | Trades | Won | Average per trade | Net pips | Worst fall | Gate |
|---|---|---|---|---|---|---|
| `trend_ema_adx` | 173 | 36% | -0.129 R | -1,056 | 30.7 R | not passed |
| `range_mean_reversion` | 53 | 43% | +0.003 R | +108 | 7.7 R | not passed |
| `london_breakout` | 548 | 47% | +0.042 R | +333 | 20.0 R | not passed |
| `ema_5_8_13`, from 7 October 2026 only | 233 | 60% | -0.114 R | -931 | 37.4 R | not passed |

**No strategy has a proven edge.** The gate needs 100 trades, a profit in both halves of the period, and a result unlikely to
be luck (t of at least 2). The London breakout reached 0.87. EMA 5/8/13 was -2.06, a loss, but on
less than 3 months of prices. All proposals still go to the vote, labelled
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

## Known limits

- **US payrolls and CPI dates are missing** while the collector for them is paused, so no window protects a trade from
  them. Every decision carries that warning.
- **The agents are not fully repeatable.** On mixed evidence, the same agent can lean the other way on the next run.
- **They can misread evidence,** and a score can contradict its own written reason. Check the cited lines before you trust a reason.
- **The votes have not been back-tested.** The thresholds are the starting guesses from Part 2.
- Yahoo prices are for study. Take trading prices from your broker.

## Tests

    python -m pytest -q
