"""Step 1: find public pages about a prospect.

Six searches per prospect, one Tavily credit each, then the full text of the five most useful pages
for one more credit. Then open finance roles are read from the company's free job feed, if it has one.
No AI is used here.
Obvious noise is dropped with a reason, so the rep can see what was ignored and why.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import urlsplit

import requests

from pipeline import clock
from pipeline.cache import DAY, cached
from pipeline.names import mentions, names_person, plain_name, short_company
from pipeline.sources import STRENGTH, is_on, source_type
from pipeline.stories import GAP, group_stories, iso_date

TAVILY_URL = "https://api.tavily.com/search"
EXTRACT_URL = "https://api.tavily.com/extract"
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
# Pages found only by these must name the company in the headline.
HEADLINE_SEARCHES = {"company_news", "growth", "challenges", "finance_systems"}

# Basic extraction costs one credit for every five pages that can be read.
FULL_PAGES = 5
# About 2,000 tokens a page, so five pages add about 10,000 to each AI step that reads them. That
# stays well within a free tier's tokens-per-minute limit, and covers the main part of most articles.
MAX_PAGE_CHARS = 8_000
# Sign-in walls, video and audio: there is no article text to read.
UNREADABLE_DOMAINS = ["linkedin.com", "facebook.com", "youtube.com", "spotify.com", "podcasts.apple.com"]
# A heading after which a web page lists other stories.
OTHER_STORIES = re.compile(
    r"^\W*(related (articles|stories|news|posts)|read (next|more)|more (from|stories|news)"
    r"|recommended|you (may|might) also like)\b",
    re.IGNORECASE,
)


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
    name = plain_name(p.name)  # pages rarely write "Dr." or "Jr.", so an exact search for them finds less
    news = {
        "topic": "news",
        "time_range": "year",
        "max_results": 8,
        "exclude_domains": NOISE_DOMAINS + CONTACT_DOMAINS,
    }
    return {
        "identity": {
            "query": f'"{name}" {company} {p.role}',
            "exclude_domains": CONTACT_DOMAINS,
        },
        "company_news": {"query": f'"{company}" announces', **news},
        "growth": {"query": f'"{company}" funding acquisition expansion', **news},
        "challenges": {
            "query": f'"{company}" cost or margin pressure, lowered forecast, restructuring, '
            "integration problems",
            **news,
        },
        # Not limited to news: supplier case studies and company pages describe these changes too.
        # LinkedIn is left out because here it returns job lists.
        "finance_systems": {
            "query": f'"{company}" ERP or finance system implementation, finance transformation, '
            "accounts payable automation, new finance team",
            "time_range": "year",
            "max_results": 8,
            "exclude_domains": ["linkedin.com", *NOISE_DOMAINS, *CONTACT_DOMAINS],
        },
        "interviews": {
            "query": f'"{name}" "{company}" interview podcast finance',
            "exclude_domains": CONTACT_DOMAINS,
        },
    }


def search(params: dict, api_key: str) -> list[dict]:
    """One search. A saved result up to a day old is reused, so a rerun costs no credits."""
    body = {"search_depth": "basic", "max_results": 5, "include_published_date": True, **params}
    return cached("tavily", body, lambda: _send(TAVILY_URL, body, api_key)["results"], max_age=DAY)


def _send(url: str, body: dict, api_key: str, attempts: int = 3) -> dict:
    for attempt in range(1, attempts + 1):
        try:
            response = requests.post(
                url,
                json=body,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=body.get("timeout", 10) + 10,  # a little longer than Tavily's own limit
            )
        except requests.RequestException as error:
            problem = f"could not reach Tavily ({type(error).__name__})"
        else:
            if response.ok:
                return response.json()
            if response.status_code == 401:
                raise ResearchError("Tavily rejected the API key. Check TAVILY_API_KEY in .env.")
            problem = f"Tavily returned {response.status_code}: {response.text[:200]}"
            if response.status_code not in RETRY_STATUSES:
                raise ResearchError(problem)
        if attempt < attempts:
            time.sleep(2 ** (attempt - 1))
    raise ResearchError(f"Gave up after {attempts} attempts: {problem}")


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
    about_person = names_person(p.name, everything)
    if not about_person and not any(mentions(name, everything) for name in certain):
        return "mentions neither the person nor the company"

    if set(page["found_by"]) <= HEADLINE_SEARCHES and not about_person:
        if INVESTOR_TITLE.search(title):
            return "analyst or shareholder story"
        if STOCK_TITLE.search(title) and not BUSINESS_REASON.search(title):
            return "about the share price, with no business reason"
        if not any(mentions(name, title) for name in possible):
            return "company is not in the headline"

    # Regional copies of one page share a site and title. Job adverts can too, but may be separate
    # roles. Old saved runs mark them only by the search that found them.
    if "job" not in page and "finance_jobs" not in page["found_by"]:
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
        page["source_type"] = source_type(page["url"], p.company, title=page["title"])
        page["read_in_full"] = False
        reason = drop_reason(page, p, seen_titles)
        if reason:
            outcome.dropped.append({**page, "dropped": reason})
        else:
            outcome.pages.append(page)

    adverts = job_adverts(outcome, p)
    read_in_full(outcome, p, api_key)
    outcome.pages += adverts  # added last, so they are never sent to Tavily to be read
    return outcome


def job_adverts(found: Research, p: Prospect) -> list[dict]:
    """Open finance roles from the job feed. A feed that fails is reported and research carries on."""
    from pipeline.jobs import finance_jobs  # imported here because jobs.py imports this file

    try:
        adverts = finance_jobs(p, found.pages)
    except ResearchError as error:
        found.failed["job_board"] = str(error)
        return []
    # The feed's copy is better than a search result for the same advert.
    urls = {page["url"] for page in adverts}
    found.pages = [page for page in found.pages if page["url"].rstrip("/") not in urls]
    found.dropped = [page for page in found.dropped if page["url"].rstrip("/") not in urls]
    return adverts


def usefulness(page: dict, p: Prospect) -> tuple[int, str]:
    """How much a page deserves to be read in full: points, then the newer page wins a tie."""
    published = iso_date(page["published"]) or ""
    # Halved, so that an old or unrelated page does not win just for being on the company's site.
    points = STRENGTH[page["source_type"]] // 2
    if names_person(p.name, f"{page['title']} {page['text']}"):
        points += 4
    if published:
        recent = clock.today() - date.fromisoformat(published) <= timedelta(days=365)
        points += 2 if recent else -2
    if BUSINESS_REASON.search(page["title"]):
        points += 2  # the headline is about results, costs, a deal or a restructure
    points += len(set(page["found_by"])) - 1  # found by several searches
    return points, published


def choose_pages(pages: list[dict], p: Prospect) -> list[dict]:
    """The pages to read in full: the most useful ones, at most one copy of each story."""
    readable = [
        page
        for page in pages
        if page["source_type"] != "profile"
        and not any(is_on(page["url"], domain) for domain in UNREADABLE_DOMAINS)
    ]
    best = [max(story["pages"], key=lambda x: usefulness(x, p)) for story in group_stories(readable)]
    return sorted(best, key=lambda x: usefulness(x, p), reverse=True)[:FULL_PAGES]


def extract_pages(urls: list[str], api_key: str) -> list[dict]:
    """One request for all the pages. Tavily opens them; this app never does.

    A saved answer up to a day old is reused. An answer with no readable page is not saved.
    """
    body = {"urls": urls, "extract_depth": "basic", "format": "text", "timeout": 30}

    def call() -> list[dict]:
        results = _send(EXTRACT_URL, body, api_key)["results"]
        if not results:
            raise ResearchError("Tavily could not read any of the chosen pages.")
        return results

    return cached("tavily-extract", body, call, max_age=DAY)


def clean_page(raw: str) -> str:
    """Keep the sentences of a web page, cut to the limit.

    Menus, buttons and lists of headlines rarely end like a sentence, so they are left out. The line just
    before a sentence is kept, because it can say who is speaking. A gap mark shows where lines were
    removed, so a quote can't join two separate passages.
    """
    raw = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw)  # pictures
    raw = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", raw)  # links: keep the words
    kept, removed, length = [], [], 0
    for line in filter(None, map(str.strip, raw.splitlines())):
        if length > 500 and len(line) < 60 and OTHER_STORIES.match(line):
            break
        if len(line.split()) >= 5 and line.rstrip("\"'\u201d\u2019)*_").endswith((".", "!", "?", ":")):
            if kept and removed:
                kept += [GAP, removed[-1]] if len(removed) > 1 else removed
            kept.append(line)
            removed = []
            length += len(line)
        else:
            removed.append(line)
    return "\n".join(kept)[:MAX_PAGE_CHARS]


def read_in_full(found: Research, p: Prospect, api_key: str) -> None:
    """Add the full text to the most useful pages. If that fails, the search extracts are kept."""
    chosen = choose_pages(found.pages, p)
    if not chosen:
        return
    try:
        results = extract_pages([page["url"] for page in chosen], api_key)
    except ResearchError as error:
        found.failed["full_text"] = str(error)
        return
    texts = {item["url"].rstrip("/"): item.get("raw_content") or "" for item in results}
    for page in chosen:
        full = clean_page(texts.get(page["url"].rstrip("/"), ""))
        if len(full) > len(page["text"]):  # otherwise the page was not really readable
            # The extracts stay, so a quote found only there can still be checked.
            page["text"] = f"{full}\n{GAP}\n{page['text']}"
            page["read_in_full"] = True


def recover(found: Research, p: Prospect, other_names: list[dict]) -> list[dict]:
    """Bring back pages dropped only because they use another name for the company.

    The other names also show which addresses are the company's own, so every page is labelled again.
    """
    for page in found.pages + found.dropped:
        page["source_type"] = source_type(page["url"], p.company, other_names, page["title"])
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
    found.pages += recovered
    found.dropped = still_dropped
    return recovered


def refilter(saved: dict, p: Prospect) -> Research:
    """Load saved research using today's filters, in case it was saved before a rule changed."""
    found, seen = Research(failed=saved.get("failed") or {}), set()
    for page in saved["pages"] + saved["dropped"]:
        page = {key: value for key, value in page.items() if key not in ("dropped", "mentions")}
        page.setdefault("source_type", source_type(page["url"], p.company, title=page["title"]))
        page.setdefault("read_in_full", False)
        reason = drop_reason(page, p, seen)
        if reason:
            found.dropped.append({**page, "dropped": reason})
        else:
            found.pages.append(page)
    return found
