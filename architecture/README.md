# Architecture: a TOGAF® picture for a team of 1

The architecture of Posaidon, organised by the Architecture Development Method (ADM) of the
[TOGAF® Standard, 10th Edition](https://www.opengroup.org/togaf). It goes with Part 12 of the series. It shows how small an enterprise architecture can be
and still be useful, and it steers what is added to the system next.

![The ADM drawn as a wheel, with the parts of the series on their phases](images/adm-wheel.png)

## The files

| File | What it answers | Read it when |
|---|---|---|
| [principles.md](principles.md) | Which rules does every choice respect? | something new is proposed |
| [requirements.md](requirements.md) | What must the system do, and how well? | something is built or tested |
| [evolution.md](evolution.md) | What can be swapped or added, and how? | there is a new idea |
| [roadmap.md](roadmap.md) | What comes next, and what must be true first? | a step is finished |
| [decisions.md](decisions.md) | What was decided, and why? | someone asks "why is it like this?" |
| [risks.md](risks.md) | What could go wrong? | once a month |

## The picture

Each part of the series has 1 home, the phase it says most about. Many touch others too.

| ADM phase | What it settles | In Posaidon | Home of |
|---|---|---|---|
| Preliminary | Principles, roles and how the work is governed | Agents advise, code enforces, a human decides | Part 1 |
| A: Architecture Vision | The goal and the whole picture on 1 page | The system diagram and what it is for | Start Here |
| B: Business Architecture | Roles, processes and rules | The desks, the vote, the loss limits and the daily review | Part 2 |
| C: Information Systems, data | What is stored, where, and what it means | Lakehouse, Lakebase, the RAG library and the ontology | Parts 5, 6, 7 and 9 |
| C: Information Systems, applications | The applications and how they connect | The link to the broker (target design), the dashboard and the morning report | Parts 4, 8 and 10 |
| D: Technology Architecture | The platform everything runs on | Databricks, tool by tool | Part 3 |
| E: Opportunities & Solutions | What to add, and why | [evolution.md](evolution.md) | Part 12 |
| F: Migration Planning | In which order | [roadmap.md](roadmap.md) | Part 12 |
| G: Implementation Governance | Does what runs match the design? | The 3 Lakewatch rules | Part 11 |
| H: Architecture Change Management | How new ideas get in safely | The 3 sizes of change in [evolution.md](evolution.md) | Part 12 |
| Requirements Management, at the centre | The requirements behind every phase | 8 trading rules in Part 1, and 15 in [requirements.md](requirements.md) | Parts 1 and 12 |

## Scaled to 1 person

The TOGAF® Standard expects to be tailored. This is the tailoring:

| Kept | Made smaller | Left out until there is a team |
|---|---|---|
| Principles, requirements, building blocks, roadmap, decision log | The architecture board becomes a monthly review by 1 person (proposed). Compliance reviews become 3 automatic rules, run once a day | Architecture contracts, a stakeholder map, a capability assessment |

The picture describes the system as it runs in December 2026. It is not a full set of TOGAF® deliverables, and The Open Group has not reviewed it. Posaidon trades on paper only.

## Trademark

TOGAF® is a registered trademark of The Open Group. This folder is independent and is not endorsed by The Open Group. The descriptions and the wheel are my own.

*For demonstration only, not financial advice.*
