# The daily voting report, built in Lakeflow Designer

Every morning you get an email that says what the [voting desk](../voting-desk/README.md) did the day before: one line per strategy,
with each agent's votes attached as a CSV file. This is the code and the steps for Part 10 of the series,
[The Morning Report I Didn't Have to Code](https://www.linkedin.com/pulse/part-10-morning-report-i-didnt-have-code-dragomir-kovacevic-ulwze/).

Lakeflow Designer is the drag-and-drop tool in Databricks. You connect blocks on a canvas, and Databricks turns them into code it can run and
schedule. It worked on the Free Edition in December 2026, under **Visual Data Prep** in the left menu.

![The flow in Lakeflow Designer: proposals, decisions and votes are joined, filtered and grouped, then saved as a table and sent as an email with a CSV file](../docs/daily_voting_report_flow.png)

## What you get

**An email.** The subject is, for example, "Posaidon voting report for Tuesday 29 December 2026". Each strategy has one line:

> london_breakout: 1 proposed, 1 voted on, 0 approved, average score -0.3, average agreement 26%

"Approved" means the vote passed, which takes a score of at least +0.35 and 60% agreement. It does not mean a trade was opened: the loss limits still
come after it, and all trades are on paper.

**A table**, `posaidon.voting_desk.daily_voting_report`, with one row per day, strategy and agent. The CSV file holds yesterday's rows of it.

| Column | Meaning |
|---|---|
| `report_date` | The day in London on which the trade was proposed |
| `strategy_name` | The strategy that proposed it, such as `london_breakout` |
| `agent` | One of the 9 voting agents. Empty if a proposal was never voted on |
| `votes` | How many final votes the agent gave, including abstentions |
| `abstained` | How many of those were abstentions |
| `avg_vote` | Its average vote, from -1 (against) to +1 (for), without abstentions |
| `avg_confidence` | Its average confidence, from 0 to 1, without abstentions |

The flow only reads the voting desk's tables. It uses no AI model when it runs, and it cannot vote or trade.

## What is in this folder

| File | What it is |
|---|---|
| `README.md` | How the flow works, and every setting you need to build it |
| [`daily_voting_report.sql`](daily_voting_report.sql) | The same report as plain SQL, if you prefer code to blocks |

The flow file itself is not here, because it holds the email address it sends to.

## Build it in Designer

You need the voting desk first, with at least one strategy proposal: follow steps 1 to 6 of [the guide](../docs/agents_guide.md).

1. Press **New** in the left menu, then **Visual data prep**. Name it `Daily voting report`.
2. Add the blocks below, in this order, and connect them as in the picture. Give each block the name in the first column.

| Block | Type | Settings |
|---|---|---|
| Proposals | Source | Table `posaidon.voting_desk.proposals` |
| Decisions | Source | Table `posaidon.voting_desk.decisions` |
| Votes | Source | Table `posaidon.voting_desk.votes` |
| Proposals with decisions | Join | Proposals and Decisions on `proposal_id`, type **Left**. A proposal without a vote stays in |
| Report fields | Prepare | 2 formulas: `report_date` = `to_date(from_utc_timestamp(created_at, 'Europe/London'))` and `strategy_name` = `split(strategy, ' ')[0]` |
| Strategy signals | Filter | **All** of: `strategy` does not start with `Trial`, and `strategy` does not start with `connection test` |
| By strategy | Aggregate | Group by `report_date`, `strategy_name`. `proposals` = COUNT DISTINCT of `proposal_id`, `decisions` = COUNT DISTINCT of `decision_id`, `approved` = `SUM(CASE WHEN outcome = 'TRADE' THEN 1 ELSE 0 END)`, `avg_score` = AVG of `score`, `avg_agreement` = AVG of `agreement` |
| Yesterday by strategy | Filter | `report_date = date_sub(to_date(from_utc_timestamp(current_timestamp(), 'Europe/London')), 1)` |
| Email text | SQL | See below |
| Final votes | Filter | `round` is equal to `2`. That is each agent's vote after the Challenger has spoken |
| Signals with votes | Join | Strategy signals and Final votes on `decision_id`, type **Left** |
| By agent | Aggregate | Group by `report_date`, `strategy_name`, `agent`. `votes` = COUNT of `agent`, `abstained` = `SUM(CASE WHEN abstained THEN 1 ELSE 0 END)`, `avg_vote` = `AVG(CASE WHEN NOT abstained THEN vote END)`, `avg_confidence` = `AVG(CASE WHEN NOT abstained THEN confidence END)` |
| Daily voting report | Output | Table `posaidon.voting_desk.daily_voting_report`, mode **Create or replace** |
| Yesterday by agent | Filter | The same condition as Yesterday by strategy |
| Notification | Notifications | Tick **Fill fields from an input table** and connect Email text to it: **Subject** from the column `subject`, **Body** from the column `body`. Tick **Attach data**, choose **CSV** and connect Yesterday by agent. Put yourself under **Subscribers** |

The SQL of the block **Email text**:

```sql
SELECT concat('Posaidon voting report for ', date_format(date_sub(to_date(from_utc_timestamp(current_timestamp(), 'Europe/London')), 1), 'EEEE d MMMM yyyy')) AS subject,
  coalesce(nullif(concat_ws('<br>', sort_array(collect_list(concat(
      strategy_name, ': ', proposals, ' proposed, ', decisions, ' voted on, ', approved, ' approved, average score ',
      coalesce(cast(round(avg_score, 2) AS STRING), 'none'), ', average agreement ',
      coalesce(concat(cast(round(100 * avg_agreement) AS INT), '%'), 'none'))))), ''),
    'No strategy proposed a trade on this day.') AS body
FROM yesterday_by_strategy
```

3. Click each block and look at its preview before you go on.
4. Press **Run all**. This saves the table **and sends the email**.

You can also describe a block in the box at the bottom of the canvas and let Databricks' AI build it. Check what it made, see below.

### Schedule it

Press **Schedule** at the top right and run it at 07:00, Tuesday to Saturday, time zone **Europe/London**. As a cron expression that is `0 0 7 ? * TUE-SAT`.
Those mornings cover Monday to Friday, when the desk works. Add an email on failure, so that a silent morning means something.

## Or run it as SQL

Paste [`daily_voting_report.sql`](daily_voting_report.sql) into the **SQL Editor** and run all of it. It builds the same table and shows the CSV rows and the email text.
It does not send an email: for that you need the Notifications block.

## Three mistakes to look out for

Designer's AI built most of our blocks from a description, and got these wrong at first. The previews showed it.

- **The filter was the wrong way round.** It kept the test trades and dropped the real ones. A Filter block has two outputs, one for rows that match and one for the rest.
- **Rejected trades were counted as approved.** `COUNT(outcome = 'TRADE')` counts every row where the test has an answer, true or false. Use the `SUM(CASE ...)` above.
- **A block was switched off.** Asked not to run the Output yet, the AI disabled it. The switch is under the gear icon of the block.

## Good to know

- **It rebuilds the whole table each time**, so a corrected decision shows up the next morning, and a missed run does no harm to the table. The email only covers yesterday.
- **Trial trades are left out**, because someone asked for them by hand and they say nothing about the strategies.
- **A few days prove nothing.** Use the report to see what the desk does, not to pick a best agent. [Ask Posaidon](../ontology/README.md) has the scored results.
- Databricks changes these screens often. See its pages on [building a flow](https://docs.databricks.com/aws/en/designer/build-transformation) and
  [the blocks](https://docs.databricks.com/aws/en/designer/built-in-operators).

This is a demonstration on paper trades, not financial advice.
