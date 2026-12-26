"""What kind of source a page is, judged from its address alone.

A filing or the company's own page is better evidence than a profile site. When unsure, the answer
is "other", so a page is never treated as stronger than it is.
"""

import re
from urllib.parse import urlsplit

from pipeline.names import short_company, simplify

SOURCE_TYPES = ("filing", "company", "press_release", "news", "profile", "other")
STRENGTH = {"filing": 5, "company": 5, "press_release": 4, "news": 3, "profile": 1, "other": 1}
LABELS = {
    "filing": "Company filing",
    "company": "Company website",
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
    "accesswire.com", "accessnewswire.com", "newswire.ca", "prweb.com",
]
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


def _is_company_site(url: str, company: str, other_names: list[dict]) -> bool:
    """Compare the main part of the address: "adyen" in www.adyen.com or careers.adyen.com."""
    parts = (urlsplit(url).hostname or "").split(".")
    if len(parts) < 2:
        return False
    # Endings such as .co.uk and .com.au take two parts.
    two_part = len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "net"}
    main, ending = parts[-3 if two_part else -2], parts[-1]
    main = main.replace("-", "")
    # The second form is for names that are themselves addresses, such as monday.com.
    return bool({main, main + ending} & _address_names(company, other_names))


def source_type(url: str, company: str, other_names: list[dict] | None = None) -> str:
    """One of SOURCE_TYPES. The first rule that matches wins."""
    if any(is_on(url, domain) for domain in FILING_DOMAINS):
        return "filing"
    if _is_company_site(url, company, other_names or []):
        return "company"
    if any(is_on(url, domain) for domain in WIRE_DOMAINS):
        return "press_release"
    path = urlsplit(url).path
    if any(is_on(url, site) and re.search(mark, path) for site, mark in WIRE_COPIES.items()):
        return "press_release"
    if any(is_on(url, domain) for domain in PROFILE_DOMAINS):
        return "profile"
    if any(is_on(url, domain) for domain in NEWS_DOMAINS):
        return "news"
    return "other"
