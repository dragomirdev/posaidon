"""The hourly job switches off the SQL warehouse and forgotten apps, and never fails because of it."""
from datetime import datetime, timezone
from types import SimpleNamespace as N

import pytest

pytest.importorskip("databricks.sdk")
import switch_off as module  # noqa: E402
from switch_off import switch_off  # noqa: E402

NOW = datetime(2027, 1, 12, 14, 20, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(module, "WAIT", 0)


class Workspace:
    def __init__(self, warehouse="RUNNING", busy=(), apps=(), broken=False, ignored=0):
        self.off = []
        def stop(name):
            if broken:
                raise RuntimeError("no")
            self.off.append(name)
        state = lambda i: "STOPPED" if self.off.count(i) > ignored else warehouse
        self.warehouses = N(get=lambda i: N(state=N(value=state(i))), stop=stop)
        self.query_history = N(list=lambda **k: N(res=list(busy)))
        self.apps = N(stop=stop, list=lambda: [N(name=n, update_time=t, compute_status=N(state=N(value=s))) for n, s, t in apps])


def test_an_idle_warehouse_and_a_forgotten_app_go_off():
    w = Workspace(apps=[("posaidon-rag-mcp", "ACTIVE", "2027-01-12T12:00:00Z"), ("posaidon-desk-mcp", "STOPPED", "2027-01-12T12:00:00Z"),
                        ("agent-bricks-voting-desk", "ACTIVE", "2027-01-12T14:00:00Z"), ("somebody-elses-app", "ACTIVE", "2027-01-01T00:00:00Z")])
    switch_off(w, "W", now=NOW)
    assert w.off == ["W", "posaidon-rag-mcp"]


def test_a_running_query_is_not_cut_off():
    w = Workspace(busy=["a query"])
    assert "left on" in switch_off(w, "W", now=NOW)[0] and not w.off


def test_a_stopped_warehouse_is_left_alone():
    w = Workspace("STOPPED")
    switch_off(w, "W", now=NOW)
    assert not w.off


def test_a_stop_that_was_ignored_is_repeated():
    w = Workspace(ignored=1)
    assert "switched off" in switch_off(w, "W", now=NOW)[0] and w.off == ["W", "W"]
    assert "did not go off" in switch_off(Workspace(ignored=9), "W", now=NOW)[0]


def test_a_problem_is_printed_and_the_job_goes_on(capsys):
    switch_off(Workspace(broken=True), "W", now=NOW)
    assert "could not switch off" in capsys.readouterr().out
