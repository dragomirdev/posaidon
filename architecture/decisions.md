# Decision log

The decisions that shaped the system, collected from the articles and the commit history. Dates are when the decision was published or committed.

| # | Date (2026) | Decision | Why | What it costs | Where |
|---|---|---|---|---|---|
| D1 | 17 Dec | A human makes the final decision on rules | 2 agreeing AI agents can both be wrong | Slower | Part 1 |
| D2 | 18 Dec | Disagreement means no trade, not a question to the human | The human had become the bottleneck | Missed trades | Part 2 |
| D3 | 18 Dec | Loss limits are plain code, outside the strategies | No agent and no strategy version can loosen them | Less flexible | Part 2 |
| D4 | 18 Dec | 1 platform, Databricks, for data, agents and reports | 1 set of permissions and 1 audit trail | Everything stops together | Part 3 |
| D5 | 23 Dec | Live session in Lakebase, history in Delta tables | Many small writes need a transactional database | 2 stores and a nightly copy | Part 6 |
| D6 | 23 Dec | Every search has a cut-off time | Back-tests must not see the future | Every document needs a reliable date | Part 7 |
| D7 | 27 Dec | The risk service becomes its own app | The desk must not be able to skip its own check | 1 of the 3 free app slots | `9cf914f` |
| D8 | 29 Dec | The voting desk checks risk inside its own job | No free app slot | Breaks principle P4, see exception X1 | `3fb72af` |
| D9 | 29 Dec | The desk runs hourly, not every 5 minutes | 5-minute runs could use up the free compute | Exits are found up to an hour late | `c029f3e` |
| D10 | 29 Dec | Voting weights move by at most 0.05 a day, between 0.5 and 1.5 | Lucky votes must not take over | It takes weeks to learn anything | `9518206` |
| D11 | 29 Dec | The Learning lab writes drafts, a human approves them | Many tries always produce a lucky winner | Someone has to read them | `0290dbb` |
| D12 | 29 Dec | Agents and strategies read Gold, never Bronze | Nobody should vote on uncleaned data | If cleaning fails, nothing is proposed | `81075ae`, `81407b6` |
| D13 | 31 Dec | The hourly jobs switch Lakebase back on themselves | After a stop it stayed off, and no paper trade could open | The cause of the stop remains | `0a13d41` |
| D14 | 31 Dec | Lakewatch checks 3 rules once a day | A silent desk looks like a desk with nothing to trade | It shares the account it watches, see exception X2 | `eb2a63c` |

To add one: write the decision, the reason and the cost in 1 line each. A decision that is replaced stays in the list, with a note.
