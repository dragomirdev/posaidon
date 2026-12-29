from datetime import datetime, timedelta, timezone

import pytest

from voting_desk.agents import VOTERS
from voting_desk.learn import HIGH, LOW, STEP, adjust, report, was_right

DAY = datetime(2027, 1, 12, 8, 0, tzinfo=timezone.utc)


def vote(agent="news", vote=.5, direction="long", move=20.0, at=DAY):
    return dict(agent=agent, vote=vote, direction=direction, move_pips=move, decided_at=at)


def one(votes, weights=None, agent="news"):
    return next(r for r in adjust(votes, weights or {}) if r.agent == agent)


@pytest.mark.parametrize("v,direction,move,expected", [
    (.5, "long", 20, True), (.5, "long", -20, False), (.5, "short", -20, True), (-.5, "short", 20, True),
    (-.5, "long", 20, False), (.1, "long", 20, None), (.5, "long", 2, None)])
def test_was_right(v, direction, move, expected):
    assert was_right(v, direction, move) is expected


def test_no_votes_change_nothing():
    got = adjust([], {})
    assert len(got) == len(VOTERS) and not any(r.changed for r in got)


def test_right_gains_and_wrong_loses_a_little():
    up, down = one([vote()]), one([vote(move=-20)])
    assert 1 < up.after < 1 + STEP and 1 - STEP < down.after < 1


def test_votes_in_the_same_4_hours_are_one_case():
    same = [vote(at=DAY + timedelta(minutes=5 * i)) for i in range(12)]
    assert one(same).cases == 1 and one(same).after == one([vote()]).after
    assert one([vote(), vote(at=DAY + timedelta(hours=4))]).cases == 2


def test_step_and_limits():
    many = [vote(at=DAY + timedelta(days=i)) for i in range(200)]
    assert one(many).after == 1 + STEP
    assert one(many, {"news": HIGH}).after == HIGH
    wrong = [{**v, "move_pips": -20.0} for v in many]
    w = 1.0
    for _ in range(50):
        w = one(wrong, {"news": w}).after
    assert w == LOW


def test_the_calendar_and_hand_set_weights_are_left_alone():
    assert not one([vote("event_calendar", -.5)], agent="event_calendar").changed
    assert one([vote()], {"news": 0.0}).after == 0 and one([vote()], {"news": 3.0}).after == 3


def test_report():
    text = report(adjust([vote()], {}), 1, 1, 1, [dict(strategy="ema_5_8_13", closed=25, won=9, pnl_usd=-12.5)], True)
    assert "Weights changed: 1." in text and "-12.50 USD" in text and "For a human" in text
    assert "report only" in report(adjust([vote()], {}), 1, 1, 1, [], False)
