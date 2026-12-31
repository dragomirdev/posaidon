# Lakewatch: 3 rules that watch the trading desk

The code and steps for Part 11 of the series, [Who Watches the Trading Desk?](https://www.linkedin.com/pulse/part-11-who-watches-trading-desk-dragomir-kovacevic-wctpe/).

[Lakewatch](https://docs.databricks.com/aws/en/lakewatch/) is Databricks' security monitoring tool. It runs detection rules written in SQL and
raises an alert when a rule finds something. It is in Beta, and it worked on the Free Edition in December 2026.

![Who Watches the Trading Desk? An eye at the centre of a radar screen with trades, weights and missed votes](images/cover.png)

## The rules

| Rule | It raises an alert when | Severity |
|---|---|---|
| [`posaidon_trade_without_approval`](rules/posaidon_trade_without_approval.yaml) | a paper trade was opened with no approved vote behind it | Critical |
| [`posaidon_weight_changed_by_hand`](rules/posaidon_weight_changed_by_hand.yaml) | an agent's voting weight changed outside the nightly Learning lab, or by more than it allows | High |
| [`posaidon_hourly_vote_missing`](rules/posaidon_hourly_vote_missing.yaml) | the hourly voting job failed or never started | High |

All 3 run once a day, at 04:48 UTC. They only read. They cannot stop a trade or change a weight.

![The Lakewatch alerts page with 3 open alerts: 2 from the fire drill and 1 real outage with 20 signals](images/alerts.png)

The third alert was real. It found most of this outage, which we also drew hour by hour:

![The voting job from 29 to 31 December: 30 hours ran, 18 failed and 5 never started](images/outage-hours.png)

## Set it up

1. A workspace admin switches on Lakewatch on the **Previews** page. Then open it from the app icon at the top right and follow the guided setup.
   The Recommended setup makes everyone in the workspace a Lakewatch admin, so choose Custom for anything shared.
2. In [`01_watch_views.sql`](01_watch_views.sql), replace `YOUR_JOB_ID` with the id of your hourly voting job. Run the file in the SQL Editor.
3. In Lakewatch, open **Detection rules** > **Create detection rule** > **Scheduled rule** > **Edit as YAML**.
4. Paste a file from [`rules`](rules), replace `YOUR_WAREHOUSE_ID` with the id of your SQL warehouse, and press **Create rule**. Repeat for the others.

A new rule runs once straight away, then on its schedule.

## Hold a fire drill

[`02_fire_drill.sql`](02_fire_drill.sql) adds 1 fake trade and 1 fake weight change to 2 drill tables. The live tables are not touched. The views mark
these rows with `is_drill = true`. Run it before you create the rules, or within a day of their next run, and check that both alerts appear.

## Good to know

- **The watcher shares the desk's quota.** If the free quota runs out, the rules stop too. They look back a day and 3 hours, so they report the
  gap at the next run, not while it happens.
- **It sends no email.** Alerts appear in Lakewatch and can be exported to Jira, ServiceNow, Tines or a webhook.
- **A reason is only text.** Someone who writes "Learning lab:" as the reason and keeps the change within the limits gets past the weight rule.
- **Check what the AI says.** Genie counted the hours correctly, but [said the outage was not fixed](images/genie.png) when it was. An alert holds
  only the bad hours.
- **"Failed" does not always mean "no vote".** The job also fails when the votes are saved but the paper trading step cannot reach its database.

This is a demonstration on paper trades, not financial advice.
