# Evolution: what can be added, and how

## Building blocks

The TOGAF® Standard separates what a block must do (an architecture building block) from the product that does it today (a solution building block).
The left column stays. The middle one may change.

| The block, and what it must do | Today | What could come next | Where to change it |
|---|---|---|---|
| **Price feed**: checked hourly bars | Yahoo Finance | A licensed feed, or the broker's own | [`sources.py`](../intelligence-desk/intelligence_desk/sources.py) and [`prices.py`](../intelligence-desk/intelligence_desk/prices.py) for the voting desk, `_fetch_custom()` in [`10_bars_ingest.py`](../src/desk/10_bars_ingest.py) for the decision cycle |
| **Facts**: dated evidence for each topic | 9 data agents, 11 free sources | US oil stocks, US release dates and GDELT news: written, but paused | [`sources.py`](../intelligence-desk/intelligence_desk/sources.py) |
| **Strategy**: a signal with entry, stop and target | 4 rule-based strategies | Carry, momentum after data surprises, correlation (Part 2) | [`strategies.py`](../voting-desk/strategy_desk/strategies.py), or a draft from the Learning lab |
| **Voter model**: a score, a confidence and its evidence | GPT OSS 120B, and Qwen3-Next 80B as the Challenger | Any other model that Databricks serves | The top of [`agents.py`](../voting-desk/voting_desk/agents.py) |
| **Risk check**: approve, reduce or refuse | A module inside the voting job | Its own service | [`app_risk/`](../app_risk) |
| **Broker**: execute an order, report the fill | A paper broker | A broker's own paper account | The `Broker` class in [`broker.py`](../src/desk/broker.py) |
| **Watcher**: notice what must never happen | 3 Lakewatch rules | A check outside the account | [`lakewatch/`](../lakewatch) |

1 thing is fixed on purpose: the voting desk refuses every pair except GBP/USD, because it has evidence for no other. A second pair is a real change, shown below.

## 3 sizes of change

Phase H of the ADM sorts changes by how much of the architecture they touch. For Posaidon:

| Size | Example | What it needs |
|---|---|---|
| **Simplify**: the same result for less | Switching the SQL warehouse off after each hourly run (31 December 2026) | A line in the [decision log](decisions.md) |
| **Extend**: more from what is there | A new data source, strategy or currency pair | Check the principles, add requirements, run it on paper, then log the decision |
| **Redesign**: a different structure | Moving the live session to Lakebase (Part 6) | A new turn of the wheel, from the vision onwards |

An idea that breaks a [principle](principles.md) is refused, or it becomes an exception with a reason and an end.

## A worked example: adding EUR/USD

*Not built. It shows how the wheel turns an idea into a list of work.*

| Phase | The question | What it adds |
|---|---|---|
| A | Why? | To test whether the desk works beyond 1 pair |
| B | Which rules change? | A loss limit across both pairs, because both depend on the dollar |
| C, data | What must we know? | Euro-area rates, inflation and jobs, in Silver and Gold |
| C, applications | Who uses it? | New instructions for the voters, and a pair column in the reports |
| D | Can the platform carry it? | Up to twice the model calls, in a free quota that is already tight |
| E and F | In which order? | Data, back-test, votes without trades, then paper trades |
| G | How do we know it behaves? | The Lakewatch rules cover both pairs |
| H | What did we learn? | A decision: keep it, change it or remove it |

The answer to D is why this waits for [step 3](roadmap.md).

*TOGAF® is a registered trademark of The Open Group.*
