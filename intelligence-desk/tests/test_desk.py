import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from intelligence_desk import regime, sources as s
from intelligence_desk.agents import AGENTS
from intelligence_desk.bronze import JsonSink
from intelligence_desk.core import Agent, Record

NOW = datetime.now(timezone.utc)


class Reply:
    def __init__(self, body):
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content = self.text.encode()

    def json(self):
        return json.loads(self.text)


class FakeHttp:
    def __init__(self, *bodies):
        self.bodies = list(bodies)

    def get(self, url, **kw):
        return Reply(self.bodies.pop(0))

    post = get


def rec(key="k", value=1.0):
    return Record("src", "series", key, {"v": value}, value=value, observed_at=NOW)


def test_nine_agents_with_sources():
    assert len(AGENTS) == 9
    assert all(cls(FakeHttp()).sources() for cls in AGENTS.values())


def test_one_bad_source_does_not_stop_the_others():
    class A(Agent):
        name = "a"
        def sources(self):
            return {"good": lambda: [rec()], "bad": lambda: 1 / 0, "empty": lambda: []}
    res = A(FakeHttp()).run()
    assert res.status == "partial" and len(res.records) == 1 and set(res.errors) == {"bad", "empty"}


def test_rerun_adds_nothing_but_a_revision_adds_a_row(tmp_path):
    class A(Agent):
        name, v = "a", 1.0
        def sources(self):
            return {"x": lambda: [rec(value=self.v)]}
    a, sink = A(FakeHttp()), JsonSink(tmp_path)
    assert [sink.write(a.run()), sink.write(a.run())] == [1, 0]
    a.v = 2.0
    assert JsonSink(tmp_path).write(a.run()) == 1


def test_yahoo_skips_gaps_and_forming_bar():
    t = int(NOW.timestamp()) // 60 * 60
    q = {k: [1.0, None, 3.0] for k in ("open", "high", "low", "close", "volume")}
    body = {"chart": {"result": [{"meta": {"currency": "USD"}, "timestamp": [t - 9000, t - 5400, t - 60],
                                  "indicators": {"quote": [q]}}]}}
    assert [r.value for r in s.yahoo_bars(FakeHttp(body), "X", "1h")] == [1.0]


def test_fred_skips_missing_and_rejects_html():
    got = list(s.fred(FakeHttp("observation_date,DGS10\n2026-12-24,4.1\n2026-12-25,\n"), "DGS10", "percent"))
    assert [(r.record_key, r.value) for r in got] == [("2026-12-24", 4.1)]
    with pytest.raises(ValueError):
        list(s.fred(FakeHttp("<html>busy</html>"), "DGS10", "percent"))


def test_calendar_times_become_utc():
    day = (NOW + timedelta(days=5)).strftime("%Y%m%d")
    cal = f"BEGIN:VEVENT\r\nDTSTART;TZID=US-Eastern:{day}T083000\r\nSUMMARY:Employment\r\n  Situation\r\nEND:VEVENT\r\n"
    (r,) = s.ics(FakeHttp(cal), "u", "bls", "US")
    assert r.title == "Employment Situation" and r.observed_at.hour in (12, 13)


def bars(close, spread):
    idx = pd.date_range("2026-01-01", periods=len(close), freq="4h", tz="UTC")
    close = pd.Series(close, index=idx)
    return pd.DataFrame({"open": close, "high": close + spread, "low": close - spread, "close": close})


def test_regime_labels():
    n = 200
    spread = np.linspace(0.0030, 0.0020, n) + 0.001 * np.sin(np.arange(n) / 9)
    trend = regime.label(bars(1.25 + np.arange(n) * 0.001, 0.002 + 0.0005 * np.sin(np.arange(n) / 9 + 2)))
    assert trend["direction"] == "up" and trend["adx"] > 25
    noise = 1.25 + 0.001 * np.tile([1, -1], n // 2)
    assert regime.label(bars(noise, spread))["adx"] < 25
    shock = np.full(n, 0.002); shock[-10:] = 0.02
    assert regime.label(bars(noise, shock))["regime"] == "volatile"
    with pytest.raises(ValueError):
        regime.label(bars(noise[:20], spread[:20]))


def test_4h_bars_drop_the_unfinished_one():
    idx = pd.date_range("2026-01-01", periods=10, freq="1h", tz="UTC")
    df = pd.DataFrame({k: 1.0 for k in ("open", "high", "low", "close")}, index=idx)
    assert len(regime.to_4h(df)) == 2


def test_bookkeeping_changes_are_not_revisions():
    ids = {Record("bls", "x", "k", {"value": "4.0", **extra}).stamp("a", "r", NOW).record_id
           for extra in ({}, {"latest": "true"}, {"updateDate": "2026-12-22"})}
    assert len(ids) == 1


def test_paused_sources_stay_off_until_enabled():
    for cls in AGENTS.values():
        assert cls.paused <= set(cls(FakeHttp()).sources())
    class A(Agent):
        name, paused = "a", frozenset({"p"})
        def sources(self):
            return {"free": lambda: [rec("f")], "p": lambda: [rec("p")]}
    off, on = A(FakeHttp()).run(), A(FakeHttp(), enable=["p"]).run()
    assert (off.status, off.paused, len(off.records)) == ("ok", ["p"], 1)
    assert (on.paused, len(on.records)) == ([], 2)
