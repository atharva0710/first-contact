"""Compare names the way a person would: "Adyen N.V.", "ADYEN" and "Adyen" are the same."""

import re
import unicodedata

LEGAL_ENDINGS = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "llc", "llp", "lp", "ltd",
    "limited", "plc", "pvt", "private", "pte", "pty", "gmbh", "ag", "nv", "bv", "sa", "se", "ab", "spa",
}


def simplify(text: str) -> str:
    """Lower case, no accents or punctuation, and "&" or "+" written as "and"."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = re.sub(r"(?<=\b\w)\.(?=\w\b)", "", text)  # n.v. -> nv.
    text = re.sub(r"\s[&+]\s", " and ", text)
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def short_company(company: str) -> str:
    """The company name without legal endings, as written: "Adyen N.V." -> "Adyen"."""
    words = company.split()
    while len(words) > 1 and simplify(words[-1]) in LEGAL_ENDINGS:
        words.pop()
    return " ".join(words).rstrip(",")


def mentions(name: str, text: str) -> bool:
    """True if the whole name appears, so "Meta" does not match "metadata"."""
    return f" {simplify(name)} " in f" {simplify(text)} "


def names_person(name: str, text: str) -> bool:
    """Like mentions, but a middle initial may be there or not: "David Smith" is "David G. Smith"."""
    words = simplify(name).split()
    words = [word for place, word in enumerate(words) if len(word) > 1 or place in (0, len(words) - 1)]
    pattern = r"( \w)? ".join(re.escape(word) for word in words)
    return bool(words) and bool(re.search(rf"\b{pattern}\b", simplify(text)))
