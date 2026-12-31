# Risk register

The ratings are a first judgement by 1 person, for a system that trades on paper. With real money, every impact below rises.

| # | Risk | Likelihood | Impact | In place today | Still to do |
|---|---|---|---|---|---|
| K1 | No strategy has an edge, so the desk loses money slowly | High | High | Back-test gate, paper only | A strategy that passes (R6) |
| K2 | The account stops and the desk goes quiet | High | Medium | Lakebase restarts, the warehouse is switched off after use, a daily check | Reach the target (R7) and add a watcher outside the account |
| K3 | A fault in the voting job also affects its risk check | Low | High | No approved row, no trade | Move the check to its own service (X1) |
| K4 | A trade opens just before US payrolls or CPI | Medium | High | A warning on every decision | The missing dates (R4) |
| K5 | The agents agree and are wrong, because 9 voters share 1 model | Medium | Medium | A Challenger on another model family; 7 of 9 don't know the trade's direction | Measure whether the votes add anything |
| K6 | A model is retired without much warning | High | Medium | 1 setting changes the model. It happened to the first Challenger in December 2026 | Check the model list every month |
| K7 | Text in a news item or document misleads an agent | Medium | Medium | Cleaning, and limits no agent can change | Test with planted text |
| K8 | A free price feed is late, wrong or withdrawn | Medium | High | Range checks; an old bar means no proposal | A licensed feed or the broker's own |
| K9 | The Learning lab finds a winner by luck | High | Medium | A bar that rises with every draft tested, 30 trades on new prices, human approval | Keep to it |
| K10 | 1 person holds all the knowledge | High | Medium | This repository, the guides and this folder | A second person who can run it |
