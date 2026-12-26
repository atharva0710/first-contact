"""Step 4: turn pages into single facts, each backed by a quote we have checked.

Facts that fail a check are kept aside with the reason, never passed on to a draft.
"""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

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
- event_date: when it happened, only if the page says so. Otherwise null.
- A job advert shows only that a role was advertised. Never say the company is hiring now.
- Return at most 20 facts, the most useful first. If there are few real facts, return few."""

Category = Literal[
    "acquisition", "growth", "results", "cost_or_margin_pressure", "debt", "restructuring",
    "legal", "finance_systems", "finance_hiring", "leadership", "own_words", "other",
]


class Fact(BaseModel):
    statement: str = Field(description="One plain sentence")
    category: Category
    about: Literal["person", "company", "other"]
    event_date: str | None = Field(description="YYYY-MM-DD, YYYY-MM or YYYY")
    story: int
    quote: str


class Facts(BaseModel):
    facts: list[Fact]


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d+(?:[.,]\d+)*", text)}


def problem_with(fact: Fact, story: dict | None, page: dict | None) -> str | None:
    if story is None or page is None:
        return "the quote is not in the source"
    if fact.about == "other":
        return "about another organisation"
    story_text = " ".join(f"{x['title']} {x['text']}" for x in story["pages"])
    for number in numbers(fact.statement) - numbers(fact.quote):
        is_year = re.fullmatch(r"(19|20)\d\d", number)
        if not (is_year and number in numbers(f"{story_text} {story['published']}")):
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
        kept.append(
            {
                "id": len(kept) + 1,
                **fact.model_dump(exclude={"story"}),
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
        f"Today: {date.today()}\nProspect: {p.name}, {p.role} at {p.company}\n\n{as_text(stories)}"
    )
    if who:  # the rep picked one of several people with this name
        content = f"Only this person is the prospect: {who}\nAnyone else with the name is \"other\".\n{content}"
    return check(ask(INSTRUCTIONS, content, Facts).facts, stories)
