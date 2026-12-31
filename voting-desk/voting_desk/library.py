"""RAG for the voting agents: each one searches central bank documents and its own past cases before it votes.

The passages come from gold.rag_chunks and their embeddings from gold.rag_vectors, both filled by src/rag/03_prepare.py. The
search is one query on the SQL warehouse, so nothing has to stay switched on between two votes, as an AI Search index does.
A search only returns what was published before the moment of the decision, and every hit is checked again here, so nothing
from the future can reach a vote.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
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


EMBEDDING_MODEL = "databricks-gte-large-en"     # the same model as in src/rag/03_prepare.py
HALF_LIFE = timedelta(days=1460)    # a light touch: 6 weeks of age only decide between statements that match about equally
CANDIDATES = 200                    # the closest passages by meaning, which are then also ranked by their words


def embedder(workspace, model: str = EMBEDDING_MODEL):
    """Turns a text into the list of numbers that stands for its meaning."""
    return lambda text: workspace.serving_endpoints.query(model, input=[text]).data[0].embedding


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def by_words(query: str, texts: list[str]) -> list[int]:
    """Positions of the texts that share words with the query, best first (BM25: rare words count for more)."""
    docs = [Counter(words(t)) for t in texts]
    sizes = [sum(d.values()) for d in docs]
    mean, n, scores = (sum(sizes) / len(sizes) if sizes else 1) or 1, len(docs), {}
    for word in set(words(query)):
        having = [i for i, d in enumerate(docs) if word in d]
        rarity = math.log(1 + (n - len(having) + 0.5) / (len(having) + 0.5))
        for i in having:
            tf = docs[i][word]
            scores[i] = scores.get(i, 0.0) + rarity * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * sizes[i] / mean))
    return sorted(scores, key=lambda i: -scores[i])


class Library:
    def __init__(self, sql, gold: str, embed):
        """`sql` runs a statement with named parameters, as SqlStore.sql does. `gold` is the schema of the passages."""
        self.sql, self.gold, self.embed = sql, gold, embed

    def search(self, query: str, now: datetime, kind: str, currency: str | None, k: int) -> list[dict]:
        until, since = int(now.timestamp()), int((now - MAX_AGE).timestamp())
        only = "AND c.currency IN (:currency, 'BOTH')" if currency else ""
        params = dict(q=json.dumps(self.embed(query)), until=str(until), since=str(since), kind=kind)
        if currency:
            params["currency"] = currency
        rows = self.sql(f"""
            WITH q AS (SELECT from_json(:q, 'array<double>') AS v)
            SELECT {', '.join('c.' + x for x in COLUMNS)}
            FROM {self.gold}.rag_chunks c JOIN {self.gold}.rag_vectors e ON e.chunk_id = c.chunk_id CROSS JOIN q
            WHERE c.event_type = :kind AND c.published_epoch BETWEEN CAST(:since AS BIGINT) AND CAST(:until AS BIGINT) {only}
            ORDER BY aggregate(zip_with(e.embedding, q.v, (a, b) -> a * b), 0D, (s, x) -> s + x)
                     / sqrt(aggregate(e.embedding, 0D, (s, x) -> s + x * x)) DESC, c.chunk_id
            LIMIT {CANDIDATES}""", **params)
        hits = [h for h in (dict(zip(COLUMNS, r)) for r in rows) if int(float(h["published_epoch"])) <= until]
        # Two rankings, by meaning and by words, joined by position (reciprocal rank fusion).
        score = {i: 1 / (60 + i) for i in range(len(hits))}
        for place, i in enumerate(by_words(query, [h["text"] for h in hits])):
            score[i] += 1 / (60 + place)
        if kind == "central_bank":      # of two similar statements the newer one counts: it may have overtaken the other
            for i, h in enumerate(hits):
                score[i] *= 0.5 ** ((until - int(float(h["published_epoch"]))) / HALF_LIFE.total_seconds())
        return [hits[i] for i in sorted(score, key=lambda i: -score[i])[:k]]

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
