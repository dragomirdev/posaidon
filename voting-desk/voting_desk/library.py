"""RAG for the voting agents: each one searches central bank documents and its own past cases before it votes.

The passages come from the AI Search index on posaidon's gold.rag_chunks. A search only returns what was published before the
moment of the decision, and every hit is checked again here, so nothing from the future can reach a vote.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .evidence import clean

MAX_AGE = timedelta(days=100)       # an older statement has been overtaken by later ones
PASSAGE = 1500                      # characters of a document an agent gets to read
CASE_PREFIX = "case_"               # the event_type of an agent's own past votes, as in src/rag/03_prepare.py
CASES = 3
COLUMNS = ["chunk_id", "text", "published_epoch", "source"]
BANKS = {"boe": "Bank of England", "fed": "Federal Reserve"}

# Each agent's own questions: currency, and what to look for.
QUESTIONS = {
    "monetary_policy": [("GBP", "Monetary Policy Committee decision on Bank Rate, vote split and guidance on future rates"),
                        ("USD", "Federal Open Market Committee decision on the federal funds rate and guidance on future rates")],
    "inflation": [("GBP", "outlook for UK CPI inflation, services prices and pay growth"),
                  ("USD", "outlook for US inflation, PCE and core prices")],
    "employment": [("GBP", "UK labour market, unemployment, vacancies and wage growth"),
                   ("USD", "US labor market, payrolls, unemployment and wage growth")],
    "government_fiscal": [("GBP", "UK government borrowing, budget, fiscal policy and gilt market"),
                          ("USD", "US fiscal policy, federal debt, tariffs and trade policy")],
    "oil_energy": [("GBP", "effect of oil and gas prices on UK inflation"),
                   ("USD", "effect of energy and oil prices on US inflation")],
    "market_sentiment": [("GBP", "financial market conditions, risk appetite, equity prices and sterling"),
                         ("USD", "financial conditions, asset prices, risk and the dollar")],
}
NO_LIBRARY = {"event_calendar"}     # it only compares dates, which code does better


class Library:
    def __init__(self, workspace, index: str):
        self.w, self.index = workspace, index

    def search(self, query: str, now: datetime, kind: str, currency: str | None, k: int) -> list[dict]:
        until, since = int(now.timestamp()), int((now - MAX_AGE).timestamp())
        filters = {"published_epoch <=": until, "published_epoch >=": since, "event_type": [kind]}
        if currency:
            filters["currency"] = [currency, "BOTH"]
        r = self.w.vector_search_indexes.query_index(self.index, COLUMNS, query_text=query, query_type="HYBRID",
                                                     num_results=k, filters_json=json.dumps(filters))
        names = [c.name for c in r.manifest.columns]
        hits = [dict(zip(names, row)) for row in (r.result.data_array or [])]
        return [h for h in hits if int(float(h["published_epoch"])) <= until]

    def lines(self, agent: str, facts: str, now: datetime) -> list[str]:
        """Extra evidence for one agent. `facts` is what it is about to judge, to find its most similar past cases."""
        if agent in NO_LIBRARY:
            return []
        out, seen = [], set()
        for currency, question in QUESTIONS.get(agent, []):
            for h in self.search(question, now, "central_bank", currency, 2):
                if h["chunk_id"] not in seen:
                    seen.add(h["chunk_id"])
                    out.append(f"LIBRARY [{BANKS.get(h['source'], h['source'])}, {_day(h)}, passage {h['chunk_id'][:8]}] "
                               f"{clean(h['text'], PASSAGE)}")
        for h in self.search(facts[:1500], now, CASE_PREFIX + agent, None, CASES):
            out.append(f"PAST CASE [passage {h['chunk_id'][:8]}] {clean(h['text'], PASSAGE)}")
        return out


def _day(hit: dict) -> str:
    return f"{datetime.fromtimestamp(int(float(hit['published_epoch'])), timezone.utc):%Y-%m-%d}"
