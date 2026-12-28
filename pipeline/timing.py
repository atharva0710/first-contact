"""Is now a good time to write? Recent bad news, old research, and writing to someone twice. These only warn."""

from datetime import datetime

from pipeline import clock, names
from pipeline.judge import age_in_days, level

RECENT_BAD_NEWS_DAYS = 180
STALE_DAYS = 14  # a draft is stale when it is older than this


def bad_news(facts: list[dict]) -> list[dict]:
    """The never-used facts that are recent. One with no usable date counts too, to be safe."""
    today = clock.today()
    never = [(fact, age_in_days(fact, today)) for fact in facts if level(fact) == "avoid"]
    return [fact for fact, days in never if days is None or days <= RECENT_BAD_NEWS_DAYS]


def days_old(run: dict) -> int:
    """Whole days since the run started, never less than 0."""
    return max(0, (clock.today() - datetime.fromisoformat(run["created_at"]).date()).days)


def _company(company: str) -> str:
    return names.simplify(names.short_company(company))


def same_prospect(runs: list[dict], name: str, company: str, besides: int | None = None) -> list[dict]:
    """The runs for this person at this company, in the order given, leaving out the run numbered `besides`."""
    return [run for run in runs if run["id"] != besides and names.same_person(run["name"], name)
            and _company(run["company"]) == _company(company)]
