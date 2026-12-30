# Pages of the Posaidon Trading Desk domain

Each page has a name, synonyms, a short description and a text. The text below is what agents read.

## Paper trade
- Synonyms: simulated trade, paper position
- Description: A simulated GBP/USD trade that the desk opened after a passed vote and a risk check. No real money.

A paper trade is a simulated GBP/USD trade on a 1,000 USD paper account. No order ever reaches a real broker.

It opens only when three things happen in this order: a strategy proposes it, the 9 voting agents pass it, and the risk limits approve it. A decision of TRADE alone is not a paper trade.

Each trade pays 1 pip on the way in and 1 pip on the way out, so every result is after costs. It risks 0.5% of the account if its stop is hit.

For numbers use posaidon.ontology.paper_trading_metrics: win_rate, net_pips and net_pnl_usd. Say how many trades have closed. Below 20 closed trades the result says very little.

When trades_closed is 0, say that no paper trade has closed yet, so there is no win rate.

Query: SELECT MEASURE(trades_opened) AS opened, MEASURE(trades_closed) AS closed, MEASURE(win_rate) AS win_rate, MEASURE(net_pips) AS net_pips FROM posaidon.ontology.paper_trading_metrics. For one month add WHERE closed_month = date_trunc('MONTH', current_date()). Measures cannot be used in WHERE.

## Decision
- Synonyms: vote result
- Description: The outcome of one vote of the 9 agents on one proposed trade: TRADE or NO_TRADE.

A decision is the outcome of one vote on one proposed GBP/USD trade. TRADE means the vote passed. NO_TRADE means it did not.

Each agent votes from -1 (against) to +1 (for) with a confidence from 0 to 1. Score = sum(weight x confidence x vote) / sum(weight x confidence). A trade needs a score of at least +0.35, at least 60% of the voting weight in agreement, and at least 5 agents with fresh data. There is no trade within 15 minutes of a high-impact event.

Trial trades and tests asked for by hand are decisions too, but they do not measure the desk. Filter decision_origin = 'Strategy signal'.

For numbers use posaidon.ontology.desk_decision_metrics.

## Challenger
- Synonyms: devil's advocate
- Description: The AI agent that argues against every proposed trade before the final vote. It has no vote itself.

The Challenger is an AI agent that makes the strongest case against a proposed trade, between the first and the final vote. It runs on a different model family from the voters, so that they do not share blind spots.

It has no vote. After reading it, each of the 9 voting agents may change its vote once. A case against a trade can only cost it votes, never win them. If the Challenger does not answer, there is no trade.

It is not one of the 9 voting agents, so it has no accuracy and no voting weight.

## Voting weight
- Synonyms: agent weight
- Description: How much one agent's vote counts. Starts at 1 and is adjusted a little every weekday night.

A voting weight says how much one agent's vote counts in the score. Every agent starts at 1.

The Learning lab adjusts the weights on weekday nights from each agent's accuracy: at most 0.05 a day, and always between 0.5 and 1.5. The Event Calendar agent keeps its weight, because a price move cannot mark its view on timing. An agent with no row in posaidon.voting_desk.agent_weights has a weight of 1.

A higher weight does not prove an agent is good. Early changes are mostly chance.

For today's weights use the view posaidon.ontology.current_voting_weights.

## Agent accuracy
- Synonyms: how often an agent was right
- Description: How often an agent's final vote went the way GBP/USD moved over the next 4 hours.

Agent accuracy is the share of scored cases in which GBP/USD moved the way of the agent's final vote over the next 4 hours.

Votes within the same 4 hours count as 1 case. Votes between -0.1 and +0.1, moves of 2 pips or less, abstentions and trial trades are not counted. Scores are filled in by the nightly job, so today's votes have none yet. The Event Calendar agent is never judged.

Always give the number of scored cases with the accuracy, and do not name a best agent below 20 cases. Accuracy says whether an agent followed the price, not whether trades made money.

For numbers use posaidon.ontology.agent_accuracy_metrics.

When no agent has 20 or more scored cases, answer: "There are not enough scored votes yet to say which agent is best." Do not name an agent.

Query for this month: SELECT agent, MEASURE(accuracy) AS accuracy, MEASURE(scored_cases) AS cases FROM posaidon.ontology.agent_accuracy_metrics WHERE decision_month = date_trunc('MONTH', current_date()) GROUP BY agent. Measures cannot be used in WHERE.

## Back-test gate
- Synonyms: proven strategy
- Description: The test on past prices that a strategy must pass before it counts as proven.

The back-test gate is the test on past GBP/USD prices that a strategy must pass before it counts as proven. It needs at least 100 trades, a profit in both halves of the period, and a t-value of at least 2, all after 2 pips of cost per trade.

A strategy that has not passed may still propose trades, on paper only, and each proposal carries the label "back-test not passed".

Back-test results come from past prices. Never add them to paper trade results or present them as money made.

For numbers use posaidon.ontology.strategy_backtest_metrics.

Query: SELECT strategy, gate, t_value, MEASURE(backtest_trades) AS trades, MEASURE(backtest_win_rate) AS win_rate, MEASURE(backtest_net_pips) AS net_pips FROM posaidon.ontology.strategy_backtest_metrics GROUP BY strategy, gate, t_value. A back-test covers years, so do not filter it by month. To compare strategies, rank them by t_value, include the ones that did not pass, and say whether they passed.
