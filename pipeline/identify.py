"""Step 2: is this the right person, and do they still work there?

The AI lists who it finds, with quotes. Code checks the quotes and makes the decision.
"""

from typing import Literal

from pydantic import BaseModel, Field

from pipeline import clock
from pipeline.ai import ask
from pipeline.extract import PLANTED
from pipeline.names import also_written, mentions, names_person, short_company, simplify
from pipeline.research import Prospect
from pipeline.stories import as_text, find_quote, group_stories

INSTRUCTIONS = """You check who a sales prospect is, using web pages.

1. List each different real person with the prospect's name. Pages that describe the same career are
   the same person. Do not split one person into two, or merge people with unrelated careers.
2. For each, say whether they work at the prospect's company now ("current"), used to ("former"), or
   have no shown link to it ("none"). Profiles can be out of date: trust the most recent dated page.
   If someone has announced they are leaving and that date has passed, they are "former".
3. Support the relation with one quote that shows it.
4. List other names the pages use for the prospect's company, each with a quote. Set could_mean_other
   to true if the name alone could also be a place, an ordinary word or another organisation.
   Do not list subsidiaries, products, or companies it bought or sold."""


class Person(BaseModel):
    description: str = Field(description="One neutral sentence on who they are")
    relation: Literal["current", "former", "none"]
    current_company: str | None
    current_role: str | None
    story: int
    quote: str


class OtherName(BaseModel):
    name: str
    could_mean_other: bool
    story: int
    quote: str


class Findings(BaseModel):
    people: list[Person]
    other_company_names: list[OtherName]


def decide(findings: Findings, stories: list[dict], p: Prospect) -> dict:
    by_id = {story["id"]: story for story in stories}

    def source(item) -> dict | None:
        page = find_quote(item.quote, by_id[item.story]) if item.story in by_id else None
        # A page with text aimed at an AI is not trusted to say who works where.
        return None if page and PLANTED.search(f"{page['title']} {page['text']}") else page

    people = [
        {**person.model_dump(), "url": page["url"]}
        for person in findings.people
        if (page := source(person))
    ]
    names = [
        {**other.model_dump(), "url": page["url"]}
        for other in findings.other_company_names
        if (page := source(other))
        and mentions(other.name, other.quote)
        and simplify(other.name) != simplify(short_company(p.company))
    ]
    current = [x for x in people if x["relation"] == "current"]
    former = [x for x in people if x["relation"] == "former"]

    if len(current) == 1:
        status, message = "confirmed", f"{p.name} is {current[0]['current_role'] or 'at'}, {p.company}."
    elif len(current) > 1:
        status, message = "choose", f"More than one {p.name} works at {p.company}. Which one?"
    elif len(former) == 1:
        now = former[0]["current_company"]
        status = "changed_job"
        message = f"{p.name} has left {p.company}" + (f" and is now at {now}." if now else ".")
    elif len(people) > 1:
        status, message = "choose", f"Found several people called {p.name}. Which one?"
    else:
        status, message = "not_found", f"Could not confirm that {p.name} works at {p.company}."
    return {"status": status, "message": message, "people": people, "other_names": names}


def identify(p: Prospect, pages: list[dict]) -> dict:
    stories = group_stories(pages)
    if not any(names_person(p.name, f"{page['title']} {page['text']}") for page in pages):
        return decide(Findings(people=[], other_company_names=[]), stories, p)
    content = (
        f"Today: {clock.today()}\nProspect: {p.name}, {p.role} at {p.company}{also_written(p.name)}\n\n{as_text(stories)}"
    )
    return decide(ask(INSTRUCTIONS, content, Findings), stories, p)
