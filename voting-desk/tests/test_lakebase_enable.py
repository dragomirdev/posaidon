"""The hourly jobs switch a disabled Lakebase back on, and leave it alone otherwise."""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

FILE = Path(__file__).resolve().parents[2] / "src" / "desk" / "lakebase.py"
NAME = "projects/p/branches/b/endpoints/e"


class Api:
    def __init__(self, disabled, fail=False, stuck=False):
        self.disabled, self.fail, self.stuck, self.patches = disabled, fail, stuck, []

    def do(self, method, path, query=None, body=None):
        assert path == f"/api/2.0/postgres/{NAME}"
        if self.fail:
            raise RuntimeError("no access")
        if method == "PATCH":
            self.patches.append((query, body))
            self.disabled = self.stuck
        return {"status": {"disabled": self.disabled}}


@pytest.fixture
def load(monkeypatch):
    def _load(api):
        monkeypatch.setitem(sys.modules, "psycopg", SimpleNamespace(Connection=object))
        monkeypatch.setitem(sys.modules, "databricks", SimpleNamespace())
        monkeypatch.setitem(sys.modules, "databricks.sdk", SimpleNamespace(WorkspaceClient=lambda: SimpleNamespace(api_client=api)))
        monkeypatch.setenv("LAKEBASE_ENDPOINT", NAME)
        spec = importlib.util.spec_from_file_location("lakebase_under_test", FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr(module.time, "sleep", lambda s: None)
        return module
    return _load


def test_a_disabled_database_is_enabled(load):
    api = Api(disabled=True)
    assert load(api).enable_if_disabled() is True
    (query, body), = api.patches
    assert query == {"update_mask": "spec.disabled"} and body["spec"]["disabled"] is False


def test_a_working_database_is_left_alone(load):
    api = Api(disabled=False)
    assert load(api).enable_if_disabled() is False and not api.patches


def test_a_failed_check_does_not_stop_the_job(load, capsys):
    assert load(Api(True, fail=True)).enable_if_disabled() is False
    assert "no access" in capsys.readouterr().out


def test_a_database_that_stays_off_is_reported(load, capsys):
    assert load(Api(True, stuck=True)).enable_if_disabled() is False
    assert "still not back on" in capsys.readouterr().out


def test_both_copies_of_lakebase_are_the_same():
    assert FILE.read_text() == (FILE.parents[2] / "app_risk" / "lakebase.py").read_text()
