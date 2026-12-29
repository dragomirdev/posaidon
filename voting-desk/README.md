# Voting Desk: 9 AI agents that vote on a trade

The AI half of the Intelligence Desk from Part 2, "When the AI Agents Agree, I Review at the End of the Day".
The 9 data collectors fill the Bronze table. These 9 AI agents read it, vote on a proposed GBP/USD trade, hear
the case against it, and may change their vote once. Fixed rules then decide.

**It cannot place orders.** A decision of `TRADE` means the vote passed. The risk layer from Part 2 is not built yet.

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
- **Every agent has a weight of 1** until the Post-Trade Analyst exists. Set your own in `agent_weights`.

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

This creates 4 tables and the app `agent-bricks-voting-desk`. The Agents page lists apps whose name starts with `agent-`.
The app may read the 2 Bronze tables and write to `votes` and `decisions`, and gets nothing else.
On the Free Edition an app stops after 24 hours. Press Start on its page to use it again.

## Use

- **Page:** open the app, press Authorize the first time, and ask about a long or a short trade.
- **As an agent:** `POST /invocations` with `{"input": [{"role": "user", "content": "What about a long trade?"}]}`.
- **From a strategy:** add a row to `proposals` with status `pending`, then run
  `python run_vote.py --bronze ... --desk ... --warehouse ID`. Proposals older than 1 hour are ignored. This route has
  not been tried with a real proposal yet.

Every vote, reason and line of evidence is kept in `votes` and `decisions`.

## Known limits

- **US payrolls and CPI dates are missing** while the collector for them is paused, so no window protects a trade from
  them. Every decision carries that warning.
- **The agents are not fully repeatable.** On mixed evidence, the same agent can lean the other way on the next run.
- **They can misread evidence,** and a score can contradict its own written reason. Check the cited lines before you trust a reason.
- **Nothing here has been back-tested.** The thresholds are the starting guesses from Part 2.
- Yahoo prices are for study. Take trading prices from your broker.

## Tests

    python -m pytest -q
