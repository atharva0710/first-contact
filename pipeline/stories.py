"""Group copies of one article, and check quotes against the text we saved.

A press release on ten sites is one piece of evidence, not ten.
"""

import re
from email.utils import parsedate_to_datetime

from pipeline.names import simplify
from pipeline.sources import STRENGTH

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
GAP = "[...]"  # marks where the search engine skipped part of a page
# What our story separator is made of. Pages may not contain it.
SEPARATOR_LIKE = re.compile(r"[=\uff1d\u2550](\s*[=\uff1d\u2550])+")


def iso_date(value: str | None) -> str | None:
    if not value:
        return None
    if re.match(r"\d{4}-\d{2}-\d{2}", value):
        return value[:10]
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        return None


def headline(title: str) -> str:
    """The title without a trailing site name: "Acme grows | Yahoo" -> "acme grows"."""
    main = re.split(r"\s+[|–—]\s+", title)[0]
    return simplify(re.sub(r"\s+-\s+[^-]{1,30}$", "", main) or title)


def group_stories(pages: list[dict]) -> list[dict]:
    """Copies share a headline of five or more words. Shorter titles and adverts stay separate.

    Within a story the strongest source comes first, so it is the one a quote is credited to.
    """
    groups: dict[str, list[dict]] = {}
    for page in pages:
        key = headline(page["title"])
        if len(key.split()) < 5 or "job" in page:
            key = page["url"]
        groups.setdefault(key, []).append(page)
    stories = []
    for number, copies in enumerate(groups.values(), start=1):
        copies.sort(key=lambda page: -STRENGTH[page.get("source_type", "other")])
        dates = sorted(filter(None, (iso_date(page["published"]) for page in copies)))
        stories.append(
            {
                "id": number,
                "title": copies[0]["title"],
                "published": dates[0] if dates else None,
                "job": copies[0].get("job"),
                "pages": copies,
            }
        )
    return stories


def as_text(stories: list[dict]) -> str:
    """What the AI reads. Email addresses are removed: we never need them.

    Pages are written by strangers, so text that looks like our story separator is weakened, and a
    title is kept to one line. Only punctuation changes, so quotes still match the saved text.
    """
    parts = []
    for story in stories:
        passages = dict.fromkeys(page["text"].strip() for page in story["pages"])
        title = SEPARATOR_LIKE.sub("-", " ".join(story["title"].split()))
        body = SEPARATOR_LIKE.sub("-", f"\n{GAP}\n".join(passages))
        advert = f"\nJob advert status: {story['job']['status']}" if story["job"] else ""
        parts.append(
            f"=== STORY {story['id']} ===\nTitle: {title}\n"
            f"Published: {story['published'] or 'unknown'}{advert}\n"
            + EMAIL.sub("[email removed]", body)
        )
    return "\n\n".join(parts)


def find_quote(quote: str, story: dict) -> dict | None:
    """The page that really contains the quote, or None. Gaps can't be bridged."""
    wanted = simplify(quote)
    if len(wanted.split()) < 4:
        return None
    for page in story["pages"]:
        for passage in [page["title"], *page["text"].split(GAP)]:
            if f" {wanted} " in f" {simplify(passage)} ":
                return page
    return None
