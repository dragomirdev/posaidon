import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from learning_lab import agents, backtester as bt, drafts as dr, spec, tune
from learning_lab.night import night
from strategy_desk.strategies import STRATEGIES
from test_strategies import walk

BY = {s.name: s for s in STRATEGIES}
RULE = dict(timeframe="1h", long=[["close", ">", "high20"], ["adx", ">", 20]], hours=[7, 16], stop_atr=2, target_r=1.5, hold_hours=24)


def draft(agent="strategy_scout", strategy="scout_break", version=1, definition=None, status="promising", decision=None, was=False):
    return dict(draft_id="d1", created_at=datetime.now(timezone.utc), agent=agent, strategy=strategy, version=version,
                definition=definition or spec.check_spec(RULE), status=status, decision=decision, was_approved=was or decision == "approve")


@pytest.mark.parametrize("change", [
    dict(timeframe="5m"), dict(long=[]), dict(long=[["close", ">", "adx"]]), dict(long=[["adx", ">", 25]]), dict(long=[["rsi", ">", 101]]),
    dict(long=[["close", ">", "__import__('os')"]]), dict(long=[["close", "==", "open"]]), dict(hours=[10, 9]), dict(hours=[True, 9]),
    dict(stop_atr=0), dict(target_r="2"), dict(hold_hours=float("nan"))])
def test_bad_rules_are_refused(change):
    spec.check_spec(RULE)
    with pytest.raises(ValueError):
        spec.check_spec({**RULE, **change})


def test_the_short_side_is_a_true_mirror():
    h = walk(3000, seed=2)
    up = h.assign(open=2.6 - h.open, close=2.6 - h.close, high=2.6 - h.low, low=2.6 - h.high)
    rule = spec.check_spec({**RULE, "long": [["close", ">", "prev_high"], ["close", "<", "upper"], ["plus_di", ">", "minus_di"], ["rsi", "<", 65]]})
    a, b = spec.signals(h, rule), spec.signals(up, rule)
    swap = {"long": "short", "short": "long"}
    assert len(a) > 20 and [(x.at, x.direction) for x in a] == [(x.at, swap[x.direction]) for x in b]


def test_new_strategies_do_not_look_ahead():
    h, rule = walk(3000, seed=4), spec.check_spec(RULE)
    early = [x for x in spec.signals(h, rule) if x.at <= h.index[2500]]
    late = spec.signals(h[h.index < h.index[2500]], rule)
    assert len(late) > 5 and [(x.at, x.stop) for x in early] == [(x.at, x.stop) for x in late]


@pytest.mark.parametrize("name", list(tune.TUNABLE))
def test_every_number_can_be_changed_and_has_an_effect_on_the_strategy(name):
    s = BY[name]
    assert set(tune.params(s)) == set(tune.TUNABLE[name])
    for k, (low, high) in tune.TUNABLE[name].items():
        assert low <= tune.params(s)[k] <= high
        new = tune.changed(s, {k: high}, 9)
        assert tune.params(new) == {**tune.params(s), k: high} and new.version == 9 and "Changed" in new.rules
        again = tune.changed(new, {k: low}, 10)
        assert tune.params(again)[k] == low


@pytest.mark.parametrize("name,number,value", [("trend_ema_adx", "adx_min", 25), ("trend_ema_adx", "adx_min", 99), ("trend_ema_adx", "x", 1),
                                               ("london_breakout", "open_from", 7.5), ("london_breakout", "open_to", True)])
def test_bad_changes_are_refused(name, number, value):
    with pytest.raises(ValueError):
        tune.check_change(BY[name], number, value)


def test_only_an_approved_draft_goes_live():
    change = draft("algorithm_improver", "trend_ema_adx", 2, {"adx_min": 30})
    assert [s.version for s in dr.live([change, draft()])] == [s.version for s in STRATEGIES]
    got = {s.name: s for s in dr.live([{**change, "decision": "approve"}, draft(decision="approve")])}
    assert tune.params(got["trend_ema_adx"])["adx_min"] == 30 and got["trend_ema_adx"].version == 2 and "scout_break" in got
    off = {s.name: s for s in dr.live([draft(decision="decline", was=True)])}["scout_break"]
    assert off.signals(walk(500)) == [] and "Switched off" in off.rules


def test_a_draft_edited_by_hand_is_checked_again():
    with pytest.raises(ValueError):
        dr.build(draft("algorithm_improver", "trend_ema_adx", 2, {"adx_min": 0}))


def s(avg, trades=100, t=3.0):
    return dict(avg_r=avg, trades=trades, t_stat=t)


def test_verdicts():
    good, base = dict(all=s(.2, 300, 4), design=s(.2), exam=s(.2)), dict(all=s(.1), design=s(.1), exam=s(.1))
    assert bt.verdict(good, base, 1)[0] == "passed" and bt.verdict(good, None, 1)[0] == "passed"
    assert bt.verdict({**good, "all": s(.2, 300, 2.5)}, base, 1)[0] == "passed"
    assert bt.verdict({**good, "all": s(.2, 300, 2.5)}, base, 200)[0] == "promising"      # the bar rises with every try
    assert bt.verdict({**good, "exam": s(.05)}, base, 1)[0] == "rejected"
    assert bt.verdict({**good, "exam": s(.3, 5)}, base, 1)[0] == "rejected"
    assert bt.verdict({**good, "exam": s(None, 1)}, None, 1)[0] == "rejected"
    assert bt.needed_t(1) == 2 and bt.needed_t(100) > 3


def test_the_agents_never_see_the_exam_part():
    h = walk(6000, seed=5)
    t = bt.run(h, BY["london_breakout"])
    seen = bt.breakdown(h, t)
    t.loc[t["at"] >= bt.cut(h), ["r", "pips"]] = 99
    assert bt.breakdown(h, t) == seen


def test_the_reporter_cannot_invent_figures():
    assert agents.check_reporter({"summary": "We closed 3 trades for +1.25 USD."}, "3 closed, +1.25 USD")
    with pytest.raises(ValueError):
        agents.check_reporter({"summary": "We closed 4 trades."}, "3 closed")
    with pytest.raises(ValueError):
        agents.check_reporter({"summary": "Two drafts are pending approval."}, agents.NOBODY)
    assert agents.check_reporter({"summary": "Nothing is waiting for you."}, agents.NOBODY)


def test_the_scout_is_sent_back_once_when_its_rules_hardly_trade():
    from learning_lab.night import trades_often_enough
    count, rare = trades_often_enough(walk(3000)), spec.check_spec({**RULE, "long": [["rsi", ">", 99], ["adx", ">", 59]]})
    with pytest.raises(ValueError, match="loosen"):
        count(rare)
    count(rare)


class Store:
    desk = "d"

    def __init__(self, drafts=()):
        self.drafts, self.rows = list(drafts), {}

    def sql(self, q, **p):
        if q.startswith("INSERT"):
            self.rows.setdefault(q.split("d.")[1].split(" ")[0], []).append(json.loads(p["row"]))
        if "LEFT JOIN (SELECT draft_id, max_by" in q:
            return [[d["draft_id"], d["created_at"].isoformat(), d["agent"], d["strategy"], str(d["version"]), json.dumps(d["definition"]), "r",
                     d["status"], "w", None, d["decision"], str(d["was_approved"]).lower()] for d in self.drafts]
        if "lab_reports" in q:
            return [["Weights changed: 0."]]
        return []


class Model:
    def __init__(self, fail=()):
        self.asked, self.fail = [], fail

    def chat(self, model, messages):
        role = messages[0]["content"].split(" on a")[0].removeprefix("You are the ")
        self.asked.append((role, messages[1]["content"]))
        if role in self.fail:
            return "no"
        return json.dumps({"Algorithm Improver": dict(strategy="trend_ema_adx", number="adx_min", value=30, reason="r"),
                           "Strategy Scout": {**RULE, "name": "break", "reason": "r"}, "Reporter": dict(summary="Little happened.")}[role])


def test_one_night():
    store, model, h = Store(), Model(), walk(4000, seed=6)
    text = night(store, model, h, "2026-01-01", say=lambda s: None)
    assert [r for r, _ in model.asked] == ["Algorithm Improver", "Strategy Scout", "Reporter"]        # no results, so no Analyst
    assert [(d["strategy"], d["version"]) for d in store.rows["strategy_drafts"]] == [("trend_ema_adx", 2), ("scout_break", 1)]
    assert all(d["status"] in ("passed", "promising", "rejected") for d in store.rows["strategy_drafts"])
    assert "draft_decisions" not in store.rows and text.startswith("Little happened.")
    for table, rows in store.rows.items():
        assert all(set(r) == {c.split()[0] for c in dr.TABLES[table].split(",")} for r in rows)


def test_open_drafts_are_tested_on_new_prices_only():
    h = walk(4000, seed=6)
    old = {**draft(), "created_at": h.index[3000].to_pydatetime()}
    store = Store([old])
    night(store, Model(), h, "2026-01-01", say=lambda s: None)
    check = store.rows["draft_checks"][0]
    whole = len(bt.run(h, dr.build(old)))
    assert 0 < check["trades"] < whole
    fresh = Store([{**old, "created_at": h.index[-1].to_pydatetime()}])
    night(fresh, Model(), h, "2026-01-01", say=lambda s: None)
    assert fresh.rows["draft_checks"][0]["trades"] == 0


def test_a_failing_model_does_not_stop_the_report():
    store = Store()
    text = night(store, Model(fail=("Algorithm Improver", "Reporter")), walk(3000), "2026-01-01", say=lambda s: None)
    assert "did not answer" in text and "FAILED tonight: Algorithm Improver" in text and len(store.rows["strategy_drafts"]) == 1
