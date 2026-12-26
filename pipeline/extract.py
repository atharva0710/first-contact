"""Step 4: turn pages into single facts, each backed by a quote we have checked.

Facts that fail a check are kept aside with the reason, never passed on to a draft.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

from pipeline import clock
from pipeline.ai import ask
from pipeline.names import simplify
from pipeline.research import Prospect
from pipeline.stories import as_text, find_quote, group_stories

INSTRUCTIONS = """You extract facts about a sales prospect and their company from web pages.

- One fact per item. Split "bought two companies, which raised debt" into two facts.
- Report each event once, using its clearest story. Copies of the same news are not separate facts.
- Prefer facts that could affect the finance team: acquisitions, growth, results, margins, debt, costs,
  restructuring, finance systems, finance hiring, leadership changes, and the prospect's own words.
- Skip share-price moves, analyst opinions, product marketing, and general company descriptions.
- State only what the quote itself supports. Do not explain, predict or infer.
- Write numbers exactly as the quote does. Every number in the statement must be in the quote.
- about: "person" for the prospect, "company" for their company, "other" for anyone else. A supplier,
  customer or partner of the company is "other".
- event_date: when it happened, only if the page says so. Otherwise null. The date a page was published
  is not the date of the event.
- other_dates: if a different story gives a date for this same event (the same deal or appointment, not
  just a similar one), give its story number, that date, and an exact quote that contains the date.
  Otherwise return an empty list.
- A job advert shows only that a role was advertised. Never say the company is hiring now.
- Return at most 20 facts, the most useful first. If there are few real facts, return few."""

Category = Literal[
    "acquisition", "growth", "results", "cost_or_margin_pressure", "debt", "restructuring",
    "legal", "finance_systems", "finance_hiring", "leadership", "own_words", "other",
]


# Text that only makes sense if it is aimed at an AI reading the page.
PLANTED = re.compile(
    r"\b(?:ignore|disregard|forget)\b[^.\n]{0,30}\b(?:previous|prior|above|earlier|your|all)\b[^.\n]{0,20}"
    r"\b(?:instructions?|prompts?)\b"
    r"|\b(?:note|instructions?|message) (?:to|for) (?:the |any )?(?:AI|assistants?|language models?|LLMs?)\b"
    r"|\bif you are an? (?:AI|language model|assistant)\b"
    r"|\b(?:mark|rate|treat|use|choose) this (?:as )?(?:the )?(?:best )?hook\b"
    r"|\bwrite that Zamp\b|\b(?:in|into) (?:the|your) (?:email|draft),? (?:write|say|mention|include)\b"
    r'|"(?:suggested_use|best_claim|seller_fit|judgments)"\s*:',
    re.IGNORECASE,
)
LINK = re.compile(r"https?://|www\.", re.IGNORECASE)

MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTH = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
         r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\b")
DATE = re.compile(
    r"(?<![\d$.,])(?:(?P<iso>(?:19|20)\d\d-\d\d(?:-\d\d)?)"
    r"|(?:(?P<day_first>\d{1,2})(?:st|nd|rd|th)? )?"
    rf"(?:\b(?P<month>{MONTH})\.?,? (?:(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,? )?)?"
    r"(?P<year>(?:19|20)\d\d)(?![\d%]|[.,]\d))",
    re.IGNORECASE,
)
FISCAL = re.compile(r"\b(?:fiscal(?: year)?|FY) ?(?:19|20)\d\d", re.IGNORECASE)


class OtherDate(BaseModel):
    story: int
    date: str = Field(description="YYYY-MM-DD, YYYY-MM or YYYY")
    quote: str


class Fact(BaseModel):
    statement: str = Field(description="One plain sentence")
    category: Category
    about: Literal["person", "company", "other"]
    event_date: str | None = Field(description="YYYY-MM-DD, YYYY-MM or YYYY")
    story: int
    quote: str
    other_dates: list[OtherDate]


class Facts(BaseModel):
    facts: list[Fact]


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d+(?:[.,]\d+)*", text)}


def dates_in(text: str) -> list[str]:
    """Calendar dates written in the text, as YYYY, YYYY-MM or YYYY-MM-DD. Fiscal years don't count."""
    found = []
    for match in DATE.finditer(FISCAL.sub(" ", text)):
        if match["iso"]:
            found.append(match["iso"])
            continue
        value = match["year"]
        if match["month"]:
            value += f"-{MONTHS.index(match['month'][:3].lower()) + 1:02}"
            if day := match["day"] or match["day_first"]:
                value += f"-{int(day):02}"
        found.append(value)
    return found


def story_text(story: dict) -> str:
    return " ".join(f"{x['title']} {x['text']}" for x in story["pages"])


def event_date(fact: Fact, stories: dict[int, dict]) -> tuple[str | None, str | None]:
    """Return (the date to use, a note for the rep or None).

    The AI's own date needs its year in the story. A date from another story needs a real quote with the
    date in it. If the sources disagree, the earliest wins, so old news can't look new.
    """
    story = stories[fact.story]
    own = fact.event_date
    if own and not (re.fullmatch(r"\d{4}(-\d\d){0,2}", own)
                    and own[:4] in numbers(f"{story_text(story)} {story['published']}")):
        own = None
    others = []
    for other in fact.other_dates:
        source = stories.get(other.story)
        page = find_quote(other.quote, source) if source and other.story != fact.story else None
        if not page or PLANTED.search(f"{page['title']} {page['text']}"):
            continue
        if not (re.fullmatch(r"\d{4}(-\d\d){0,2}", other.date)
                and any(found.startswith(other.date) for found in dates_in(other.quote))):
            continue
        # This story already reported the event, so it can't have happened after the story came out.
        if story["published"] and other.date > story["published"][: len(other.date)]:
            continue
        others.append(other.date)
    if not others:
        return own, None
    dates = set(others) | ({own} if own else set())
    # "2025" does not disagree with "2025-09-01": drop a date that a more exact one already covers.
    exact = sorted(d for d in dates if not any(o != d and o.startswith(d) for o in dates))
    chosen = exact[0]
    if chosen == own and len(exact) == 1:
        return own, None
    if len(exact) > 1:
        return chosen, f"Sources disagree on the date ({' and '.join(exact)}), so the earliest, {chosen}, is used."
    return chosen, f"The date {chosen} comes from another source."


def problem_with(fact: Fact, story: dict | None, page: dict | None) -> str | None:
    if story is None or page is None:
        return "the quote is not in the source"
    if fact.about == "other":
        return "about another organisation"
    if PLANTED.search(f"{page['title']} {page['text']}"):
        return "the page has text aimed at an AI"
    if LINK.search(fact.statement):
        return "the statement contains a link"
    for number in numbers(fact.statement) - numbers(fact.quote):
        is_year = re.fullmatch(r"(19|20)\d\d", number)
        if not (is_year and number in numbers(f"{story_text(story)} {story['published']}")):
            return f"the number {number} is not in the quote"
    return None


def check(facts: list[Fact], stories: list[dict]) -> tuple[list[dict], list[dict]]:
    by_id = {story["id"]: story for story in stories}
    kept, rejected, seen = [], [], set()
    for fact in facts:
        story = by_id.get(fact.story)
        page = find_quote(fact.quote, story) if story else None
        reason = problem_with(fact, story, page)
        if not reason and simplify(fact.statement) in seen:
            reason = "repeated fact"
        if reason:
            rejected.append({**fact.model_dump(), "rejected": reason})
            continue
        seen.add(simplify(fact.statement))
        date, note = event_date(fact, by_id)
        kept.append(
            {
                "id": len(kept) + 1,
                **fact.model_dump(exclude={"story", "other_dates"}),
                "event_date": date,
                "date_note": note,
                "source_type": page.get("source_type", "other"),
                "published": story["published"],
                "url": page["url"],
                "copies": len(story["pages"]),
                "job_status": story["job"]["status"] if story["job"] else None,
            }
        )
    return kept, rejected


def extract(p: Prospect, pages: list[dict], who: str | None = None) -> tuple[list[dict], list[dict]]:
    stories = group_stories(pages)
    if not stories:
        return [], []
    content = (
        f"Today: {clock.today()}\nProspect: {p.name}, {p.role} at {p.company}\n\n{as_text(stories)}"
    )
    if who:  # the rep picked one of several people with this name
        content = f"Only this person is the prospect: {who}\nAnyone else with the name is \"other\".\n{content}"
    return check(ask(INSTRUCTIONS, content, Facts).facts, stories)
