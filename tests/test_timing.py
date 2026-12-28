"""Whether now is a good time to write. Pure functions, no network."""

from datetime import date, timedelta

import pytest

from pipeline import timing

TODAY = date(2026, 12, 28)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setenv("TEST_TODAY", TODAY.isoformat())


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def fact(use="avoid", **dates):
    return {"use": use, **dates}


@pytest.mark.parametrize("dates, counts", [
    ({"event_date": ago(0)}, True),
    ({"event_date": ago(180)}, True),
    ({"event_date": ago(181)}, False),
    ({"event_date": None, "published": ago(180)}, True),
    ({"published": ago(181)}, False),
    ({"event_date": ago(181), "published": ago(1)}, False),  # when it happened beats when it was written
    ({"event_date": None, "published": None}, True),
    ({"event_date": "soon", "published": ""}, True),
    ({"event_date": ago(-30)}, True),  # a future date is not a usable one
    ({}, True),  # an old fact with neither key
])
def test_bad_news_is_recent_or_undated(dates, counts):
    assert timing.bad_news([fact(**dates)]) == ([fact(**dates)] if counts else [])


def test_only_never_used_facts_are_bad_news():
    facts = [fact("hook"), fact("choose"), fact("background"), fact("avoid")]
    assert timing.bad_news(facts) == [fact("avoid")]


@pytest.mark.parametrize("days, expected", [(0, 0), (14, 14), (15, 15), (-3, 0)])
def test_days_old(days, expected):
    assert timing.days_old({"created_at": ago(days) + "T23:59:00+05:30"}) == expected


def test_stale_means_more_than_14_days():
    assert timing.STALE_DAYS == 14 and timing.RECENT_BAD_NEWS_DAYS == 180


def test_same_prospect_needs_the_same_person_at_the_same_company():
    runs = [{"id": 4, "name": "priya  shah", "company": "Northwind Inc."},
            {"id": 3, "name": "Priya Shah", "company": "Contoso"},
            {"id": 2, "name": "Sam Lee", "company": "Northwind"},
            {"id": 1, "name": "Priya Shah", "company": "Northwind"}]
    assert [r["id"] for r in timing.same_prospect(runs, "Priya Shah", "Northwind")] == [4, 1]
    assert [r["id"] for r in timing.same_prospect(runs, "Priya Shah", "Northwind, Inc.", besides=4)] == [1]
    assert timing.same_prospect(runs, "Priya Shah", "Northwind Traders") == []
