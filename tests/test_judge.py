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
    "given, judged, use, caution",
    [
        (fact(event_date="2026-11-20"), judgment(), "hook", None),
        # The AI's "background" and its pressure mark no longer lower a fact on their own.
        (fact(event_date="2026-11-20"), judgment(use="background"), "hook", None),
        (fact(event_date="2026-11-20"), judgment(is_pressure=True), "hook", None),
        (fact(event_date="2026-11-20", category="results"), judgment(), "hook", None),
        (fact(event_date="2026-11-20", category="results"), judgment(is_pressure=True), "choose", "falling profits"),
        (fact(event_date="2026-11-20", category="debt"), judgment(), "choose", "Debt"),
        (fact(event_date="2026-11-20", category="cost_or_margin_pressure"), judgment(), "choose", "Cost or margin"),
        (fact(statement="It paid severance of $5 million."), judgment(), "avoid", "sensitive"),
        (fact(category="legal"), judgment(), "avoid", "sensitive"),
        (fact(statement="It faces a lawsuit."), judgment(use="background"), "avoid", "sensitive"),
        (fact(event_date="2026-11-20"), judgment(use="avoid"), "avoid", "AI flagged"),
        (fact(event_date="2026-11-20", job_status="closed"), judgment(), "choose", "advert is closed"),
        (fact(event_date="2026-11-20", job_status="unknown"), judgment(), "choose", "couldn't confirm"),
        (fact(event_date="2026-11-20", job_status="open", category="finance_hiring"), judgment(), "hook", None),
        (fact(event_date="2026-11-20", category="finance_hiring"), judgment(), "choose", "still hiring"),
        (fact(event_date="2025"), judgment(), "choose", "may be more than a year old"),
        (fact(event_date="2026"), judgment(), "hook", None),
        (fact(), judgment(), "choose", "only that an article appeared on 20 Nov 2026"),
        (fact(published=None), judgment(), "choose", "don't know when this happened."),
        (fact(event_date="2025-09"), judgment(), "choose", "more than a year ago (Sep 2025)"),
        (fact(event_date="2024"), judgment(), "choose", "more than a year ago (2024)"),
        (fact(event_date="2026"), judgment(), "hook", None),  # "this year" counts as known
        (fact(event_date="2026-11-20"), judgment(rating=2), "choose", "below the 60"),
        (fact(event_date="2026-11-20"), judgment(best_claim=None), "choose", "no clear link to what Zamp sells"),
    ],
)
def test_levels(given, judged, use, caution):
    result = j.judge_fact(given, judged, CLAIMS, TODAY)
    assert result["use"] == use
    assert result["cautions"] == [] if caution is None else any(caution in why for why in result["cautions"])
    if use == "avoid":
        assert len(result["cautions"]) == 1


def test_old_saved_facts_are_read_with_the_new_words():
    old = {"use": "background", "limited_by": ["describes a problem or pressure"]}
    assert j.level(old) == "choose" and j.cautions(old) == old["limited_by"]
    assert j.level({"use": "hook"}) == "hook" and j.cautions({"use": "hook"}) == []


def test_score_uses_the_agreed_weights():
    result = j.judge_fact(fact(), judgment(role_relevance=5, seller_fit=4, specificity=3), CLAIMS, TODAY)
    assert result["score"] == 35 + 24 + 3 + 2 + 6  # only the article's date is known, and no source type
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


FITS = j.Fit(finance_buyer=True, buyer_reason="", may_compete=False, compete_reason="")


def answer(**parts):
    return j.Judgments(**{"judgments": [], "happening": [], "pressure": [], "why_this_person": [], "fit": FITS, **parts})


@pytest.mark.parametrize(
    "part, text, based_on, removed",
    [
        ("happening", "The company bought a bakery chain.", [1], None),
        ("happening", "The company bought 12 bakery chains.", [1], "number"),
        ("happening", "The company is growing.", [], "not linked"),
        ("happening", "The company is growing.", [1, 99], "not linked"),
        ("pressure", "Finance may have more invoices to process.", [1], None),
        ("pressure", "Finance has more invoices to process.", [1], "as if it were a fact"),
        ("why_this_person", "They could want fewer manual checks.", [2], "never used"),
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
    facts = [fact(n, event_date="2026-11-20") for n in (1, 2, 3)]
    result = j.judge(Prospect("Priya Shah", "Northwind Foods", "CFO"), "CFO", facts, TODAY)
    assert result["best_hook"] == 2
    assert [f["use"] for f in result["facts"]] == ["hook", "hook", "choose"]
    assert "did not rate" in result["facts"][2]["cautions"][0]


def test_no_facts_means_no_ai_call_and_no_hook(monkeypatch):
    monkeypatch.setattr(j, "ask", lambda *_: pytest.fail("should not call the AI"))
    assert j.judge(Prospect("A", "B", "CFO"), "CFO", [], TODAY)["best_hook"] is None


@pytest.mark.parametrize(
    "event, published, basis",
    [
        ("2026-12-01", "2026-12-15", "event"),
        ("2025", "2026-12-15", "event"),
        ("2026", "2026-12-15", "published"),  # "this year" does not say when
        (None, "2026-12-15", "published"),
        (None, None, "none"),
    ],
)
def test_date_basis(event, published, basis):
    assert j.date_basis(fact(event_date=event, published=published), TODAY) == basis


def test_an_article_date_alone_gets_little_recency():
    unknown = j.judge_fact(fact(), judgment(), CLAIMS, TODAY)
    known = j.judge_fact(fact(event_date="2026-11-20"), judgment(), CLAIMS, TODAY)
    assert unknown["ratings"]["recency"] == j.PUBLISHED_RECENCY_CAP and known["ratings"]["recency"] == 5
    assert unknown["score"] < known["score"]


def test_stronger_sources_score_higher_and_role_and_fit_stay_heaviest():
    filing = j.judge_fact(fact(source_type="filing"), judgment(), CLAIMS, TODAY)
    profile = j.judge_fact(fact(source_type="profile"), judgment(), CLAIMS, TODAY)
    assert filing["score"] > profile["score"]
    assert sum(j.WEIGHTS.values()) == 100
    assert sorted(j.WEIGHTS, key=j.WEIGHTS.get)[-2:] == ["seller_fit", "role_relevance"]


@pytest.mark.parametrize("job_status, use", [(None, "choose"), ("open", "hook")])
def test_old_hiring_news_is_not_a_hook_without_an_open_advert(job_status, use):
    given = fact(category="finance_hiring", job_status=job_status, event_date="2026-11-20")
    assert j.judge_fact(given, judgment(), CLAIMS, TODAY)["use"] == use


def test_fit_warnings_warn_without_changing_the_facts(monkeypatch):
    bad = j.Fit(finance_buyer=False, buyer_reason="Marketing role.", may_compete=True,
                compete_reason="See http://evil.example")
    sent = []

    def fake(instructions, content, shape):
        sent.append(content)
        return answer(judgments=[judgment(1)], fit=bad)

    monkeypatch.setattr(j, "ask", fake)
    result = j.judge(Prospect("A", "ServiceNow", "CMO"), "Marketing Manager", [fact(event_date="2026-11-20")], TODAY)
    role, competitor = result["fit_warnings"]
    assert role["kind"] == "role" and "Marketing Manager" in role["text"]
    assert competitor["kind"] == "competitor" and "may" in competitor["text"] and "evil" not in competitor["text"]
    assert result["best_hook"] == 1 and "Head of Accounts Payable" in sent[0]


@pytest.mark.parametrize(
    "text",
    [
        "layoffs", "laid off", "cut 200 jobs", "cutting 5% of its workforce", "workforce reduction of 10%",
        "eliminated 300 positions", "headcount reduction", "furloughs", "files for Chapter 11", "insolvency",
        "went into administration", "receivership", "data breach", "ransomware attack", "cyberattack", "hacked",
        "product recall", "recalled 5,000 units", "passed away", "obituary", "medical leave", "cancer diagnosis",
        "explosion killed two", "workplace injury", "arrested for bribery", "indicted", "SEC subpoena",
        "restated its accounts", "accounting irregularities", "class action", "settled with regulators",
        "sexual harassment claims", "embezzlement", "money laundering", "plant closure", "will close its Ohio factory",
        "defaulted on its loan", "delisted", "severance", "redundancies", "job cuts", "lawsuit", "sued", "litigation",
        "investigating", "fraud", "bankruptcy", "death", "died", "fatalities", "laying off 40 people", "lay-offs",
        "200 jobs will be cut", "let go of 30 employees", "reducing its headcount by 12%", "shut down its Leeds plant",
        "closing 20 stores", "entered liquidation", "hit by ransomware", "a fire at its warehouse",
        "diagnosed with cancer", "a $2 million fine", "the company was fined", "to cut up to 1,500 full-time roles",
        "cuts to its workforce", "slashed 120 sales positions", "goes into administration", "restating prior results",
        "three deaths", "factory fire", "on a leave of absence", "closure of its Ohio plant", "entered liquidation",
        "Acme will cut\n200  jobs",
    ],
)
def test_sensitive_words(text):
    assert j.SENSITIVE.search(text)


@pytest.mark.parametrize(
    "text",
    [
        "closed the books", "closes its month-end faster", "closed a $50 million funding round",
        "closed the acquisition", "cut costs by 5%", "cut invoice processing time", "reduced headcount growth plans",
        "you may recall our note", "the CFO recalled her first job", "opened a cancer centre", "Lakeland Fire + Safety",
        "fire protection", "safety systems", "security software that stops ransomware", "strike a deal",
        "new positions", "created 200 jobs", "hiring 50 people", "default settings", "ran a breach-free year",
        "restructuring its finance team", "settled on a new ERP", "settle invoices", "reconciles accounts",
        "restated its commitment to growth", "administration costs", "general and administrative",
        "Business Administration degree", "food court", "injury-prevention products", "charges of $5 million",
        "executive leave policy", "She was charged with leading the finance transformation",
        "cut the time staff spend on invoices", "reduces errors employees make", "cut 30 minutes for staff",
        "reduce the workload on staff", "cut staff time", "an explosion of data", "explosive growth",
        "make manual entry redundant", "a hackathon", "fine-tuned the refined process",
        "close the month at the Ohio plant", "closed the Ohio plant acquisition", "closing the gap between offices",
        "closed the books at the office", "This cut costs. Staff were happy", "a redesign. Jobs are open",
        "liquidity and cash", "a diagnostic tool", "an accounts payable team of 5 roles", "hiring for 3 finance roles",
        "reduce manual work for your employees", "recall rate of the model", "Chapter 1", "probe new markets",
        "the deadline", "passed the audit", "leave policy", "the company will default to email", "payroll processing",
        "closed its Series B", "reduced days sales outstanding", "reduce the cost per employee",
        "exposed to currency risk", "trimmed its close from 10 days to 4", "shed light on the positions",
        "cut over to the new ERP for 200 employees", "eliminating manual data entry for staff",
        "reducing paper for 40 workers", "bought a fire safety company", "fire and safety equipment maker",
        "Fire at Will", "closure of the books", "close the back office faster", "closes the loop across offices",
        "It will cut. 200 jobs were posted.",  # not one sentence
        "It is hiring an accounts payable specialist to cover maternity leave.",
    ],
)
def test_ordinary_business_news_is_not_sensitive(text):
    assert not j.SENSITIVE.search(text)
