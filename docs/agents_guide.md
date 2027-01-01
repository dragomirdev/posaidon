# The 9 data agents and the 9 voting agents: where to go and what to do

This is the code for the Intelligence Desk in Part 2 of the series, [When the AI Agents Agree, I Review at the End of the Day](https://www.linkedin.com/pulse/when-ai-agents-agree-i-review-end-day-dragomir-kovacevic-rsoce/). It comes in two halves:

| Folder | What it is | Uses AI? | Where you see it in Databricks |
|---|---|---|---|
| [`intelligence-desk/`](../intelligence-desk) | 9 agents that collect public data into one Bronze table, and a step that cleans it into Silver and Gold | No, plain code | **Jobs & Pipelines**, and the tables in **Catalog** |
| [`voting-desk/`](../voting-desk) | 9 AI agents that read the cleaned facts, search a library of documents and vote on a GBP/USD trade, and 4 strategies that propose trades | The votes do, with open models hosted by Databricks. The strategies are plain rules | A notebook, or an app on the **Agents** page |

They can be used on their own, and they do not feed the Posaidon decision cycle. Neither half can place a real order. The steps below end with a vote. Taking approved trades on to the paper broker is an extra setup, described under [Paper trades](../voting-desk/README.md#paper-trades).

**The order matters:** load the data (steps 1 to 4) before you ask for a vote (step 5). An agent whose data is out of date abstains, and with fewer than 5 agents voting there is no trade.

The screen names below are from December 2026.

## Step 1. Get the code into Databricks

1. In the Databricks sidebar click **Workspace** and open your home folder.
2. Click **Create** > **Git folder**.
3. Paste `https://github.com/dragomirdev/posaidon.git`, choose **GitHub** and click **Create Git folder**.

To get a newer version later, open the folder, click the branch name (**main**) next to its name, then **Pull**.

Running a notebook makes Databricks mark it as changed, and the pull can then fail. If it does, open the **⋮** menu next to the changed files in the same window, discard the changes, and pull again. This also removes any edits of your own to those files.

## Step 2. Load the Bronze table

1. In the Git folder open `intelligence-desk`, then the notebook `load_bronze`.
2. The data goes to `posaidon.bronze`. The catalog `posaidon` must already exist: create it under **Catalog** > **+** if needed. To use another catalog or schema, see the note below.
3. Choose **Serverless** compute and press **Run all**.

> **The settings boxes appear at the top of a notebook after its first run.** To change a setting before that, press ▶ on the cell that starts with `dbutils.widgets`, fill in the boxes, then press **Run all**.

Each agent prints one line: its status, the rows it fetched and the new rows. Running it again adds only new or revised figures.

**Then clean it.** Open the notebook `refine_bronze` in the same folder and press **Run all**. It checks and cleans the new rows into Silver, builds the facts the voting agents read in Gold, and prints how many rows it refused and why. If you have set up Lakebase, fill in `lakebase_host` and `lakebase_endpoint` to keep a live copy there. The voting agents never read Bronze.

## Step 3. Check the data

- **Catalog** > `posaidon` > `bronze` > `intelligence_raw` holds the raw data, one row per fact.
- `silver` > `intelligence_facts` holds the cleaned facts, and `intelligence_rejected` the refused ones with the reason.
- `gold` > `agent_facts` holds the lines each voting agent reads.
- `intelligence_runs`, in the same place, is the log: one row per agent run, with the error of each source that failed.

In the **SQL Editor**:

```sql
-- the last run of each agent
SELECT agent, status, records_new, errors, paused, finished_at
FROM posaidon.bronze.intelligence_runs
QUALIFY row_number() OVER (PARTITION BY agent ORDER BY finished_at DESC) = 1;
```

`ok` means every source answered, `partial` means some did, and `failed` means none did.

## Step 4. Refresh it on a schedule

1. Open `load_bronze` and click **Schedule** at the top right.
2. Choose **Advanced**, tick the cron option and enter `0 10 * ? * MON-FRI`. Set the time zone to **Europe/London**. This runs at 10 minutes past every hour on weekdays.
3. Under **More options** > **Parameters** add `agents` with the value `auto`.
4. Add your email for failures, then click **Create**.
5. Open the new job under **Jobs & Pipelines**, click **Tasks** > **Add task** > **Notebook**, choose `refine_bronze`, and let it depend on the first task. It takes about a minute.

`auto` runs the 4 market agents every hour, and the 5 macro agents only at 07:10, 14:10 and 19:10. The US statistics office allows 25 free requests a day, and running all 9 every hour would exceed that.

The job appears under **Jobs & Pipelines**, where you can pause it or press **Run now**. Hourly runs use some of the Free Edition compute allowance.

If you prefer the command line, `intelligence-desk/` is also a Databricks bundle with two scheduled jobs. See [its README](../intelligence-desk/README.md). Use one method, not both.

## Step 5. Ask the 9 AI agents for a vote

1. In the Git folder open `voting-desk`, then the notebook `ask_the_desk`.
2. Press **Run all**. The first run asks about a **long** trade, and a vote usually takes under a minute.
3. To ask about a **short** trade, change the `direction` box at the top and press **Run all** again. If you changed the schema in step 2, change `gold` to match.

Databricks may warn that a core Python package changed. That is the update of `databricks-sdk`, which the desk needs.

You get the decision, the score, and each agent's vote with its reason. A trade needs a score of at least +0.35 and 60% of the voting weight in agreement. The rules are explained in [the voting desk README](../voting-desk/README.md).

Every vote is saved. To read them again:

```sql
SELECT decided_at, direction, outcome, score, reason
FROM posaidon.voting_desk.decisions ORDER BY decided_at DESC;

SELECT agent, round, vote, confidence, abstained, reason
FROM posaidon.voting_desk.votes
WHERE decision_id = '<decision_id from the decisions table>' ORDER BY round, agent;
```

## Step 6. Let the strategies propose trades

In step 5 you choose the direction. Here 4 rule-based strategies look for a trade themselves, and the agents vote on it.

1. In `voting-desk` open the notebook `propose_and_vote`.
2. Press **Run all**, a few minutes after an hour closes on a weekday and after `refine_bronze`. The first run also back-tests the strategies and saves the result in `strategy_reviews`.
3. About once a month, set the `review` box to `yes` for one run to repeat the back-test.

Most runs find no signal, which is normal. A signal older than 1 hour is dropped.

To run it every hour, click **Schedule** as in step 4 and enter the cron `0 20 * ? * MON-FRI`, time zone **Europe/London**. That is 10 minutes after the Bronze load. Leave `review` on `no`.

If you also run posaidon itself, its nightly job scores every decision and vote against the price 1 and 4 hours later, in `posaidon.research.decision_outcome`. It then gives the agents that were right a little more voting weight. [The voting desk README](../voting-desk/README.md#the-learning-lab-adjusts-the-weights) explains the limits.

The same job ends with the 5 Learning lab agents, which suggest one change and one new strategy a night. To use one, open the notebook `approve_draft` in `voting-desk`, press **Run all** to see the drafts, then enter a `draft_id`, choose **approve** and run it again. [How a draft is judged](../voting-desk/README.md#the-5-learning-lab-agents).

**None of the 4 strategies passed its back-test.** Their proposals still go to the vote, labelled as not passed, so treat them as paper trades only. The rules and results are in [the voting desk README](../voting-desk/README.md#the-strategy-desk).

## Step 7. Optional: put the agents on the Agents page

This installs the voting desk as an app with its own web page.

> **The Free Edition allows 3 apps, and the full Posaidon desk already uses 3** (`posaidon-risk`, `posaidon-desk-mcp` and `posaidon-rag-mcp`). With all three installed there is no slot left, so stay with the notebook in step 5. Do not remove `posaidon-risk` to make room: the desk does not trade without it.

1. If you use other schemas, put them in `voting-desk/app.yaml`.
2. Open the notebook `install_app` in `voting-desk` and press **Run all**. It takes a few minutes and prints the app's address.
3. Open the address. Databricks asks once for permission: read it, then press **Authorize**.
4. Ask about a long or a short trade. This is an answer to a long trade, which the agents turned down:

   ![Voting desk app after Ask about a long trade: NO TRADE, score -0.48 where +0.35 is needed, agreement 20% where 60% is needed, then the Challenger and the first votes](voting_desk_long_trade.png)

   [How to read this answer](../voting-desk/README.md#example-asking-about-a-long-trade).

It is listed as one app, `agent-bricks-voting-desk`, on the **Agents** page and under **Compute** > **Apps**. On the Free Edition it stops after 24 hours: open its page and press **Start**.

## Step 8. Optional: ask questions with Ask Posaidon

Ask Posaidon is a Genie Agent that answers questions about the votes, back-tests and paper trades in plain English. [The ontology README](../ontology/README.md) shows how to set it up and open it. It needs no app slot.

## Step 9. Optional: get a daily report by email

[The daily voting report](../voting-report/README.md) is a Lakeflow Designer flow that emails you each morning what the strategies proposed and how the agents voted. It needs no app slot.

## Switch on the paused data sources

Four sources are in the code but switched off:

| Name | What you need |
|---|---|
| `us_crude_stocks` | A free `EIA_API_KEY` from [eia.gov/opendata](https://www.eia.gov/opendata/) |
| `us_release_dates` | Your email as `BLS_CONTACT_EMAIL`. It is sent to bls.gov with each request |
| `gdelt_news`, `gdelt_tone` | Nothing, but the service refuses frequent callers |

For the GDELT sources, put `gdelt_news+gdelt_tone` in the notebook's `enable` box. The two that need a key read it from a Databricks secret, which [the README](../intelligence-desk/README.md#keys-on-databricks) sets up for the bundle. Never write a key in a notebook or commit it to Git.

**While `us_release_dates` is off, the agents do not know the US payrolls and CPI dates,** so they cannot avoid a trade around them.

## If something goes wrong

| What you see | What to do |
|---|---|
| Status `partial` | One source did not answer. Read `errors` in `intelligence_runs`. The other sources were saved |
| Connection errors for one site | Your workspace may block it. The Free Edition allows only trusted sites |
| "no GBP/USD price or regime in Gold" | Run `load_bronze` and then `refine_bronze`, and check that `gold` points at the same schema |
| "RAG did not answer" in the warnings | The passages or their vectors are missing, or the embedding model did not answer. The agents voted on their facts alone. See the next row to set it up |
| You have no RAG passages yet | Follow [section 10 of the README](../README.md#10-the-rag-layer-part-7), steps 1 to 3, without the index. The votes work without it |
| Many agents abstain | Their data is out of date. Run `load_bronze` with `agents` set to `all`, then `refine_bronze` |
| The vote is refused at a weekend | The FX market is closed. This is intended |
| The app does not open | It has probably stopped after 24 hours. Press **Start** on its page |
| Creating the app fails | Check for a free app slot under **Compute** > **Apps** |

## Before you rely on it

This is a demonstration, not financial advice. No strategy passed its back-test, the voting thresholds have not been back-tested, the AI agents can misread evidence or lean the other way on a second run, and Yahoo prices are for study only. The full disclaimer is in the [main README](../README.md#15-disclaimer-and-trademarks).
