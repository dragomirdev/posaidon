# Requirements

The rule register in Part 1 (TR-001 to TR-008) covers the trading rules. This list covers the system around them. The status is from 31 December 2026.

**Met**: built, and the check named here exists. **Partly**: built, with a known gap. **Not met**: missing or failing.

## What it must do

| # | Requirement | How it is met or checked | Status |
|---|---|---|---|
| R1 | No paper trade without a passed vote: a score of at least +0.35, 60% agreement and 5 agents with fresh data | [`decide.py`](../voting-desk/voting_desk/decide.py); a Lakewatch rule checks it once a day | Met |
| R2 | The 1%, 2% and 3% daily loss limits are applied before a paper trade opens | [`risk_service.py`](../app_risk/risk_service.py); no approved row in `risk_check`, no trade | Met |
| R3 | The risk check runs separately from the desk | Built as the app `posaidon-risk`, but the voting desk checks inside its own job | Not met, exception X1 |
| R4 | No trade within 15 minutes of a high-impact event | [`decide.py`](../voting-desk/voting_desk/decide.py). The US payrolls and CPI dates are missing while their collector is paused | Partly |
| R5 | Only a human approves a strategy draft | The notebook [`approve_draft`](../voting-desk/approve_draft.py) | Met |
| R6 | A strategy passes the back-test gate before real money: 100 trades, a profit in both halves, t of at least 2 | [`backtest.py`](../voting-desk/strategy_desk/backtest.py). All 4 were tested, none passed | Not met |

## How well it must do it

| # | Quality | Requirement | How it is met or checked | Status |
|---|---|---|---|---|
| R7 | Availability | The hourly vote runs in at least 95% of its scheduled hours in a month. *Proposed target* | From 29 December 00:00 to 31 December 04:00 UTC it ran in 30 of 53 hours | Not met |
| R8 | Monitoring | A failed or missing vote is noticed within a day | A daily Lakewatch rule, in the same account as the desk | Partly, exception X2 |
| R9 | Recovery | The hourly jobs recover from a stop without help | They switch Lakebase back on if it was left disabled (since 31 December). The nightly job and the apps do not | Partly |
| R10 | Traceability | Every vote is stored with its reason and evidence | Tables `votes` and `decisions`; database triggers block changes to the Lakebase register | Met |
| R11 | Integrity | A search never returns text published after the decision | Filter in [`library.py`](../voting-desk/voting_desk/library.py); leak test in [`06_evaluate.py`](../src/rag/06_evaluate.py) | Met |
| R12 | Data quality | Agents see only checked data, and abstain when it is stale | [`refine_bronze.py`](../intelligence-desk/refine_bronze.py); refused rows are kept with the reason | Met |
| R13 | Security | No password or key in the code | Databricks secrets, and Lakebase tokens that last 1 hour | Met |
| R14 | Safety | The desk cannot reach a real broker | Only a paper broker is connected | Met |
| R15 | Cost | Everything fits in the Free Edition's daily quota | Hourly runs, 1 small warehouse that is switched off after use. The account stopped on 2 nights; the quota is the likely cause, not a confirmed one | Partly |

**8 are met, 4 partly and 3 are not.** The open ones set the order of the [roadmap](roadmap.md).
