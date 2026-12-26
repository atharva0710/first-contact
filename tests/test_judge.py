"""The rules around the AI's judgment. None of these call Gemini."""

from datetime import date

import pytest

from pipeline import judge as j
from pipeline.research import Prospect

TODAY = date(2026, 12, 25)
CLAIMS = ["Handles accounts payable work.", "Works on top of the ERP."]


def fact(id=1, statement="Northwind Foods bought a bakery chain.", **extra):
    return {"id": id, "statement": statement, "quote": statement, "category": "acquisition", "about": "company",
            "event_date": None, "published": "2026-11-20", "job_status": None, "url": "u", **extra}


def judgment(fact=1, use="hook", rating=5, **extra):
    return j.Judgment(**{"fact": fact, "suggested_use": use, "is_pressure": False, "role_relevance": rating,
                         "seller_fit": rating, "specificity": rating, "best_claim": 2, "reason": "r", **extra})


@pytest.mark.parametrize(
    "given, judged, use, rule",
    [
        (fact(), judgment(), "hook", None),
        (fact(), judgment(use="background"), "background", None),
        (fact(statement="It paid severance of $5 million."), judgment(), "avoid", "sensitive"),
        (fact(category="legal"), judgment(), "avoid", "sensitive"),
        (fact(category="cost_or_margin_pressure"), judgment(), "background", "pressure"),
        (fact(category="own_words"), judgment(is_pressure=True), "background", "pressure"),
        (fact(job_status="closed"), judgment(), "background", "advert is closed"),
        (fact(job_status="unknown"), judgment(), "background", "advert is unknown"),
        (fact(job_status="open"), judgment(), "hook", None),
        (fact(published=None), judgment(), "background", "no reliable date"),
        (fact(event_date="2025-01"), judgment(), "background", "year old"),
        (fact(), judgment(rating=2), "background", "below 60"),
        (fact(), judgment(best_claim=None), "background", "anything we sell"),
        (fact(event_date="2025"), judgment(), "hook", None),  # could be as recent as December 2025
        (fact(event_date="2024"), judgment(), "background", "year old"),
        (fact(statement="It faces a lawsuit."), judgment(use="background"), "avoid", "sensitive"),
    ],
)
def test_rules_only_make_the_use_stricter(given, judged, use, rule):
    result = j.judge_fact(given, judged, CLAIMS, TODAY)
    assert result["use"] == use
    assert rule is None or any(rule in why for why in result["limited_by"])


def test_score_uses_the_agreed_weights():
    result = j.judge_fact(fact(), judgment(role_relevance=5, seller_fit=4, specificity=3), CLAIMS, TODAY)
    assert result["score"] == 35 + 24 + 20 + 9
    assert result["claim"] == "Works on top of the ERP."
    assert j.judge_fact(fact(), judgment(best_claim=9), CLAIMS, TODAY)["claim"] is None


@pytest.mark.parametrize(
    "event, published, days",
    [
        ("2026-12-20", None, 5),
        ("2025", "2026-12-15", 359),
        ("2027", "2026-12-15", 10),  # vague or future event: use the publication date
        ("2027-06", "2026-12-15", 10),
        ("2026-99", "2026-12-15", 10),
        (None, None, None),
    ],
)
def test_age(event, published, days):
    assert j.age_in_days(fact(event_date=event, published=published), TODAY) == days


def answer(**parts):
    return j.Judgments(**{"judgments": [], "happening": [], "pressure": [], "why_this_person": [], **parts})


@pytest.mark.parametrize(
    "part, text, based_on, removed",
    [
        ("happening", "The company bought a bakery chain.", [1], None),
        ("happening", "The company bought 12 bakery chains.", [1], "number"),
        ("happening", "The company is growing.", [], "not linked"),
        ("happening", "The company is growing.", [1, 99], "not linked"),
        ("pressure", "Finance may have more invoices to process.", [1], None),
        ("pressure", "Finance has more invoices to process.", [1], "as if it were a fact"),
        ("why_this_person", "They could want fewer manual checks.", [2], "Avoid"),
    ],
)
def test_company_picture_checks(part, text, based_on, removed):
    facts = [{**fact(1), "use": "hook"}, {**fact(2, "It cut jobs."), "use": "avoid"}]
    picture = j.check_picture(answer(**{part: [j.Sentence(text=text, based_on=based_on)]}), facts)
    if removed is None:
        assert len(picture[part]) == 1 and not picture["removed"]
    else:
        assert not picture[part] and removed in picture["removed"][0]["removed"]


def test_best_hook_order_and_a_fact_the_ai_skipped(monkeypatch):
    reply = answer(judgments=[judgment(1, rating=4), judgment(2, rating=5)])
    monkeypatch.setattr(j, "ask", lambda *_: reply)
    result = j.judge(Prospect("Priya Shah", "Northwind Foods", "CFO"), "CFO", [fact(1), fact(2), fact(3)], TODAY)
    assert result["best_hook"] == 2
    assert [f["use"] for f in result["facts"]] == ["hook", "hook", "background"]


def test_no_facts_means_no_ai_call_and_no_hook(monkeypatch):
    monkeypatch.setattr(j, "ask", lambda *_: pytest.fail("should not call the AI"))
    assert j.judge(Prospect("A", "B", "CFO"), "CFO", [], TODAY)["best_hook"] is None
