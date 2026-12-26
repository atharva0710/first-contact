"""Step 5: decide how each fact may be used, and build a short company picture.

Hook        may be mentioned in the email
Background  shapes the angle, never mentioned
Avoid       shown only to the rep, as a warning

The AI suggests a use and rates each fact. Code then applies the rules below, which can only make a
fact's use stricter, never looser.
"""

import json
import re
import tomllib
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from pipeline.ai import ask
from pipeline.extract import numbers
from pipeline.research import Prospect

SELLER_FILE = Path(__file__).parent.parent / "seller.toml"

WEIGHTS = {"role_relevance": 35, "seller_fit": 30, "recency": 20, "specificity": 15}
MINIMUM_HOOK_SCORE = 60
STRICTNESS = ["hook", "background", "avoid"]

PRESSURE_CATEGORIES = {"cost_or_margin_pressure", "debt"}
SENSITIVE = re.compile(
    r"\b(layoffs?|laid off|severance|redundanc\w+|job cuts?|lawsuits?|sued|litigation|investigat\w+"
    r"|fraud|bankrupt\w*|death|died|fatal\w*)\b",
    re.IGNORECASE,
)
CAUTIOUS = re.compile(r"\b(may|might|could|probably|likely|perhaps|possibly)\b", re.IGNORECASE)

INSTRUCTIONS = """You help a sales rep decide how to use facts about a prospect. You are given what
the rep sells, the prospect's role, and numbered facts that have already been checked.

PART 1: judge every fact.
- suggested_use:
  "hook": a natural, welcome reason to write to this person.
  "background": helps the rep understand the situation, but would be awkward, presumptuous or
  irrelevant to mention. Problems and pressures belong here.
  "avoid": sensitive. Layoffs, legal trouble, personal or health matters, deaths, accidents.
- is_pressure: true if it describes a problem, strain or shortfall, even in the prospect's own words.
- role_relevance, 0 to 5: how directly this affects the daily work of someone in this role.
- seller_fit, 0 to 5: how naturally it leads to what the rep sells. 5 means it creates exactly the work
  the seller handles or a worry a listed claim answers. 0 means no honest connection. Be strict:
  most facts deserve 2 or less.
- specificity, 0 to 5: 5 is a particular event or project, 0 is a generality true of many companies.
- best_claim: the number of the one seller claim it leads to, or null if none fits honestly.
- reason: one short, plain sentence a rep can act on.

PART 2: write a short company picture.
- happening: 2 to 4 sentences on what is going on, using only the facts. No interpretation.
- pressure: 1 to 3 inferences about what this may put on the finance team.
- why_this_person: 1 or 2 inferences about why someone in this role would care.
- List the fact numbers behind every sentence.
- Every inference must be worded cautiously, using "may", "might", "could" or "probably".
- Do not use facts you marked "avoid". If there is too little to go on, write fewer sentences."""

Rating = Literal[0, 1, 2, 3, 4, 5]


class Judgment(BaseModel):
    fact: int
    suggested_use: Literal["hook", "background", "avoid"]
    is_pressure: bool
    role_relevance: Rating
    seller_fit: Rating
    specificity: Rating
    best_claim: int | None
    reason: str


class Sentence(BaseModel):
    text: str
    based_on: list[int] = Field(description="Fact numbers")


class Judgments(BaseModel):
    judgments: list[Judgment]
    happening: list[Sentence]
    pressure: list[Sentence]
    why_this_person: list[Sentence]


def load_seller() -> dict:
    return tomllib.loads(SELLER_FILE.read_text())


def age_in_days(fact: dict, today: date) -> int | None:
    """Days since it happened, or since it was published if the event date is missing or in the future.

    A bare past year counts as its last day, so "bought in 2025" is not made recent by a new article.
    """
    for value in (fact["event_date"], fact["published"]):
        if re.fullmatch(r"\d{4}", value or "") and int(value) < today.year:
            value = f"{value}-12-31"
        match = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", value or "")
        if not match:
            continue
        try:
            when = date(int(match[1]), int(match[2]), int(match[3] or 1))
        except ValueError:
            continue
        if when <= today:
            return (today - when).days
    return None


def recency(days: int | None) -> int:
    if days is None or days > 365:
        return 0
    return 5 if days <= 90 else 4 if days <= 180 else 3 if days <= 270 else 2


def limits(
    fact: dict, judgment: Judgment, days: int | None, score: int, claim: str | None
) -> list[tuple[str, str]]:
    """Every rule that restricts this fact, as (strictest use allowed, why)."""
    rules = []
    if fact["category"] == "legal" or SENSITIVE.search(f"{fact['statement']} {fact['quote']}"):
        rules.append(("avoid", "sensitive topic"))
    if judgment.is_pressure or fact["category"] in PRESSURE_CATEGORIES:
        rules.append(("background", "describes a problem or pressure"))
    if fact["job_status"] and fact["job_status"] != "open":
        rules.append(("background", f"job advert is {fact['job_status']}"))
    if days is None:
        rules.append(("background", "no reliable date"))
    elif days > 365:
        rules.append(("background", "more than a year old"))
    if claim is None:
        rules.append(("background", "does not lead to anything we sell"))
    if score < MINIMUM_HOOK_SCORE:
        rules.append(("background", f"score {score} is below {MINIMUM_HOOK_SCORE}"))
    return rules


def judge_fact(fact: dict, judgment: Judgment | None, claims: list[str], today: date) -> dict:
    if judgment is None:
        sensitive = SENSITIVE.search(f"{fact['statement']} {fact['quote']}")
        return {**fact, "use": "avoid" if sensitive else "background", "score": 0, "ratings": {},
                "reason": "The AI did not judge this fact.", "limited_by": [], "claim": None}
    days = age_in_days(fact, today)
    ratings = {
        "role_relevance": judgment.role_relevance,
        "seller_fit": judgment.seller_fit,
        "recency": recency(days),
        "specificity": judgment.specificity,
    }
    score = round(sum(WEIGHTS[name] * rating / 5 for name, rating in ratings.items()))
    number = judgment.best_claim
    claim = claims[number - 1] if number and 1 <= number <= len(claims) else None
    rules = limits(fact, judgment, days, score, claim)
    use = max([judgment.suggested_use, *(use for use, _ in rules)], key=STRICTNESS.index)
    return {
        **fact,
        "use": use,
        "score": score,
        "ratings": ratings,
        "reason": judgment.reason,
        "limited_by": [why for _, why in rules],
        "claim": claim,
    }


def check_picture(answer: Judgments, facts: list[dict]) -> dict:
    """Keep sourced sentences and cautious inferences. Anything else is removed, with the reason."""
    by_id = {fact["id"]: fact for fact in facts}
    picture = {"happening": [], "pressure": [], "why_this_person": [], "removed": []}
    for part in ("happening", "pressure", "why_this_person"):
        for sentence in getattr(answer, part):
            used = [by_id[number] for number in sentence.based_on if number in by_id]
            sources = " ".join(f"{f['statement']} {f['quote']} {f['published']} {f['event_date']}" for f in used)
            if not used or len(used) != len(sentence.based_on):
                why = "not linked to real facts"
            elif any(fact["use"] == "avoid" for fact in used) or SENSITIVE.search(sentence.text):
                why = "uses a fact marked Avoid"
            elif numbers(sentence.text) - numbers(sources):
                why = "contains a number that is not in its facts"
            elif part != "happening" and not CAUTIOUS.search(sentence.text):
                why = "states an inference as if it were a fact"
            else:
                picture[part].append(sentence.model_dump())
                continue
            picture["removed"].append({**sentence.model_dump(), "part": part, "removed": why})
    return picture


def judge(p: Prospect, role: str, facts: list[dict], today: date | None = None) -> dict:
    today = today or date.today()
    seller = load_seller()
    if not facts:
        empty = {"happening": [], "pressure": [], "why_this_person": [], "removed": []}
        return {"facts": [], "best_hook": None, "picture": empty}
    shown = ("id", "statement", "category", "about", "event_date", "published", "job_status")
    content = json.dumps(
        {
            "today": today.isoformat(),
            "seller": {
                "name": seller["name"],
                "what_it_does": seller["one_liner"],
                "claims": dict(enumerate(seller["claims"], start=1)),
                "strong_signals": seller["strong_signals"],
                "weak_signals": seller["weak_signals"],
                "blocked_topics": seller["blocked_topics"],
            },
            "prospect": {"name": p.name, "role": role, "company": p.company},
            "facts": [{key: fact[key] for key in shown} for fact in facts],
        },
        ensure_ascii=False,
        indent=1,
    )
    answer = ask(INSTRUCTIONS, content, Judgments)
    judgments = {}
    for judgment in answer.judgments:
        judgments.setdefault(judgment.fact, judgment)
    judged = [judge_fact(fact, judgments.get(fact["id"]), seller["claims"], today) for fact in facts]
    judged.sort(key=lambda fact: (STRICTNESS.index(fact["use"]), -fact["score"]))
    hooks = [fact for fact in judged if fact["use"] == "hook"]
    return {
        "facts": judged,
        "best_hook": hooks[0]["id"] if hooks else None,
        "picture": check_picture(answer, judged),
    }
