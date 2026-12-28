"""Compare names the way a person would: "Adyen N.V.", "ADYEN" and "Adyen" are the same."""

import re
import unicodedata

LEGAL_ENDINGS = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "llc", "llp", "lp", "ltd",
    "limited", "plc", "pvt", "private", "pte", "pty", "gmbh", "ag", "nv", "bv", "sa", "se", "ab", "spa",
}

# Words around a person's name that are not part of it. Left out on purpose because they are also surnames:
# "Ma", "Do", "Ba", and "V" or "VI".
TITLES = {"dr", "mr", "mrs", "ms", "miss", "mx", "prof", "professor", "sir", "dame", "rev"}
NAME_ENDINGS = {
    "jr", "jnr", "sr", "snr", "ii", "iii", "iv", "esq", "phd", "md", "jd", "mba", "llm", "cpa", "cfa",
    "cma", "aca", "acca", "fca", "fcca", "cima", "fcma", "frm", "pmp",
}
# Letters that Unicode does not split into a plain letter and an accent.
LETTERS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ð": "d", "ı": "i", "æ": "ae", "œ": "oe", "þ": "th"})

# Common English first names: the formal name, then what people are called instead.
NICKNAMES = {
    formal: set(short.split())
    for formal, short in {
        "abigail": "abby abbie gail", "alexander": "alex sandy xander", "alexandra": "alex sandra lexi",
        "amanda": "mandy", "andrew": "andy drew", "anthony": "tony", "barbara": "barb barbie",
        "benjamin": "ben benji benny", "catherine": "cathy cath cat kate katie", "charles": "charlie chuck chas",
        "christina": "chris tina christy chrissy", "christine": "chris chrissy christy",
        "christopher": "chris topher kit", "cynthia": "cindy", "daniel": "dan danny", "david": "dave davy davey",
        "deborah": "deb debbie debby", "donald": "don donnie", "dorothy": "dot dottie", "edward": "ed eddie ted ned",
        "elizabeth": "liz lizzie beth betty betsy eliza libby", "frances": "fran frannie", "francis": "frank fran",
        "frederick": "fred freddie freddy", "gerald": "gerry jerry", "gregory": "greg gregg",
        "jacqueline": "jackie", "james": "jim jimmy jamie", "jeffrey": "jeff", "jennifer": "jen jenny jenn",
        "jessica": "jess jessie", "john": "johnny jack", "jonathan": "jon jonny", "joseph": "joe joey",
        "joshua": "josh", "katherine": "kathy kath kate katie kat kitty", "kenneth": "ken kenny",
        "kimberly": "kim", "lawrence": "larry laurie", "margaret": "maggie meg peggy marge",
        "matthew": "matt matty", "michael": "mike mikey mick micky", "nathaniel": "nate nat nathan",
        "nicholas": "nick nicky", "pamela": "pam", "patricia": "pat patty trish tricia", "patrick": "pat paddy",
        "peter": "pete", "rebecca": "becky becca", "richard": "rick ricky rich richie dick",
        "robert": "rob robbie bob bobby bert", "ronald": "ron ronnie", "samantha": "sam sammy",
        "samuel": "sam sammy", "stephanie": "steph", "stephen": "steve stevie", "steven": "steve stevie",
        "susan": "sue susie suzy", "theodore": "ted teddy theo", "thomas": "tom tommy", "timothy": "tim timmy",
        "victoria": "vicky vicki tori", "william": "will willy bill billy liam", "zachary": "zach zack",
    }.items()
}


def simplify(text: str) -> str:
    """Lower case, no accents or punctuation, and "&" or "+" written as "and"."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold().translate(LETTERS)
    text = re.sub(r"\b([^\W\d_])['’‘ʼ](?=\w\w)", r"\1", text)  # o'brien -> obrien, but "adyen's" is unchanged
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


def plain_name(name: str) -> str:
    """A person's name without titles and endings: "Dr. Amy Lee, CPA" is "Amy Lee".

    Two words are always kept, so "Ed Sr" or "Miss Van" stay whole.
    """
    def key(word: str) -> str:
        return re.sub(r"\W", "", word).casefold()  # "Ph.D.," -> "phd"

    words = name.split()
    typed = len(words)
    while len(words) > 2 and key(words[-1]) in NAME_ENDINGS:
        words.pop()
    while len(words) > 2 and key(words[0]) in TITLES:
        words.pop(0)
    # An untouched name is returned exactly as typed, so its searches don't change.
    return name if len(words) == typed else " ".join(words).rstrip(",")


def name_words(name: str) -> list[str]:
    """The simplified words that identify a person: no title, ending or middle initial."""
    words = simplify(plain_name(name)).split()
    return [word for place, word in enumerate(words) if len(word) > 1 or place in (0, len(words) - 1)]


def first_names(first: str) -> set[str]:
    """A simplified first name and every other way it may be written.

    Not a chain: "chris" goes with "christopher" and with "christine", but those two don't go together.
    """
    forms = {first}
    for formal, short in NICKNAMES.items():
        if first == formal or first in short:
            forms |= short | {formal}
    return forms


def other_forms(name: str) -> list[str]:
    """The same full name with the first name written other ways: "Dave Smith" gives "David Smith"."""
    first, *rest = plain_name(name).split() or [""]
    first = simplify(first)
    others = sorted(first_names(first) - {first}, key=lambda form: (form not in NICKNAMES, form))  # formal first
    return [" ".join([form.title(), *rest]) for form in others]


def also_written(name: str) -> str:
    """A line for the AI about other forms of the name. Empty for most names, so their prompts don't change."""
    forms = other_forms(name)
    if not forms:
        return ""
    return f"\nThe first name may also be written another way ({', '.join(forms)}). It can be the same person."


def names_person(name: str, text: str) -> bool:
    """Like mentions, but for a person: titles, endings, a middle initial and nicknames don't matter."""
    words = name_words(name)
    if not words:
        return False
    first = "|".join(re.escape(form) for form in first_names(words[0]))
    pattern = r"( \w)? ".join([f"(?:{first})"] + [re.escape(word) for word in words[1:]])
    return bool(re.search(rf"\b{pattern}\b", simplify(text)))


def same_person(a: str, b: str) -> bool:
    """True if two typed names are probably one person. The whole name must agree."""
    first, second = name_words(a), name_words(b)
    return bool(first and second) and first[1:] == second[1:] and second[0] in first_names(first[0])
