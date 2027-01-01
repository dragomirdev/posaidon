# Principles

8 rules that every design choice has to respect. Each one comes from an article in the series. A principle that the running system breaks is
recorded as an exception below.

| # | Principle | Why | What follows from it | From |
|---|---|---|---|---|
| P1 | **A human decides what goes live.** | Agreement between AI agents is not proof. | Agents write drafts. Only a person promotes a strategy or approves a draft. | Parts 1, 6 |
| P2 | **Agents advise, code enforces.** | What protects the money must behave the same way every time. | Loss limits, trade size and the vote count are plain code. No agent can argue with them. | Part 2 |
| P3 | **When in doubt, don't trade.** | A missed trade costs little. | A weak score, too few agents, stale data, a silent Challenger or a missing risk verdict all mean no trade. | Parts 2, 6 |
| P4 | **What protects must not depend on what it protects against.** | A fault in the desk must not switch off its own brake. | The risk check runs on its own, under its own identity. | Parts 2, 3 |
| P5 | **Every decision can be traced.** | A trade nobody can explain can't be improved. | Votes, reasons, evidence and strategy versions are kept. The live register is append-only. | Parts 1, 6 |
| P6 | **Use only what was known at the time.** | Otherwise a test looks better than reality. | Every document search is cut off at the moment of the decision. | Parts 5, 7 |
| P7 | **Raw data is never evidence.** | Sources send errors, gaps and stray text. | Agents and strategies read cleaned Gold data, never Bronze. | Parts 3, 5 |
| P8 | **1 meaning for each number.** | 2 definitions give 2 truths. | Measures such as win rate are defined once, in the ontology. | Part 9 |

## Exceptions

An exception is an agreed departure from a principle, with a reason and an end. The TOGAF® Standard calls this a dispensation.

| # | Breaks | What the system does today | Why it was accepted | Ends |
|---|---|---|---|---|
| X1 | P4 | The voting desk's risk check runs inside its own hourly job, under the same login. The separate app `posaidon-risk` exists in this repository but does not check these trades. | The Free Edition allows 3 apps. The trades are on paper. | Before any real money, see [step 4](roadmap.md) |
| X2 | P4 | Lakewatch, which watches the desk, runs in the same Databricks account. If the account stops, so does the watcher. | It is free, and it finds a gap at its next daily run. | When step 1 is complete, see [step 1](roadmap.md) |

*TOGAF® is a registered trademark of The Open Group.*
