"""Steps 2 and 3 of the pipeline: find public pages about a prospect.

Six searches per prospect, one Tavily credit each. No AI is used here.
Obvious noise is dropped with a reason, so the rep can see what was ignored and why.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import requests

from pipeline.cache import DAY, cached
from pipeline.jobs import check_job
from pipeline.names import mentions, short_company

TAVILY_URL = "https://api.tavily.com/search"
RETRY_STATUSES = {429, 500, 502, 503, 504}

# Share-price and company-profile sites. Excluding them leaves room for real news.
NOISE_DOMAINS = [
    "simplywall.st", "stocktitan.net", "stockanalysis.com", "marketbeat.com", "moomoo.com",
    "tipranks.com", "seekingalpha.com", "zacks.com", "fool.com", "investing.com",
    "intellizence.com", "leadbay.ai", "compete.news", "matrixbcg.com",
]
# Sites that sell personal contact details. We don't need them and never pass them to the AI.
CONTACT_DOMAINS = [
    "rocketreach.co", "zoominfo.com", "apollo.io", "contactout.com", "signalhire.com", "lusha.com",
    "hunter.io", "clay.earth", "spokeo.com", "whitepages.com", "beenverified.com", "leadiq.com",
]
# Analyst and shareholder stories: never useful, even when they mention results.
INVESTOR_TITLE = re.compile(
    r"\b(fair value|price targets?|holdings in|stock (price,? )?(analysis|forecast|chart|news))\b",
    re.IGNORECASE,
)
# Share-price stories: useful only when the headline gives a business reason for the move.
STOCK_TITLE = re.compile(r"\b(stocks?|shares|share price)\b", re.IGNORECASE)
BUSINESS_REASON = re.compile(
    r"\b(results|earnings|revenue|profits?|loss(es)?|margins?|guidance|forecasts?|outlook"
    r"|costs?|acqui\w+|mergers?|restructur\w+)\b",
    re.IGNORECASE,
)
NEWS_SEARCHES = {"company_news", "growth", "challenges"}


class ResearchError(Exception):
    """A search failed. The message is safe to show to the rep."""


@dataclass
class Prospect:
    name: str
    company: str
    role: str


@dataclass
class Research:
    pages: list[dict] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)  # each has a "dropped" reason
    failed: dict[str, str] = field(default_factory=dict)  # search name -> what went wrong


def build_searches(p: Prospect) -> dict[str, dict]:
    """One entry per search. News searches are limited to the last year."""
    company = short_company(p.company)
    news = {
        "topic": "news",
        "time_range": "year",
        "max_results": 8,
        "exclude_domains": NOISE_DOMAINS + CONTACT_DOMAINS,
    }
    return {
        "identity": {
            "query": f'"{p.name}" {company} {p.role}',
            "exclude_domains": CONTACT_DOMAINS,
        },
        "company_news": {"query": f'"{company}" announces', **news},
        "growth": {"query": f'"{company}" funding acquisition expansion', **news},
        "challenges": {
            "query": f'"{company}" cost or margin pressure, lowered forecast, restructuring, '
            "integration problems, finance system change",
            **news,
        },
        # LinkedIn returns job lists and employees' posts here, not adverts.
        "finance_jobs": {
            "query": f'"{company}" accounts payable accountant finance jobs hiring',
            "exclude_domains": ["linkedin.com", *CONTACT_DOMAINS],
        },
        "interviews": {
            "query": f'"{p.name}" "{company}" interview podcast finance',
            "exclude_domains": CONTACT_DOMAINS,
        },
    }


def search(params: dict, api_key: str) -> list[dict]:
    """One search. A saved result up to a day old is reused, so a rerun costs no credits."""
    body = {"search_depth": "basic", "max_results": 5, "include_published_date": True, **params}
    return cached("tavily", body, lambda: _send(body, api_key), max_age=DAY)


def _send(body: dict, api_key: str, attempts: int = 3) -> list[dict]:
    for attempt in range(1, attempts + 1):
        try:
            response = requests.post(
                TAVILY_URL, json=body, headers={"Authorization": f"Bearer {api_key}"}, timeout=20
            )
        except requests.RequestException as error:
            problem = f"could not reach Tavily ({type(error).__name__})"
        else:
            if response.ok:
                return response.json()["results"]
            if response.status_code == 401:
                raise ResearchError("Tavily rejected the API key. Check TAVILY_API_KEY in .env.")
            problem = f"Tavily returned {response.status_code}: {response.text[:200]}"
            if response.status_code not in RETRY_STATUSES:
                raise ResearchError(problem)
        if attempt < attempts:
            time.sleep(2 ** (attempt - 1))
    raise ResearchError(f"Gave up after {attempts} attempts: {problem}")


def is_on(url: str, domain: str) -> bool:
    host = urlsplit(url).netloc
    return host == domain or host.endswith("." + domain)


def drop_reason(
    page: dict, p: Prospect, seen_titles: set, other_names: list[dict] | None = None
) -> str | None:
    """Why a page should be ignored, or None to keep it. Pages about the person are kept.

    other_names come from the identify step. One that could mean something else ("Lakeland", also a
    city) counts in a headline only if the page also uses a name that is certain.
    """
    title = page["title"]
    everything = f"{title} {page['text']}"
    other_names = other_names or []
    certain = [short_company(p.company)] + [n["name"] for n in other_names if not n["could_mean_other"]]
    possible = certain + [n["name"] for n in other_names if n["could_mean_other"]]
    if any(is_on(page["url"], domain) for domain in CONTACT_DOMAINS):
        return "sells personal contact details"
    names_person = mentions(p.name, everything)
    if not names_person and not any(mentions(name, everything) for name in certain):
        return "mentions neither the person nor the company"

    if set(page["found_by"]) <= NEWS_SEARCHES and not names_person:
        if INVESTOR_TITLE.search(title):
            return "analyst or shareholder story"
        if STOCK_TITLE.search(title) and not BUSINESS_REASON.search(title):
            return "about the share price, with no business reason"
        if not any(mentions(name, title) for name in possible):
            return "company is not in the headline"

    # Regional copies of one page share a site and title. Adverts can too, but may be separate roles.
    if "finance_jobs" not in page["found_by"]:
        site = ".".join(urlsplit(page["url"]).netloc.split(".")[-2:])
        key = (site, title.casefold())
        if key in seen_titles:
            return "copy of a page already found"
        seen_titles.add(key)
    return None


def research(p: Prospect, api_key: str) -> Research:
    """Run every search at once. One failed search is reported; only losing all of them is fatal."""
    searches = build_searches(p)
    outcome = Research()
    results: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=len(searches)) as pool:
        running = {name: pool.submit(search, params, api_key) for name, params in searches.items()}
    for name, task in running.items():
        try:
            results[name] = task.result()
        except ResearchError as error:
            outcome.failed[name] = str(error)
    if not results:
        raise ResearchError(next(iter(outcome.failed.values())))

    pages: dict[str, dict] = {}
    for search_name, found in results.items():
        for item in found:
            key = item["url"].split("#")[0].rstrip("/")
            page = pages.setdefault(
                key,
                {
                    "url": item["url"],
                    "title": item["title"],
                    "text": item["content"],
                    "published": item.get("published_date"),
                    "found_by": [],
                },
            )
            # The same page can return different snippets for different searches: keep both.
            if item["content"] not in page["text"]:
                page["text"] += "\n[...]\n" + item["content"]
            page["published"] = page["published"] or item.get("published_date")
            page["found_by"].append(search_name)

    seen_titles: set = set()
    for page in pages.values():
        reason = drop_reason(page, p, seen_titles)
        if reason:
            outcome.dropped.append({**page, "dropped": reason})
        else:
            outcome.pages.append(page)

    check_adverts(outcome.pages)
    return outcome


def check_adverts(pages: list[dict]) -> None:
    adverts = [page for page in pages if page["found_by"] == ["finance_jobs"] and "job" not in page]
    if not adverts:
        return
    with ThreadPoolExecutor(max_workers=len(adverts)) as pool:
        for page, job in zip(adverts, pool.map(lambda a: check_job(a["url"]), adverts)):
            page["job"] = job
            page["published"] = job["posted"] or page["published"]


def recover(found: Research, p: Prospect, other_names: list[dict]) -> list[dict]:
    """Bring back pages dropped only because they use another name for the company."""
    seen_titles: set = set()
    for page in found.pages:
        drop_reason(page, p, seen_titles, other_names)  # remember titles already kept
    recovered, still_dropped = [], []
    for page in found.dropped:
        reason = drop_reason(page, p, seen_titles, other_names)
        if reason:
            still_dropped.append({**page, "dropped": reason})
        else:
            recovered.append({key: value for key, value in page.items() if key != "dropped"})
    check_adverts(recovered)
    found.pages += recovered
    found.dropped = still_dropped
    return recovered


def refilter(saved: dict, p: Prospect) -> Research:
    """Load saved research using today's filters, in case it was saved before a rule changed."""
    found, seen = Research(failed=saved.get("failed") or {}), set()
    for page in saved["pages"] + saved["dropped"]:
        page = {key: value for key, value in page.items() if key not in ("dropped", "mentions")}
        reason = drop_reason(page, p, seen)
        if reason:
            found.dropped.append({**page, "dropped": reason})
        else:
            found.pages.append(page)
    return found
