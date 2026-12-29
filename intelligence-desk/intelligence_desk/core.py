"""Shared pieces: the Bronze record, the HTTP client and the agent base class."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

import requests

CLIENT = "Mozilla/5.0 (compatible; intelligence-desk/1.0)"   # says plainly that we are a program
# Bookkeeping fields that change on old rows without the figure changing.
NOT_A_REVISION = {"updateDate", "latest"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Record:
    """One row of the Bronze table. `payload` keeps the source's own data untouched."""

    source: str                       # e.g. "fred", "yahoo"
    series_id: str                    # e.g. "UNRATE", "GBPUSD=X", "press_monetary"
    record_key: str                   # unique within source + series, e.g. the observation date
    payload: dict[str, Any]
    region: str | None = None         # "US", "UK", "EU", "GLOBAL"
    observed_at: datetime | None = None   # period or moment the data describes
    value: float | None = None
    unit: str | None = None
    title: str | None = None
    url: str | None = None
    # Filled in by the runner:
    agent: str = ""
    run_id: str = ""
    record_id: str = ""
    ingested_at: datetime | None = None   # when WE first knew it: use this in backtests

    def stamp(self, agent: str, run_id: str, now: datetime) -> "Record":
        self.agent, self.run_id, self.ingested_at = agent, run_id, now
        # The payload is part of the id, so a revised figure becomes a new row
        # and an unchanged one is skipped on the next run.
        content = {k: v for k, v in self.payload.items() if k not in NOT_A_REVISION}
        raw = json.dumps(
            [agent, self.source, self.series_id, self.record_key, content],
            sort_keys=True, default=str,
        )
        self.record_id = hashlib.sha256(raw.encode()).hexdigest()
        return self

    def row(self) -> dict[str, Any]:
        d = asdict(self)
        d["payload"] = json.dumps(self.payload, sort_keys=True, default=str)
        return d


class Http:
    """GET/POST with timeouts, retries with back-off, and a minimum gap per host."""

    MIN_GAP = {"api.gdeltproject.org": 15.0}   # GDELT refuses rapid callers

    def __init__(self, session: requests.Session | None = None, attempts: int = 3):
        self.s = session or requests.Session()
        self.s.headers["User-Agent"] = CLIENT
        self.attempts = attempts
        self._last: dict[str, float] = {}

    def request(self, method: str, url: str, **kw) -> requests.Response:
        host = url.split("/")[2]
        kw.setdefault("timeout", 30)
        for attempt in range(1, self.attempts + 1):
            wait = self.MIN_GAP.get(host, 0) - (time.monotonic() - self._last.get(host, -1e9))
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()
            try:
                r = self.s.request(method, url, **kw)
                if r.status_code != 429 and r.status_code < 500:
                    r.raise_for_status()   # other 4xx: our mistake, do not retry
                    return r
                error: Exception = requests.HTTPError(f"HTTP {r.status_code} from {host}")
            except (requests.ConnectionError, requests.Timeout) as e:
                error = e
            if attempt < self.attempts:
                time.sleep(2 ** attempt)
        raise error

    def get(self, url: str, **kw) -> requests.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw) -> requests.Response:
        return self.request("POST", url, **kw)


Source = Callable[[], Iterable[Record]]


@dataclass
class RunResult:
    agent: str
    run_id: str
    started_at: datetime
    status: str = "ok"               # ok | partial | failed
    records: list[Record] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    paused: list[str] = field(default_factory=list)


class Agent:
    """An agent is a name plus a set of sources. One failing source never stops the others."""

    name = ""
    paused: frozenset[str] = frozenset()   # sources that stay off until named in --enable

    def __init__(self, http: Http | None = None, enable: Iterable[str] = ()):
        self.http = http or Http()
        self.enable = set(enable)

    def sources(self) -> dict[str, Source]:
        raise NotImplementedError

    def run(self) -> RunResult:
        res = RunResult(self.name, uuid.uuid4().hex, utcnow())
        srcs = self.sources()
        res.paused = sorted(self.paused - self.enable)
        for label in res.paused:
            del srcs[label]
        for label, fetch in srcs.items():
            try:
                got = list(fetch())
                if not got:
                    raise ValueError("source returned no records")
                res.records += got
            except Exception as e:  # noqa: BLE001 - recorded in the runs table
                res.errors[label] = f"{type(e).__name__}: {e}"[:500]
        now = utcnow()
        unique = {r.stamp(self.name, res.run_id, now).record_id: r for r in res.records}
        res.records = list(unique.values())
        if res.errors:
            res.status = "failed" if len(res.errors) == len(srcs) else "partial"
        return res
