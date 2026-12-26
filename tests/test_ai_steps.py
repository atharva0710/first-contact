"""Checks around the AI. None of these call Gemini."""

import pytest

from pipeline import extract as e
from pipeline import identify as i
from pipeline import research as r
from pipeline.stories import as_text, find_quote, group_stories

PRIYA = r.Prospect("Priya Shah", "Northwind Foods", "VP Finance")


def page(title="Northwind Foods buys rival bakery chain", text="", url="https://a.com/1", **extra):
    return {"title": title, "text": text, "url": url, "published": None, "found_by": ["growth"], **extra}


def person(relation, quote, company=None):
    return i.Person(description="d", relation=relation, current_company=company,
                    current_role="CFO", story=1, quote=quote)


TEXT = "Priya Shah is CFO of Northwind Foods. She joined in 2020. [...] Priya Shah has joined Contoso as CFO."
NOW, LEFT = "Priya Shah is CFO of Northwind Foods", "Priya Shah has joined Contoso as CFO"


@pytest.mark.parametrize(
    "people, status",
    [
        ([person("current", NOW)], "confirmed"),
        ([person("current", NOW), person("none", LEFT)], "confirmed"),
        ([person("current", NOW), person("current", LEFT)], "choose"),
        ([person("former", LEFT, "Contoso")], "changed_job"),
        ([person("none", NOW), person("none", LEFT)], "choose"),
        ([person("none", LEFT)], "not_found"),
        ([person("current", "Priya Shah runs finance at Northwind")], "not_found"),  # invented quote
        ([], "not_found"),
    ],
)
def test_identity_decision(people, status):
    findings = i.Findings(people=people, other_company_names=[])
    assert i.decide(findings, group_stories([page(text=TEXT)]), PRIYA)["status"] == status


def test_no_mention_of_the_person_skips_the_ai(monkeypatch):
    monkeypatch.setattr(i, "ask", lambda *_: pytest.fail("should not call the AI"))
    assert i.identify(PRIYA, [page(text="Northwind Foods news")])["status"] == "not_found"


def test_copies_are_one_story_and_adverts_stay_separate():
    copies = [page(url="https://a.com"), page(title="Northwind Foods buys rival bakery chain | Yahoo", url="https://b.com")]
    job = {"job": {"status": "open"}}
    adverts = [page(title="Senior accounts payable analyst for London", url=u, **job) for u in ("https://c.com", "https://d.com")]
    assert [len(s["pages"]) for s in group_stories(copies + adverts)] == [2, 1, 1]


def test_quotes_must_be_real_and_cannot_bridge_a_gap():
    [story] = group_stories([page(text="Revenue rose 5% this year. [...] Costs also fell sharply.")])
    assert find_quote("revenue rose 5% this year", story)
    assert find_quote("Revenue rose 9% this year", story) is None
    assert find_quote("this year. Costs also fell", story) is None
    assert find_quote("Revenue rose", story) is None


def test_emails_never_reach_the_ai():
    assert "priya@nw.com" not in as_text(group_stories([page(text="Write to priya@nw.com today")]))


def fact(statement, quote, about="company", story=1):
    return e.Fact(statement=statement, category="results", about=about, event_date=None, story=story, quote=quote, other_dates=[])


@pytest.mark.parametrize(
    "candidate, reason",
    [
        (fact("Revenue rose 5% in 2026.", "Revenue rose 5% this year"), None),
        (fact("Revenue rose 50%.", "Revenue rose 5% this year"), "number 50"),
        (fact("Revenue rose in 2019.", "Revenue rose 5% this year"), "number 2019"),
        (fact("Profit doubled.", "Profit doubled over the year"), "not in the source"),
        (fact("Revenue rose 5%.", "Revenue rose 5% this year", story=9), "not in the source"),
        (fact("A partner grew.", "Revenue rose 5% this year", about="other"), "another organisation"),
    ],
)
def test_fact_checks(candidate, reason):
    stories = group_stories([page(text="Revenue rose 5% this year, 2026.")])
    kept, rejected = e.check([candidate], stories)
    if reason is None:
        assert kept and not rejected
    else:
        assert not kept and reason in rejected[0]["rejected"]


def test_other_names_recover_pages_but_not_the_city():
    lakeland = r.Prospect("Cal Swin", "Lakeland Fire + Safety", "CFO")
    names = [{"name": "Lakeland", "could_mean_other": True}, {"name": "Lakeland Industries", "could_mean_other": False}]
    found = r.Research(dropped=[
        page(title="Lakeland earnings fall", text="Lakeland Industries said", url="https://a.com/1"),
        page(title="Accounting jobs in Lakeland, FL", text="Apply now", url="https://b.com/2"),
    ])
    assert [x["title"] for x in r.recover(found, lakeland, names)] == ["Lakeland earnings fall"]
    assert len(found.dropped) == 1


def test_contact_data_sites_are_dropped_even_if_they_name_the_person():
    contact = page(text="Priya Shah, Northwind Foods", url="https://www.rocketreach.co/priya")
    assert "contact details" in r.drop_reason(contact, PRIYA, set())


PROFILE = "## M&A\n- California-PPE Recon, Inc. (2025-09-01): 5.50M USD"
LETTER = "During the year, we acquired California PPE Recon, Inc. for the group."


def acquisition(event_date=None, date="2025-09-01", quote="California-PPE Recon, Inc. (2025-09-01): 5.50M USD"):
    return e.Fact(statement="It acquired California PPE Recon.", category="acquisition", about="company",
                  event_date=event_date, story=1, quote="we acquired California PPE Recon, Inc.",
                  other_dates=[e.OtherDate(story=2, date=date, quote=quote)])


def dated_stories(profile=PROFILE):
    return group_stories([
        {**page(text=LETTER), "published": "2026-01-26", "source_type": "news"},
        page(title="Lakeland profile", text=profile, url="https://b.com"),
    ])


@pytest.mark.parametrize(
    "candidate, event_date, note",
    [
        (acquisition(), "2025-09-01", "another source"),
        (acquisition(event_date="2026"), "2025-09-01", "disagree"),
        (acquisition(date="2025"), "2025", "another source"),
        (acquisition(date="2025-10-01"), None, None),  # that date is not in the quote
        (acquisition(quote="California-PPE Recon was bought on 2025-09-01"), None, None),  # invented quote
        (acquisition(event_date="2024-05"), None, None),  # the AI's own date is nowhere in its story
    ],
)
def test_event_dates_need_evidence(candidate, event_date, note):
    if candidate.event_date == "2024-05":
        candidate.other_dates = []
    [kept], _ = e.check([candidate], dated_stories())
    assert kept["event_date"] == event_date
    assert kept["date_note"] is None if note is None else note in kept["date_note"]
    assert kept["source_type"] == "news"


def test_a_vaguer_date_does_not_disagree():
    stories = group_stories([page(text=LETTER + " It closed on September 1, 2025."), page(title="p", text="In 2025 they bought California PPE Recon.", url="https://b.com")])
    candidate = acquisition(event_date="2025-09-01", date="2025", quote="In 2025 they bought California PPE Recon")
    [kept], _ = e.check([candidate], stories)
    assert kept["event_date"] == "2025-09-01" and kept["date_note"] is None


@pytest.mark.parametrize(
    "text, dates",
    [
        ("(2025-09-01): 5.50M", ["2025-09-01"]),
        ("closed September 1, 2025", ["2025-09-01"]),
        ("on 1st September 2025", ["2025-09-01"]),
        ("in Sept 2025", ["2025-09"]),
        ("Feb. 17, 2026", ["2026-02-17"]),
        ("since 2020.", ["2020"]),
        ("cost $2025 or 2,025 units, fiscal 2027 and FY2026", []),
    ],
)
def test_dates_in(text, dates):
    assert e.dates_in(text) == dates
