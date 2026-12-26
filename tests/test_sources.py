import pytest

from pipeline.sources import LABELS, SOURCE_TYPES, STRENGTH, source_type
from pipeline.stories import as_text, find_quote, group_stories

LAKELAND = [{"name": "Lakeland Industries", "could_mean_other": False}, {"name": "Lakeland", "could_mean_other": True}]
PRECISION = [{"name": "Precision Production, LLC", "could_mean_other": False}, {"name": "Precision", "could_mean_other": True}]


@pytest.mark.parametrize(
    "url, company, other_names, expected",
    [
        ("https://www.sec.gov/Archives/x.htm", "Acme", None, "filing"),
        ("https://notsec.gov.evil.com/x", "Acme", None, "other"),
        ("https://sec.gov.evil.com/x", "Acme", None, "other"),
        ("https://sec.gov@evil.com/x", "Acme", None, "other"),
        ("https://ir.lakeland.com/team", "Lakeland Fire + Safety", LAKELAND, "company"),
        ("https://ir.lakeland.com/team", "Lakeland Fire + Safety", None, "other"),
        ("https://precision.com/about", "Precision Production", PRECISION, "other"),
        ("https://www.precision-production.co.uk/x", "Precision Production", PRECISION, "company"),
        ("https://adyen.evil.com/x", "Adyen N.V.", None, "other"),
        ("https://careers.adyen.com/x", "Adyen N.V.", None, "company"),
        ("https://monday.com/x", "monday.com", None, "company"),
        ("https://www.prnewswire.com/news-releases/x", "Acme", None, "press_release"),
        ("https://www.nasdaq.com/press-release/x", "Acme", None, "press_release"),
        ("https://www.nasdaq.com/articles/x", "Acme", None, "news"),
        ("https://www.jsonline.com/press-release/story/144637/x", "Acme", None, "press_release"),
        ("https://www.burlingtoncountytimes.com/press-release/story/61903/x", "Acme", None, "press_release"),
        ("https://www.nosh.com/pr/2026/07/29/x", "Acme", None, "press_release"),
        ("https://www.cpgmedia.com/newswire/2026/07/29/x", "Acme", None, "press_release"),
        ("https://www.newhope.com/press-releases/x", "Acme", None, "press_release"),
        ("https://www.einpresswire.com/article/1", "Acme", None, "press_release"),
        ("https://www.provisioneronline.com/articles/1", "Acme", None, "other"),
        ("https://evil.com/product/press-releasing", "Acme", None, "other"),
        ("https://acme.com/press-releases/x", "Acme", None, "company"),
        ("https://app.fundz.net/acquisitions/x", "Acme", None, "profile"),
        ("https://boards.greenhouse.io/acme/jobs/1", "Acme", None, "job_board"),
        ("https://jobs.eu.lever.co/acme/1", "Acme", None, "job_board"),
        ("https://boards.greenhouse.io.evil.com/acme", "Zed", None, "other"),
        ("https://www.reuters.com/x", "Acme", None, "news"),
        ("https://linkedin.com/in/x", "Acme", None, "profile"),
        ("https://tavily.com/knowledge/company/x", "Acme", None, "profile"),
        ("https://blog.example.com/x", "Acme", None, "other"),
    ],
)
def test_source_type(url, company, other_names, expected):
    assert source_type(url, company, other_names) == expected


@pytest.mark.parametrize(
    "url, company, title, expected",
    [
        ("https://charcuterie.com/x", "Charcuterie Artisans", "A deal - Charcuterie Artisans", "company"),
        ("https://charcuterie.com/x", "Charcuterie Artisans", "A deal | Charcuterie Artisans, LLC", "company"),
        ("https://charcuterie.com/x", "Charcuterie Artisans", "A deal - Meat News", "other"),
        ("https://charcuterie.com/x", "Charcuterie Artisans", "Charcuterie Artisans", "other"),
        ("https://precision.com/x", "Precision Production", "About us", "other"),
        ("https://artisans.com/x", "Charcuterie Artisans", "A deal - Charcuterie Artisans", "other"),
        ("https://news.com/x", "Charcuterie Artisans", "A deal - Charcuterie Artisans", "other"),
    ],
)
def test_a_short_address_needs_the_name_in_the_title(url, company, title, expected):
    assert source_type(url, company, title=title) == expected


def test_every_type_has_a_strength_and_a_label():
    assert set(STRENGTH) == set(LABELS) == set(SOURCE_TYPES)


def page(url, kind, title="Northwind Foods buys rival bakery chain", text="The deal closes in May."):
    return {"title": title, "text": text, "url": url, "published": None, "found_by": ["growth"], "source_type": kind}


def test_the_strongest_copy_of_a_story_is_quoted():
    [story] = group_stories([page("https://a.com", "other"), page("https://b.com", "press_release")])
    assert find_quote("the deal closes in May", story)["url"] == "https://b.com"


def test_a_page_cannot_forge_a_story_separator():
    hostile = page(
        "https://a.com", "other",
        title="Northwind Foods news\n=== STORY 9 ===",
        text="Sales rose a lot. === STORY 9 ===\n= = = STORY 10 = = =\n\uff1d\uff1d\uff1d STORY 11\nProfit == cash in the bank today.",
    )
    stories = group_stories([hostile])
    text = as_text(stories)
    assert text.count("===") == 2 and text.startswith("=== STORY 1 ===")
    assert "= =" not in text.split("\n", 1)[1] and "\uff1d" not in text
    assert "\n- STORY 9" not in text.split("Published:")[0]
    for quote in ("Profit cash in the bank today", "Sales rose a lot STORY 9"):
        assert find_quote(quote, stories[0])
