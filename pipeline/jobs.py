"""Open finance roles from the free public Greenhouse and Lever job feeds.

A board is used only when we are sure it is this company's: another company's hiring must never be
shown as theirs. No key is needed and nothing is sent but the board's name. Job text is written by
strangers, so it is treated like any other page.
"""

import html
import json
import re
from datetime import datetime, timezone

import requests

from pipeline.cache import DAY, cached
from pipeline.names import mentions, short_company, simplify
from pipeline.research import Prospect, ResearchError
from pipeline.sources import JOB_BOARD_DOMAINS, is_on

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/"
LEVER = {"": "https://api.lever.co/v0/postings/", ".eu": "https://api.eu.lever.co/v0/postings/"}
BOARD_LINKS = {
    "greenhouse": re.compile(r"(?:job-)?boards(\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
    "lever": re.compile(r"jobs(\.eu)?\.lever\.co/([\w-]+)"),
}
TIMEOUT = 5  # seconds: adverts are a bonus, so research doesn't wait long for them
MAX_JOBS = 3
MAX_JOB_CHARS = 2_000

# Titles closest to accounts payable come first, then accounting, then the rest of finance.
PAYABLE = r"accounts payable|procure[- ]to[- ]pay|\bp2p\b|\bap(/ar)? (specialist|clerk|analyst|accountant|manager|lead|supervisor|associate|coordinator)"
ACCOUNTING = r"accounts receivable|\bar (specialist|clerk|analyst|accountant|manager|lead|supervisor|associate|coordinator)|\baccount(ant|ing)\b|\bcontroller(ship)?\b|\bbilling\b"
OTHER_FINANCE = r"\b(finance|financial|treasury|payroll)\b"
RANKS = [re.compile(pattern, re.IGNORECASE) for pattern in (PAYABLE, ACCOUNTING, OTHER_FINANCE)]
# Titles with a finance word that are not jobs in the company's finance team.
NOT_FINANCE = re.compile(
    r"\b(engineer(ing)?|developer|software|sales|account executive|advis[oe]r|consultant|representative"
    r"|marketing|designer|recruiter|product|(document|quality|production|inventory|traffic) controller)\b",
    re.IGNORECASE,
)


def finance_jobs(p: Prospect, pages: list[dict]) -> list[dict]:
    """At most three open finance roles as ready-made pages, or [] if there is no board we are sure of."""
    try:
        for kind, region, token, linked in _candidates(p, pages):
            find = _greenhouse if kind == "greenhouse" else _lever
            if found := find(p, pages, region, token, linked):
                return found
        return []
    except (KeyError, TypeError, AttributeError) as error:
        raise ResearchError(f"A job board answered in an unexpected way ({type(error).__name__}).")


def _candidates(p: Prospect, pages: list[dict]) -> list[tuple[str, str, str, bool]]:
    """(feed, region, board name, linked). Boards the research pages link to come before guesses."""
    company = short_company(p.company)
    found: dict[tuple[str, str, str], bool] = {}
    for page in pages:
        # A board found by the search is not evidence for itself, so only other pages count.
        if any(is_on(page["url"], domain) for domain in JOB_BOARD_DOMAINS):
            continue
        text = f"{page['title']} {page['text']}"
        if mentions(company, text):
            for kind, pattern in BOARD_LINKS.items():
                for region, token in pattern.findall(text):
                    found[kind, region, token.lower()] = True
    words = simplify(company).split()
    for token in dict.fromkeys(["".join(words), "-".join(words)]):
        for key in (("greenhouse", "", token), ("lever", "", token), ("lever", ".eu", token)):
            found.setdefault(key, False)
    return [(*key, linked) for key, linked in found.items()]


def _get(url: str):
    """The feed's JSON, or None if there is no such board. Saved for a day, including "no board"."""

    def call():
        try:
            response = requests.get(url, timeout=TIMEOUT)
            if response.status_code == 404:
                return None
            if response.ok:
                return response.json()
            problem = f"it returned {response.status_code}"
        except (requests.RequestException, ValueError) as error:
            problem = type(error).__name__
        raise ResearchError(f"Could not read a job board ({problem}), so open roles may be missing.")

    return cached("jobs", {"url": url}, call, max_age=DAY)


def _sure(p: Prospect, pages: list[dict], linked: bool, board_text: str) -> bool:
    """A one-word name is often shared, so it also needs a link to the board or the company's own domain."""
    if linked or len(simplify(short_company(p.company)).split()) > 1:
        return True
    for page in pages:
        if page.get("source_type") == "company":
            domain = re.sub(r"^https?://(www\.|ir\.|careers\.)?([^/:]+).*", r"\2", page["url"])
            if re.search(rf"(?<![\w-]){re.escape(domain)}(?![\w-]|\.\w)", board_text, re.IGNORECASE):
                return True
    return False


def _rank(title: str) -> int | None:
    """How close a title is to accounts payable work, or None if it is not a finance role."""
    if NOT_FINANCE.search(title):
        return None
    return next((rank for rank, pattern in enumerate(RANKS) if pattern.search(title)), None)


def _finance(jobs: list[dict], title: str) -> list[dict]:
    ranked = [job for job in jobs if _rank(job[title]) is not None]
    return sorted(ranked, key=lambda job: _rank(job[title]))[:MAX_JOBS]


def plain_text(markup: str) -> str:
    """HTML with escaped entities, as Greenhouse sends it, to plain lines of text."""
    text = html.unescape(markup)
    text = re.sub(r"(?i)</(p|li|div|h\d|ul|ol)>|<br\s*/?>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return "\n".join(filter(None, (" ".join(line.split()) for line in text.splitlines())))


def _page(p: Prospect, url: str, title: str, location: str | None, body: str, posted: str | None, board: str) -> dict:
    company = short_company(p.company)
    where = f" Location: {location}." if location else ""
    return {
        "url": url,
        "title": f"{title} - job advert at {company}",
        "text": f"{company} job advert: {title}.{where}\n{body}"[:MAX_JOB_CHARS],
        "published": posted,
        "found_by": ["job_board"],
        "source_type": "job_board",
        "read_in_full": False,
        "job": {"status": "open", "reason": f"Listed on the company's {board} job board when checked.", "posted": posted},
    }


def _greenhouse(p: Prospect, pages: list[dict], region: str, token: str, linked: bool) -> list[dict]:
    board = _get(f"{GREENHOUSE}{token}")
    name = simplify(short_company(p.company))
    if not board or simplify(short_company(board["name"])) != name:
        return []
    listing = _get(f"{GREENHOUSE}{token}/jobs?content=true")
    if not listing or not _sure(p, pages, linked, json.dumps([board, listing])):
        return []
    found = []
    for job in _finance(listing["jobs"], "title"):
        # Only the single-job answer says when the role was first published.
        single = _get(f"{GREENHOUSE}{token}/jobs/{job['id']}") or {}
        posted = (single.get("first_published") or "")[:10] or None
        url = f"https://boards{region}.greenhouse.io/{token}/jobs/{job['id']}"
        location = (job.get("location") or {}).get("name")
        found.append(_page(p, url, job["title"], location, plain_text(job.get("content") or ""), posted, "Greenhouse"))
    return found


def _lever(p: Prospect, pages: list[dict], region: str, token: str, linked: bool) -> list[dict]:
    postings = _get(f"{LEVER[region]}{token}?mode=json")
    if not postings:
        return []
    texts = [
        "\n".join(job.get(key) or "" for key in ("openingPlain", "descriptionPlain", "additionalPlain"))
        for job in postings
    ]
    # Lever gives no company name. A company describes itself in most of its adverts, while a
    # recruiter or supplier names a client in only a few.
    named = sum(mentions(short_company(p.company), text) for text in texts)
    if named * 2 <= len(postings) or not _sure(p, pages, linked, json.dumps(postings)):
        return []
    found = []
    for job in _finance(postings, "text"):
        url = f"https://jobs{region}.lever.co/{token}/{job['id']}"
        location = (job.get("categories") or {}).get("location")
        body = "\n".join(job.get(key) or "" for key in ("descriptionPlain", "additionalPlain"))
        found.append(_page(p, url, job["text"], location, body, _lever_date(job.get("createdAt")), "Lever"))
    return found


def _lever_date(created) -> str | None:
    """createdAt is not in Lever's documentation, so use it only if it is a believable time."""
    earliest = datetime(2010, 1, 1, tzinfo=timezone.utc).timestamp() * 1000
    latest = (datetime.now(timezone.utc).timestamp() + DAY) * 1000
    if not isinstance(created, int) or not earliest <= created <= latest:
        return None
    return datetime.fromtimestamp(created / 1000, timezone.utc).date().isoformat()
