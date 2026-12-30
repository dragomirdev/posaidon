# The Posaidon Ontology and Ask Posaidon

Ask the trading desk questions in plain English, such as "What was the best algorithm?", and get an answer with numbers.
This is the code for Part 9 of the series, [Ask Posaidon: Teaching an AI Trading Desk What Its Own Numbers Mean](https://www.linkedin.com/pulse/ask-posaidon-teaching-ai-trading-desk-what-its-own-mean-kovacevic-zcnce/).

- **The ontology** gives each term and number of the desk one definition, in Databricks Unity Catalog.
- **Ask Posaidon** is a Genie Agent that answers from those definitions. It cannot vote, trade or change anything.

![Ask Posaidon answers What was the best algorithm: london_breakout had the highest t-value, 0.87, but did not pass the back-test gate](../docs/ask_posaidon_best_algorithm.png)

*A real answer from 30 December 2026. "Best" is not "proven": no strategy passed the back-test, and Ask Posaidon says so.
It is an example, not trading advice.*

## The ontology at a glance

![The Posaidon Trading Desk domain in Databricks Discover, linked to 6 pages, 4 metric views, 1 agent, 7 certified assets and 11 other assets. The panel on the right lists the 6 pages](../docs/posaidon_ontology.png)

*The domain Posaidon Trading Desk, under **Discover** > **Ontology**. The 6 pages on the right explain the desk's terms, the 4 metric views
define its numbers, and the 1 agent is Ask Posaidon. Click a box to see what is in it.*

## What is in this folder

| File | What it is |
|---|---|
| [`metric_views.sql`](metric_views.sql) | 4 metric views and 1 plain view, in the schema `posaidon.ontology` |
| [`tags.sql`](tags.sql) | Puts the views and tables in the domain, and marks 7 of them as certified |
| [`pages.md`](pages.md) | The texts of 6 pages: Paper trade, Decision, Challenger, Voting weight, Agent accuracy, Back-test gate |
| [`genie_agent_instructions.md`](genie_agent_instructions.md) | The rules Ask Posaidon follows |

| View | Answers questions about |
|---|---|
| `paper_trading_metrics` | Win rate, pips and profit of the simulated trades, after costs |
| `agent_accuracy_metrics` | How often each voting agent's vote went the way the price moved |
| `desk_decision_metrics` | How many proposed trades the vote approved or turned down |
| `strategy_backtest_metrics` | How each strategy did on past prices, and whether it passed |
| `current_voting_weights` | How much each agent's vote counts now |

The views hold no data of their own and there is no scheduled job. They use compute only when someone asks a question.

## Set it up

You need the voting desk first: follow steps 1 to 6 of [the guide](../docs/agents_guide.md), so that there are votes and back-tests to ask about.
The files assume the default names: catalog `posaidon`, schemas `voting_desk`, `research` and `gold`. If yours differ, change them in all 4 files.

### 1. Create the views

1. Open **SQL Editor** in the left menu and start a new query.
2. Paste all of `metric_views.sql` and run all of it.
3. Check it with this query. It lists your strategies, best first:

```sql
SELECT strategy, gate, t_value, MEASURE(backtest_net_pips) AS net_pips
FROM posaidon.ontology.strategy_backtest_metrics
GROUP BY strategy, gate, t_value ORDER BY t_value DESC;
```

A metric view needs `MEASURE()` around each number.

### 2. Create the domain

1. Open **Discover** in the left menu, then the **Ontology** tab.
2. Create a domain with the display name `Posaidon Trading Desk` and a new governed tag called `posaidon_trading_desk`.
3. Run `tags.sql` in the SQL Editor. It fails if the tag does not exist yet.
4. Publish the domain. Until then only its managers can see it.

You need permission to manage domains, which workspace admins have.

### 3. Add the 6 pages

In the domain, press **Add**, then **Page**. Copy the name, synonyms, description and text from `pages.md`, and press **Publish**. Repeat for each page.

### 4. Create Ask Posaidon

1. Open **Genie Agents** in the left menu and press **New**, then **Create manually**.
2. Choose the 5 views in `posaidon.ontology`, and nothing else.
3. Press **Configure**. Under **About**, name it `Ask Posaidon`.
4. Under **Instructions**, paste `genie_agent_instructions.md` and press **Save**.
5. To list it in the domain, go back to the domain and press **Add**, then **Add asset**.

## Open Ask Posaidon

1. Open your Databricks workspace.
2. Press **Genie Agents** in the left menu, then **Ask Posaidon**.
3. Type a question and press the arrow.

Earlier questions are under the clock icon at the top. To let a colleague in, press **Share**. They need an account in your
workspace and permission to read the views. The agent is private to your workspace, so there is no public link: each reader sets up their own.

Questions to try:

- What was the best algorithm?
- How many trades did the desk turn down, and why?
- What are the current voting weights?
- What is the win rate of the paper trades?
- Which voting agent was right most often?

The last two need closed trades and scored votes. Until there are some, Ask Posaidon should say so and name no winner.

## Good to know

- **Check the answers.** It is an AI agent, so it can word something badly or pick the wrong number. **Show code** shows the query behind an answer.
- **Use Ask Posaidon, not the general Genie Code chat.** In our tests the general chat got the same questions wrong.
- **Keep the scoring rules in step.** `agent_accuracy_metrics` repeats the rules of `voting-desk/voting_desk/learn.py` and the start time `since` of
  `src/desk/43_adjust_weights.py`. If you change one, change the other.
- **After you run `metric_views.sql` again, run `tags.sql` again too.**
- Databricks changes these screens often, so a button may have moved. See its pages on
  [Ontology Manager](https://docs.databricks.com/unity-ontology/ontology-manager), [domains](https://docs.databricks.com/uc-semantics/domains)
  and [pages](https://docs.databricks.com/uc-semantics/pages).
