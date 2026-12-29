# Intelligence Desk: 9 agents, one Bronze table

Each agent collects one topic from public sources and adds it to `posaidon.bronze.intelligence_raw`.

| Agent | Sources |
|---|---|
| market_sentiment | Yahoo Finance: VIX, US dollar index, S&P 500, FTSE 100, gold. CFTC trader positions. *Paused: GDELT news tone* |
| news | BBC Business feed. *Paused: GDELT world news search* |
| government_fiscal | HM Treasury on GOV.UK, US presidential documents, US debt, UK public finances (ONS) |
| oil_energy | Yahoo Finance: Brent, WTI, US and Dutch gas. FRED Brent spot. *Paused: EIA US crude stocks* |
| monetary_policy | FRED: Fed target range, Fed funds, 2 and 10-year yields, ECB rate. Bank Rate and SONIA. Fed and Bank of England feeds |
| employment | BLS: unemployment, payrolls, earnings, job openings. FRED jobless claims. ONS: unemployment, employment, pay |
| inflation | BLS: CPI, core CPI, PPI. FRED: PCE, core PCE. ONS: CPI, core CPI |
| event_calendar | FOMC and Bank of England decision dates, ONS release dates. *Paused: US release dates (payrolls, CPI)* |
| market_regime | GBP/USD hourly bars from Yahoo, turned into a 4-hour label: trending, ranging, volatile or quiet |

These agents are collectors: plain code, no AI model and no model cost. The voting and reasoning
described in Part 2 would read this table and come on top.

## Try it without Databricks

    pip install -r requirements.txt
    python run_agent.py --agent all --local ./out

## Run it from a notebook

Open `load_bronze` in a Databricks Git folder and press **Run all**. The [guide](../docs/agents_guide.md) shows every screen.

## Deploy to Databricks with the CLI

You need the Databricks CLI, a signed-in workspace and an existing catalog (`posaidon` by default).

    databricks bundle validate
    databricks bundle deploy -t dev
    databricks bundle run intelligence_market -t dev
    databricks bundle run intelligence_macro -t dev
    databricks bundle deploy -t prod        # turns the schedules on

Another catalog or schema: add `--var schema=mycatalog.bronze`.
Schedules (London time): the 4 market agents hourly; the 5 macro agents at 07:15, 07:45, 13:15,
13:45, 19:15 and 19:45 on weekdays.

**Free Edition** limits outbound internet to a list of trusted sites. All the sources that are switched on
answered from a Free Edition workspace in December 2026. A blocked source shows up as an error in
`intelligence_runs` and does not stop the rest. On other editions, a workspace network policy may need the
source hosts added.

## Paused sources

Everything runs free of charge and without sign-up, except 4 sources that are in the code but switched off:

| Source | Why it is paused | What you need first |
|---|---|---|
| `us_crude_stocks` | needs a key | free `EIA_API_KEY` from https://www.eia.gov/opendata/ |
| `us_release_dates` | bls.gov blocks automated callers with no contact | your email as `BLS_CONTACT_EMAIL` |
| `gdelt_news`, `gdelt_tone` | free, but refuses frequent callers | nothing; expect some refusals |

`us_crude_stocks` and `us_release_dates` have not been tested with a real key or email.
While `us_release_dates` is paused the calendar does NOT know the payrolls and CPI dates, so it cannot
protect a trade from them.

Switch sources on by name (on Linux and Mac):

    EIA_API_KEY=... python run_agent.py --agent oil_energy --local ./out --enable us_crude_stocks
    databricks bundle deploy -t prod --var enable=us_crude_stocks

For several, join the names with `+`, as in `enable=gdelt_news+gdelt_tone`. The run log lists what was paused each time.

### Keys on Databricks

    databricks secrets create-scope intelligence-desk
    databricks secrets put-secret intelligence-desk EIA_API_KEY         # free: eia.gov/opendata
    databricks secrets put-secret intelligence-desk BLS_CONTACT_EMAIL   # sent to bls.gov with each calendar request
    databricks secrets put-secret intelligence-desk BLS_API_KEY         # free: higher BLS daily limit

## The tables

`intelligence_raw` holds one row per fact: `agent, source, series_id, record_key, region, observed_at,
value, unit, title, url, payload` (the source's data as JSON), `run_id, ingested_at, record_id`.

- Running an agent twice adds nothing. A revised figure is added as a new row and the old one stays.
- For back-tests filter on `ingested_at`, which is when the desk first knew the figure. `observed_at` is
  the period it describes, and using it would leak the future into the past.
- A cancelled or moved event keeps its old row, so take event dates from the latest run that saw them.
- News text comes from strangers. Treat it as data, never as instructions to an AI.

`intelligence_runs` holds one row per agent run: `ok`, `partial` or `failed`, with the error of each
source and the list of paused ones. Use it for the Part 2 rule that a stale feed abstains.

## Lakebase

Bronze lives in Delta. If an app or agent needs fast row lookups, publish a cleaned Silver or Gold table
to Lakebase Postgres as a synced table:
https://docs.databricks.com/aws/en/oltp/projects/sync-tables

## Before real money depends on it

- Yahoo has no official public API. This endpoint can change or refuse calls, and its terms may not
  cover your use. Take trading prices from your broker instead.
- There are no consensus forecasts here, so "surprise versus consensus" needs a paid calendar source.

## Tests

    python -m pytest -q
    python tests/check_delta.py     # real local Delta table; needs Java, pyspark, delta-spark
