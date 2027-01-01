# Roadmap: 4 steps ahead

![4 rising steps: Reliable, Proven, Wider, Connected, and then a human decision about real money](images/roadmap.png)

Each step is a complete, working system, which the TOGAF® Standard calls a transition architecture. There are no dates, because the next step starts when
the checks pass. If a check later stops being true, the desk goes back a step.

**Proposed.** The checks marked * are new suggestions. The others come from the articles or the code.

## Where it stands (31 December 2026)

4 strategies look for a trade once an hour on weekdays, and 9 agents vote on each one they propose. Loss limits, a daily report and 3 watching rules are in place. All trading is on paper.
[Requirements](requirements.md): 8 met, 4 partly met, 3 not met.

## Step 1. Reliable: does it run?
- [ ] The hourly vote runs in 95% of its scheduled hours for 1 month *
- [ ] The US payrolls and CPI dates are in the calendar
- [ ] A check outside the Databricks account raises an alarm when the desk goes quiet. Closes exception X2
- [ ] A first paper trade has opened and closed, and can be explained from the records alone *

## Step 2. Proven: does it work?
- [ ] 1 strategy passes the back-test gate: 100 trades, a profit in both halves, t of at least 2. So far 4 were tested and none passed
- [ ] It then trades on paper for at least 2 weeks (Part 2) and at least 30 trades *, with a profit after costs
- [ ] The votes are shown to help: approved trades do better than refused ones *
- [ ] The same test for RAG: votes with it do better than votes without it *

## Step 3. Wider: can it grow?
- [ ] A second currency pair, see the [worked example](evolution.md#a-worked-example-adding-eurusd) *
- [ ] A loss limit across all pairs *
- [ ] The paused data sources are switched on, and 1 new family of strategies from Part 2 is tested *
- [ ] The platform has room for it, on the free quota or a paid plan *

It comes after step 2 on purpose. Making something bigger before it works only makes the problem bigger.

## Step 4. Connected: is it safe to connect?
- [ ] The risk check runs as its own service, under its own identity. Closes exception X1
- [ ] The link from Part 4 works on a broker's own paper account, and the broker's records match ours
- [ ] Every opening and closing is announced on Telegram (Part 4)
- [ ] An emergency stop has been tested in a drill *
- [ ] The platform and the price feed have terms that allow live trading. The Free Edition is for non-commercial use

## Then: a decision
A human reviews the evidence and decides about real money: yes, with the smallest stake and the loss limits unchanged, or no. Both are good answers.

*This is an engineering plan for a demonstration, not financial advice. TOGAF® is a registered trademark of The Open Group.*
