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


RETIRING = "Jeff Tripician, chief executive officer of Charcuterie Artisans, is announcing his retirement"


def leader(statement, quote=RETIRING, title="Charcuterie Artisans CEO announces retirement", category="leadership"):
    candidate = e.Fact(statement=statement, category=category, about="other", event_date=None, story=1,
                       quote=quote, other_dates=[])
    kept, _ = e.check([candidate], group_stories([page(title=title, text=quote)]), "Charcuterie Artisans, LLC")
    return [x["about"] for x in kept]


@pytest.mark.parametrize(
    "statement",
    [
        "Jeff Tripician announced his retirement as chief executive officer of Charcuterie Artisans.",
        "Charcuterie Artisans appointed Jeff Tripician as president.",
        "Charcuterie Artisans' CEO Jeff Tripician is retiring.",
    ],
)
def test_the_companys_own_leadership_news_is_kept(statement):
    assert leader(statement) == ["company"]


@pytest.mark.parametrize(
    "statement",
    [
        "Jeff Tripician, former chief executive of Charcuterie Artisans, is retiring.",
        "Jeff Tripician previously was president of Charcuterie Artisans.",
        "Ex-president of Charcuterie Artisans Jeff Tripician started a farm.",
        "Jeff Tripician joined Contoso from his role as chief of Charcuterie Artisans.",
        "A supplier of Charcuterie Artisans appointed a new chief.",
        "Contoso, which packs for Charcuterie Artisans, appointed a new chief.",
        "Jeff Tripician announced his retirement.",
    ],
)
def test_other_peoples_leadership_news_is_still_rejected(statement):
    assert leader(statement) == []


def test_the_rescue_needs_the_headline_and_quote_and_is_only_for_leadership():
    statement = "Charcuterie Artisans appointed Jeff Tripician as president."
    assert leader(statement, title="Contoso names a new chief") == []
    assert leader(statement, quote="Jeff Tripician is announcing his retirement today") == []
    assert leader(statement, category="growth") == []


RELEASE = "January 22, 2026: Northwind Foods today announced the acquisition of La Quercia."
LISTING = "M&A: La Quercia Cured Meats (2026-01-01): undisclosed"


def deal_date(own, others, release=RELEASE, profile=LISTING, profile_type="profile"):
    stories = group_stories([
        page(text=release, url="https://a.com", source_type="press_release"),
        page(title="Data page", text=profile, url="https://app.fundz.net/x",
             **({"source_type": profile_type} if profile_type else {})),
    ])
    quotes = {1: release, 2: profile}
    candidate = e.Fact(statement="It acquired La Quercia.", category="acquisition", about="company",
                       event_date=own, story=1, quote=release,
                       other_dates=[e.OtherDate(story=n, date=d, quote=quotes[n]) for n, d in others])
    [kept], _ = e.check([candidate], stories)
    return kept["event_date"], kept["date_note"]


@pytest.mark.parametrize("profile_type", ["profile", None])  # None: an old page without a label
def test_a_data_pages_placeholder_does_not_beat_an_exact_date(profile_type):
    assert deal_date("2026-01-22", [(2, "2026-01-01")], profile_type=profile_type) == ("2026-01-22", None)
    for vaguer in ("2026-01-01", "2026-01", None):  # the release's own words give the day
        assert deal_date(vaguer, [(2, "2026-01-01")], profile_type=profile_type) == ("2026-01-22", None)
    assert deal_date(None, [(2, "2026-01-01")], release="Northwind Foods announced it bought La Quercia.")[0] == "2026-01-01"


def test_the_placeholder_stays_when_the_exact_day_is_not_backed():
    vague = "Northwind Foods announced the acquisition of La Quercia in 2026."
    assert deal_date("2026-01-22", [(2, "2026-01-01")], release=vague)[0] == "2026-01-01"


def test_a_genuinely_earlier_data_page_date_still_wins():
    profile = "M&A: La Quercia Cured Meats (2025-09-01): undisclosed"
    date, note = deal_date("2026-01-22", [(2, "2025-09-01")], profile=profile)
    assert date == "2025-09-01" and "disagree" in note
    assert deal_date("2026-01", [(2, "2025-09-01")], profile=profile)[0] == "2025-09-01"


def test_a_first_of_the_month_from_a_news_page_is_not_a_placeholder():
    assert deal_date("2026-01-22", [(2, "2026-01-01")], profile_type="news")[0] == "2026-01-01"


def prompts(monkeypatch, p):
    """What the identify and extract steps send to the AI about this person."""
    sent = []

    def fake(instructions, content, shape):
        sent.append(content)
        return shape(people=[], other_company_names=[]) if shape is i.Findings else e.Facts(facts=[])

    monkeypatch.setattr(i, "ask", fake)
    monkeypatch.setattr(e, "ask", fake)
    pages = [page(text=f"{p.name} is {p.role} of {p.company}.")]
    i.identify(p, pages)
    e.extract(p, pages)
    return sent, as_text(group_stories(pages))


def test_an_ordinary_name_leaves_the_prompts_exactly_as_before(monkeypatch):
    monkeypatch.setenv("TEST_TODAY", "2026-12-25")
    sent, stories = prompts(monkeypatch, r.Prospect("Calven Swinea", "Lakeland Fire + Safety", "CFO"))
    before = f"Today: 2026-12-25\nProspect: Calven Swinea, CFO at Lakeland Fire + Safety\n\n{stories}"
    assert sent == [before, before]


def test_the_ai_is_told_how_else_a_first_name_may_be_written(monkeypatch):
    sent, _ = prompts(monkeypatch, r.Prospect("Dave Smith", "Lakeland Fire + Safety", "CFO"))
    assert len(sent) == 2
    for content in sent:
        assert "also be written another way (David Smith," in content and "same person" in content
