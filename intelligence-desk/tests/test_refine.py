import json
from datetime import datetime, timedelta, timezone

import pytest

from intelligence_desk import refine

NOW = datetime(2027, 1, 12, 14, 0, tzinfo=timezone.utc)


def raw(agent="inflation", series="S", value=1.0, title="t", at=NOW - timedelta(hours=2), unit="%", key="k", seen=NOW - timedelta(hours=1),
        payload="{}", source="ons"):
    return dict(record_id=f"{agent}{series}{key}{seen}", agent=agent, source=source, series_id=series, record_key=key, region="UK",
                observed_at=at, value=value, unit=unit, title=title, url=None, payload=payload, ingested_at=seen)


def gold(rows, agent="inflation", now=NOW):
    return refine.to_gold(refine.to_silver(rows)[0], {agent: NOW}, now)


@pytest.mark.parametrize("change,why", [
    (dict(value=None), "without a value"), (dict(value=float("nan")), "without a value"), (dict(at=None), "no date"),
    (dict(value=900.0), "outside"), (dict(at=NOW + timedelta(days=9)), "future"), (dict(payload="{"), "JSON"),
    (dict(series="GBPUSD=X", value=12.7, unit="USD"), "outside"), (dict(value=None, unit=None, title=" "), "without a title"),
    (dict(source="derived", payload='{"regime": "quiet"}'), "incomplete")])
def test_bad_rows_are_kept_out_with_a_reason(change, why):
    good, bad = refine.to_silver([raw(**change)])
    assert not good and why in bad[0]["reason"]


def test_text_and_units_are_cleaned():
    row, _ = refine.clean(raw("news", value=None, unit=None, title="Pound &amp; <b>dollar</b>\n rise",
                              payload=json.dumps({"description": "R&amp;D &lt;i&gt;up&lt;/i&gt;"})))
    assert (row["title"], row["summary"], row["kind"]) == ("Pound & dollar rise", "R&D up", "headline")
    assert refine.clean(raw())[0]["unit"] == "percent"
    assert refine.clean(raw(series="CL=F", unit="USD", title="Crude Oil Feb 27"))[0]["title"] == "WTI crude oil future"


def test_a_revision_replaces_the_figure_but_not_before_it_was_known():
    rows = [raw(value=3.0, seen=NOW - timedelta(days=2)), raw(value=3.4, seen=NOW - timedelta(hours=1))]
    assert gold(rows)[0]["value"] == 3.4
    assert gold(rows, now=NOW - timedelta(days=1))[0]["value"] == 3.0


def test_changes_are_worked_out():
    rows = [raw(value=v, key=str(d), at=NOW - timedelta(days=d)) for v, d in ((3.6, 0), (3.5, 30), (2.6, 365))]
    text = gold(rows)[0]["text"]
    assert "3.6 percent" in text and "+0.10 points vs 1 month ago" in text and "+1.00 points vs 1 year ago" in text


def test_gold_keeps_only_what_the_strategies_need():
    news = [raw("news", value=None, unit=None, title=t, key=t) for t in ("Bank of England holds rates", "Best Christmas toys")]
    assert [g["text"].split("] ")[1] for g in gold(news, "news")] == ["Bank of England holds rates"]
    assert "None of the 1 headlines" in gold(news[1:], "news")[0]["text"]
    events = [raw("event_calendar", value=None, unit=None, title=t, key=t, at=NOW + timedelta(days=3))
              for t in ("FOMC rate decision", "Total wealth in Great Britain")]
    assert [g["text"] for g in gold(events, "event_calendar")] == ["FOMC rate decision"]


def test_a_moved_event_leaves_its_old_date():
    rows = [raw("event_calendar", value=None, unit=None, title="FOMC rate decision", at=NOW + timedelta(days=d), seen=NOW - timedelta(days=s))
            for d, s in ((3, 2), (5, 1))]
    assert [g["observed_at"] for g in gold(rows, "event_calendar")] == [NOW + timedelta(days=5)]


def test_price_bars_are_checked():
    from intelligence_desk.prices import check, needs_history
    at, good = NOW - timedelta(hours=1), dict(open=1.27, high=1.2699, low=1.26, close=1.265)
    assert check(at, good, NOW) == (1.27, 1.27, 1.26, 1.265)
    assert not check(at + timedelta(minutes=1), good, NOW) and not check(NOW, good, NOW)
    assert not check(at, {**good, "close": 12.65}, NOW) and not check(at, {**good, "open": None}, NOW)
    old = NOW - timedelta(days=700)
    assert needs_history(None, None, [], NOW) and needs_history(NOW - timedelta(days=30), at, [], NOW)
    assert needs_history(old, NOW - timedelta(days=9), [at], NOW) and not needs_history(old, at, [NOW], NOW)
