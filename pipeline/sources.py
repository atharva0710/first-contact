"""What kind of source a page is, judged from its address (and sometimes its title).

A filing or the company's own page is better evidence than a profile site. When unsure, the answer
is "other", so a page is never treated as stronger than it is.
"""

import re
from urllib.parse import urlsplit

from pipeline.names import short_company, simplify

SOURCE_TYPES = ("filing", "company", "job_board", "press_release", "news", "profile", "other")
STRENGTH = {"filing": 5, "company": 5, "job_board": 5, "press_release": 4, "news": 3, "profile": 1, "other": 1}
LABELS = {
    "filing": "Company filing",
    "company": "Company website",
    "job_board": "Company job board",
    "press_release": "Press release",
    "news": "News",
    "profile": "Profile or data page",
    "other": "Other website",
}

FILING_DOMAINS = [
    "sec.gov", "sedarplus.ca", "company-information.service.gov.uk", "data.fca.org.uk",
]
WIRE_DOMAINS = [
    "prnewswire.com", "prnewswire.co.uk", "globenewswire.com", "businesswire.com",
    "accesswire.com", "accessnewswire.com", "newswire.ca", "prweb.com", "einpresswire.com",
]
# Many news sites put paid announcements under an address like these.
RELEASE_PATH = re.compile(r"/(press-releases?|news-releases?|newswire|pr)/", re.IGNORECASE)
# Well-known sites that also republish announcements, and what the address then contains.
WIRE_COPIES = {
    "nasdaq.com": r"^/press-release/",
    "markets.ft.com": r"^/data/announce/",
    "morningstar.com": r"^/news/pr-newswire/",
    "manilatimes.net": r"/tmt-newswire/",
    "tradingview.com": r"^/news/(prnewswire|globenewswire|businesswire):",
}
NEWS_DOMAINS = [
    "reuters.com", "apnews.com", "bloomberg.com", "ft.com", "wsj.com", "nytimes.com", "cnbc.com",
    "bbc.com", "bbc.co.uk", "theguardian.com", "forbes.com", "fortune.com", "businessinsider.com",
    "techcrunch.com", "finance.yahoo.com", "nasdaq.com", "morningstar.com", "cfodive.com", "cfo.com",
]
PROFILE_DOMAINS = [
    "linkedin.com", "tavily.com", "crunchbase.com", "dealroom.co", "pitchbook.com", "tracxn.com",
    "craft.co", "owler.com", "theorg.com",
    # Databases of deals and company figures.
    "fundz.net", "cbinsights.com", "growjo.com", "mergr.com", "privco.com", "getlatka.com",
]
JOB_BOARD_DOMAINS = [
    "boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io",
    "job-boards.eu.greenhouse.io", "jobs.lever.co", "jobs.eu.lever.co",
]
# Words that companies often leave out of their web address: "Lakeland Industries" is lakeland.com.
DROPPED_FROM_ADDRESSES = {"industries", "group", "holdings", "technologies", "international"}


def is_on(url: str, domain: str) -> bool:
    """True for the domain and its subdomains, but not for look-alikes such as sec.gov.evil.com."""
    host = urlsplit(url).hostname or ""
    return host == domain or host.endswith("." + domain)


def _address_names(company: str, other_names: list[dict]) -> set[str]:
    """How the company's name could be written in its web address.

    A name that could mean something else ("Precision") is not used.
    """
    names = [short_company(company)]
    names += [short_company(n["name"]) for n in other_names if not n["could_mean_other"]]
    written = set()
    for name in names:
        words = simplify(name).split()
        written.add("".join(words))
        while len(words) > 1 and words[-1] in DROPPED_FROM_ADDRESSES:
            words.pop()
            written.add("".join(words))
    return written - {""}


def _signed_by(title: str, company: str) -> bool:
    """True if the title ends with the company's name as the site's name: "... - Acme Foods"."""
    parts = re.split(r"\s+[-|–—]\s+", title)
    return len(parts) > 1 and simplify(short_company(parts[-1])) == simplify(short_company(company))


def _is_company_site(url: str, company: str, other_names: list[dict], title: str) -> bool:
    """Compare the main part of the address: "adyen" in www.adyen.com or careers.adyen.com."""
    parts = (urlsplit(url).hostname or "").split(".")
    if len(parts) < 2:
        return False
    # Endings such as .co.uk and .com.au take two parts.
    two_part = len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "net"}
    main, ending = parts[-3 if two_part else -2], parts[-1]
    main = main.replace("-", "")
    # The second form is for names that are themselves addresses, such as monday.com.
    if {main, main + ending} & _address_names(company, other_names):
        return True
    # charcuterie.com for "Charcuterie Artisans": the first words alone prove little, so the page
    # must also sign itself with the full name.
    words = simplify(short_company(company)).split()
    starts = {"".join(words[:n]) for n in range(1, len(words))}
    return main in starts and _signed_by(title, company)


def source_type(url: str, company: str, other_names: list[dict] | None = None, title: str = "") -> str:
    """One of SOURCE_TYPES. The first rule that matches wins."""
    if any(is_on(url, domain) for domain in FILING_DOMAINS):
        return "filing"
    if any(is_on(url, domain) for domain in JOB_BOARD_DOMAINS):
        return "job_board"
    if _is_company_site(url, company, other_names or [], title):
        return "company"
    if any(is_on(url, domain) for domain in WIRE_DOMAINS):
        return "press_release"
    path = urlsplit(url).path
    if any(is_on(url, site) and re.search(mark, path) for site, mark in WIRE_COPIES.items()):
        return "press_release"
    if any(is_on(url, domain) for domain in PROFILE_DOMAINS):
        return "profile"
    if RELEASE_PATH.search(path):
        return "press_release"
    if any(is_on(url, domain) for domain in NEWS_DOMAINS):
        return "news"
    return "other"
