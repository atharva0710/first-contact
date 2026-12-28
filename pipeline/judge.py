"""Step 4: decide how each fact may be used, and build a short company picture.

hook    used in the email automatically
choose  used only if the rep picks it, after reading why to be careful
avoid   never used, shown only to the rep

The AI rates each fact and may flag one as sensitive. Code alone then decides the level from the rules
below.
"""

import json
import re
import tomllib
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from pipeline import clock
from pipeline.ai import ask
from pipeline.extract import LINK, numbers
from pipeline.research import Prospect
from pipeline.sources import STRENGTH

SELLER_FILE = Path(__file__).parent.parent / "seller.toml"

WEIGHTS = {"role_relevance": 35, "seller_fit": 30, "recency": 15, "source": 10, "specificity": 10}
# The most recency an event can get when we only know when an article about it was published. It is below
# every rating a usable date can earn, so an unknown date always costs points.
PUBLISHED_RECENCY_CAP = 1
MINIMUM_HOOK_SCORE = 60
LEVELS = ["hook", "choose", "avoid"]

INTRUSIVE = "Debt or falling profits can feel intrusive to mention."
NO_LINK = "It has no clear link to what Zamp sells."
# Words that mean a fact is never used: the code's backstop if the AI misses one. The same pattern checks
# finished emails, so it looks for phrases where a single word ("cut", "recall", "fire") is usually harmless.
# In these patterns a space means any run of spaces, and nothing reaches past the end of a sentence.
NUMBER = (r"(?:\d[\d,.]*%?|hundreds|thousands|dozens|one|two|three|four|five|six|ten|half|"
          r"a (?:quarter|third|fifth|tenth))")
# Words allowed between a verb and what it cuts: "cutting about 5% of its workforce".
FILLER = (rf"(?:(?:about|around|nearly|roughly|approximately|some|up to|more than|at least|over|another|a further|"
          rf"an additional|its|their|the|of|a|an|percent|per cent|global|corporate|management|full-time|{NUMBER}) ){{0,6}}")
# After a number, up to two describing words: "300 sales positions", but not "30 minutes for staff".
DESCRIBED = rf"(?:{NUMBER} (?:(?!(?:minutes|hours|days|weeks|for|per|by|from|to|in|on|and|with)\b)[\w-]+ ){{0,2}})?"
PEOPLE = r"(?:jobs|positions|roles|staff|employees|workers|workforce|headcount|head count)"
SITE = r"(?:plants?|factory|factories|facility|facilities|mills?|warehouses?|stores?|sites?|offices?|branch|branches)"

JOB_LOSSES = [
    r"lay(?:s|ing)?(?:-| )?offs?", r"laid(?:-| )off", r"severance", r"redundanc\w+", r"made redundant",
    r"furlough\w*", r"downsiz\w+",
    # "cut 200 jobs", but not "reduced headcount growth" or "cut staff time"
    rf"(?:cut|cuts|cutting|slash\w*|eliminat\w+|axe[sd]?|axing|shed|sheds|shedding|reduc\w+|trim\w*) {FILLER}{DESCRIBED}"
    rf"{PEOPLE}(?!-| (?:growth|needs?|time|hours|costs?|turnover|workload)\b)",
    r"(?:job|staff|workforce|headcount|head count|position|role) (?:cuts?|reductions?|losses|eliminations?)",
    rf"(?:cuts?|reductions?) (?:to|in|of) {FILLER}{PEOPLE}",
    r"(?:jobs|positions|roles) (?:(?:are|were|will|to|be|being|been|have) ){0,3}"
    r"(?:cut|lost|axed|eliminated|slashed|at risk)",
    r"(?:staff|employees|workers|people) (?:(?:are|were|was|will|be|being|been|have) ){0,3}(?:let go|dismissed|sacked)",
    rf"(?:let(?:s|ting)? go(?: of)?|sack(?:s|ed|ing)) {FILLER}{DESCRIBED}{PEOPLE}",
    # "will close its Ohio factory", but not "closed the books" or "closed the acquisition"
    rf"(?:clos(?:e|es|ed|ing)|shut(?:s|ting)?(?: down)?) (?:its|the|a|an|their|several|{NUMBER}) "
    rf"(?:(?!(?:books?|back|loop|across|gap|between|for|of|in|at|on|with)\b)[\w'-]+ ){{0,2}}"
    rf"{SITE}(?! (?:acquisition|deal|purchase|sale|lease)\b)",
    rf"{SITE} (?:closures?|shutdowns?)", rf"{SITE} (?:will|to) (?:close|shut)", rf"closure of (?:[\w'-]+ ){{0,3}}{SITE}",
]
MONEY_TROUBLE = [
    r"bankrupt\w*", r"insolven\w+", r"chapter 11", r"receivership", r"receivers? appointed", r"going concern",
    r"(?:went|goes|going|gone|entered|enters|placed|put|fell)(?: in| into)? (?:voluntary )?(?:administration|liquidation)",
    r"(?:in|into|under|faces|facing) liquidation", r"appoint\w* (?:of )?(?:administrators|liquidators)",
    r"winding(?:-| )up", r"ceas(?:e|es|ed|ing) (?:trading|operations)", r"delist\w*",
    r"default(?:s|ed|ing)? on (?:[\w$-]+ ){0,3}(?:loans?|debts?|bonds?|notes|payments?|obligations?)",
    r"(?:loan|debt|bond) defaults?", r"missed (?:a |its )?(?:debt|loan|interest|bond) payments?",
    r"(?:breach\w*|violat\w+) (?:[\w-]+ ){0,3}covenants?", r"covenant breach\w*",
]
LEGAL_AND_MISCONDUCT = [
    r"lawsuits?", r"sued|sues|suing", r"litigation", r"class(?:-| )action", r"investigat\w+", r"subpoena\w*",
    r"indict\w*", r"arrest(?:s|ed)?", r"convicted|conviction", r"(?:pleads?|pleaded|pled|found) guilty", r"guilty plea",
    r"(?:criminal|faces|facing|filed|brought) charges", r"charged with (?:theft|conspiracy|manslaughter|a crime)",
    r"fraud\w*", r"brib\w+", r"corruption", r"embezzl\w+", r"money(?:-| )laundering", r"launder(?:ed|ing) money",
    r"insider trading", r"price(?:-| )fixing", r"tax evasion", r"antitrust", r"sanctions (?:violations?|breach\w*)",
    r"misconduct", r"harass\w+", r"(?:sexual|racial) (?:abuse|assault|discrimination)",
    r"discrimination (?:claims?|suit|case)", r"allegations?|alleged(?:ly)?|accused of", r"scandals?", r"whistleblow\w*",
    r"fined", r"(?:million|billion) fine", r"(?:regulatory|criminal|sec|antitrust) (?:probe|fine|penalty|action)",
    r"under probe|probe (?:into|by)", r"(?:sec|ftc|doj|fca) (?:charges|probe|settlement|enforcement|fine)",
    r"settle(?:s|d|ment)? (?:[\w$-]+ ){0,3}with (?:the )?(?:regulators?|sec|ftc|doj|fca|government)",
    r"consent decree", r"cease(?:-| )and(?:-| )desist", r"breach of (?:contract|fiduciary)",
    r"court (?:case|ruling|order)", r"taken to court", r"(?:was|been) fired",
    r"irregularit\w+", r"material weakness\w*",
    r"restat(?:e|es|ed|ing) (?:[\w-]+ ){0,3}"
    r"(?:accounts|results|earnings|financials|financial statements|revenues?|profits?)",
    r"(?:financial|earnings|accounting) restatements?",
    r"restatement of (?:[\w-]+ ){0,2}(?:accounts|results|earnings|financials)",
]
SECURITY_INCIDENTS = [
    r"(?:data|security) (?:breach\w*|leaks?|theft)", r"breach(?:ed|es)? (?:of )?(?:[\w-]+ ){0,2}(?:data|systems?|network)",
    r"(?:suffered|disclosed|reported) a breach", r"cyber(?:-| )?(?:attacks?|incidents?)", r"(?:cyber)?security incidents?",
    r"hacked|hackers?",
    # "software that stops ransomware" is a product, so only an incident counts.
    r"ransomware (?:attacks?|incident|gang|demand)", r"(?:hit|struck) by (?:a )?ransomware", r"ransom (?:demand|payment)",
    r"(?:malware|phishing|hacking) attacks?", r"(?:stolen|leaked|exposed) (?:[\w-]+ ){0,2}(?:data|records)",
    r"(?:data|records) (?:(?:was|were|been) )?(?:stolen|leaked|exposed)",
]
RECALLS_AND_SAFETY = [
    r"(?:product|safety|voluntary) recalls?", r"(?:issu\w+|announc\w+) a (?:[\w-]+ )?recall",
    rf"recall(?:s|ed|ing)? (?:of )?{FILLER}{DESCRIBED}(?:units|products|vehicles|cars|devices|batches|items|toys)",
    r"(?:units|products|vehicles) (?:(?:are|were|being|been) ){0,2}recalled",
    r"contaminat\w+", r"salmonella|listeria|food poisoning",
    r"explosions?(?! (?:of|in (?:demand|data|growth|interest|popularity|volume|the number)))",
    r"(?:factory|plant|warehouse|mill) (?:fire|blaze)", r"(?:fire|blaze) (?:at (?:its|the|a|an)|broke out|destroyed|damaged)",
    r"killed|killing", r"injur(?:y|ies|ed)(?!(?:-| )prevention)", r"evacuat\w+",
    r"(?:workplace|industrial|plant|factory) accidents?", r"accident at|in an accident", r"safety violations?",
]
DEATH_HEALTH_PERSONAL = [
    r"deaths?", r"died|dies", r"fatal\w*", r"pass(?:ed|es|ing) away", r"obituar(?:y|ies)", r"in memoriam", r"funeral",
    r"mourn\w*", r"suicide", r"(?:medical|compassionate|bereavement) leave", r"leave of absence",
    r"(?:health|medical) (?:reasons|issues?|problems?|scare|condition)", r"illness", r"diagnosed with",
    r"(?:cancer|tumou?r) diagnosis", r"(?:battle|battling) (?:with )?cancer", r"heart attack", r"suffered a stroke",
    r"hospitali[sz]ed", r"divorce\w*",
]
GROUPS = [*JOB_LOSSES, *MONEY_TROUBLE, *LEGAL_AND_MISCONDUCT, *SECURITY_INCIDENTS, *RECALLS_AND_SAFETY,
          *DEATH_HEALTH_PERSONAL]
SENSITIVE = re.compile(rf"\b(?:{'|'.join(GROUPS)})\b".replace(" ", r"\s+"), re.IGNORECASE)
CAUTIOUS = re.compile(r"\b(may|might|could|probably|likely|perhaps|possibly)\b", re.IGNORECASE)

INSTRUCTIONS = """You help a sales rep decide how to use facts about a prospect. You are given what
the rep sells, the prospect's role, and numbered facts that have already been checked.

PART 1: judge every fact.
- suggested_use:
  "hook": a natural, welcome reason to write to this person.
  "background": helps the rep understand the situation, but they should think twice before
  mentioning it.
  "avoid": sensitive. Layoffs, legal trouble, personal or health matters, deaths, accidents.
  Debt, falling profits or other business pressure is not sensitive on its own.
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
- Do not use facts you marked "avoid". If there is too little to go on, write fewer sentences.

PART 3: check the fit. This only warns the rep, so do not let it change PART 1 or 2.
- finance_buyer: true if this role buys or runs finance work: the titles in "buyers" or similar ones, such
  as Group Financial Controller, Chief Accounting Officer or Treasurer.
- may_compete: true if the prospect's company itself sells something that competes with what the seller
  sells: AI agents, or finance or workflow automation. For this question only, you may also use your
  general knowledge of what the company sells.
- Give one short reason for each."""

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


class Fit(BaseModel):
    finance_buyer: bool
    buyer_reason: str
    may_compete: bool
    compete_reason: str


class Judgments(BaseModel):
    judgments: list[Judgment]
    happening: list[Sentence]
    pressure: list[Sentence]
    why_this_person: list[Sentence]
    fit: Fit


def load_seller() -> dict:
    return tomllib.loads(SELLER_FILE.read_text())


def days_since(value: str | None, today: date) -> int | None:
    """Days since a YYYY-MM-DD, YYYY-MM or past YYYY date. None if it is anything else or in the future.

    A bare past year counts as its last day, so "bought in 2025" is not made recent by a new article.
    """
    if re.fullmatch(r"\d{4}", value or "") and int(value) < today.year:
        value = f"{value}-12-31"
    match = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", value or "")
    if not match:
        return None
    try:
        when = date(int(match[1]), int(match[2]), int(match[3] or 1))
    except ValueError:
        return None
    return (today - when).days if when <= today else None


def date_basis(fact: dict, today: date | None = None) -> str:
    """"event" if we know when it happened, "published" if only the article's date, otherwise "none"."""
    today = today or clock.today()
    if days_since(fact.get("event_date"), today) is not None:
        return "event"
    return "none" if days_since(fact.get("published"), today) is None else "published"


def age_in_days(fact: dict, today: date) -> int | None:
    """Days since it happened, or since it was published if we don't know when it happened."""
    days = days_since(fact.get("event_date"), today)
    return days_since(fact.get("published"), today) if days is None else days


def recency(days: int | None) -> int:
    if days is None or days > 365:
        return 0
    return 5 if days <= 90 else 4 if days <= 180 else 3 if days <= 270 else 2


def level(fact: dict) -> str:
    """"hook", "choose" or "avoid". Runs saved before the three levels say "background" for "choose"."""
    return "choose" if fact["use"] == "background" else fact["use"]


def cautions(fact: dict) -> list[str]:
    """Why to be careful with a fact. Older runs saved these as "limited_by"."""
    return fact.get("cautions", fact.get("limited_by", []))


def written_date(value: str) -> str:
    """"2025-09-03" as "3 Sep 2025", "2025-09" as "Sep 2025". A bare year stays as it is."""
    parts = [int(part) for part in value.split("-")]
    if len(parts) == 1:
        return value
    text = date(*parts[:2], 1).strftime("%b %Y")
    return f"{parts[2]} {text}" if len(parts) == 3 else text


def why_never(fact: dict, judgment: Judgment | None) -> list[str]:
    """Why a fact must never be used. Empty if it may be."""
    if fact["category"] == "legal" or SENSITIVE.search(f"{fact['statement']} {fact['quote']}"):
        return ["This is a sensitive topic, such as layoffs, lawsuits or deaths, so it is never used."]
    if judgment and judgment.suggested_use == "avoid":
        return ["The AI flagged this as sensitive, so it is never used."]
    return []


def why_careful(
    fact: dict, judgment: Judgment, days: int | None, score: int, claim: str | None, today: date
) -> list[str]:
    """Why the rep should choose this fact with care. Empty means it can be used automatically."""
    why = []
    basis = date_basis(fact, today)
    if basis == "event" and days > 365:
        why.append(f"This happened more than a year ago ({written_date(fact['event_date'])}).")
    elif basis == "event" and len(fact["event_date"]) == 4:  # only a past year, so perhaps last January
        why.append(f"This happened in {fact['event_date']}, so it may be more than a year old.")
    elif basis != "event" and fact["event_date"] != str(today.year):  # "this year" is recent enough
        if basis == "published":
            why.append(f"We don't know when this happened, only that an article appeared on {written_date(fact['published'])}.")
        else:
            why.append("We don't know when this happened.")
    # "Pressure" alone is not a reason: the AI marks ordinary news that way too.
    if fact["category"] == "debt" or (fact["category"] == "results" and judgment.is_pressure):
        why.append(INTRUSIVE)
    elif fact["category"] == "cost_or_margin_pressure":
        why.append("Cost or margin pressure can feel intrusive to mention.")
    if fact["job_status"] == "closed":
        why.append("The job advert is closed.")
    elif fact["job_status"] and fact["job_status"] != "open":
        why.append("We couldn't confirm that the job advert is still open.")
    elif fact["category"] == "finance_hiring" and not fact["job_status"]:
        why.append("No open advert shows they are still hiring.")
    if claim is None:
        why.append(NO_LINK)
    if score < MINIMUM_HOOK_SCORE:
        why.append(f"It scored {score}, below the {MINIMUM_HOOK_SCORE} we use for an automatic hook.")
    return why


def without_links(text: str) -> str:
    """The AI's explanations are shown to the rep, so a link planted in a page must not ride along."""
    return "" if LINK.search(text) else text


def fit_warnings(fit: Fit, role: str, company: str, seller: str) -> list[dict]:
    """Warnings for the rep. They never change a fact's use, the draft or the status."""
    warnings = []
    if not fit.finance_buyer:
        text = f'"{role}" may not be a finance buyer. {without_links(fit.buyer_reason)}'
        warnings.append({"kind": "role", "text": text.strip()})
    if fit.may_compete:
        text = (f"{company} may sell something that competes with {seller}. {without_links(fit.compete_reason)} "
                "This may rest on the AI's general knowledge, so check it.")
        warnings.append({"kind": "competitor", "text": text})
    return warnings


def judge_fact(fact: dict, judgment: Judgment | None, claims: list[str], today: date) -> dict:
    if judgment is None:
        never = why_never(fact, None)
        careful = ["The AI did not rate this fact, so read its source before using it.", NO_LINK]
        return {**fact, "use": "avoid" if never else "choose", "score": 0, "ratings": {},
                "reason": "The AI did not judge this fact.", "cautions": never or careful, "claim": None}
    days = age_in_days(fact, today)
    ratings = {
        "role_relevance": judgment.role_relevance,
        "seller_fit": judgment.seller_fit,
        "recency": recency(days),
        "specificity": judgment.specificity,
        "source": STRENGTH.get(fact.get("source_type"), STRENGTH["other"]),
    }
    if date_basis(fact, today) == "published":
        ratings["recency"] = min(ratings["recency"], PUBLISHED_RECENCY_CAP)
    score = round(sum(WEIGHTS[name] * rating / 5 for name, rating in ratings.items()))
    number = judgment.best_claim
    claim = claims[number - 1] if number and 1 <= number <= len(claims) else None
    never = why_never(fact, judgment)
    why = never or why_careful(fact, judgment, days, score, claim, today)
    return {
        **fact,
        "use": "avoid" if never else "choose" if why else "hook",
        "score": score,
        "ratings": ratings,
        "reason": without_links(judgment.reason),
        "cautions": why,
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
            elif any(level(fact) == "avoid" for fact in used) or SENSITIVE.search(sentence.text):
                why = "uses a fact that is never used"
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
    today = today or clock.today()
    seller = load_seller()
    if not facts:
        empty = {"happening": [], "pressure": [], "why_this_person": [], "removed": []}
        # No AI request is made, so say that the fit was not checked instead of staying silent.
        unchecked = {"kind": "role", "text": "The fit was not checked, because no usable facts were found."}
        return {"facts": [], "best_hook": None, "picture": empty, "fit_warnings": [unchecked]}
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
                "buyers": seller["buyers"],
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
    judged.sort(key=lambda fact: (LEVELS.index(fact["use"]), -fact["score"]))
    hooks = [fact for fact in judged if fact["use"] == "hook"]
    return {
        "facts": judged,
        "best_hook": hooks[0]["id"] if hooks else None,
        "picture": check_picture(answer, judged),
        "fit_warnings": fit_warnings(answer.fit, role, p.company, seller["name"]),
    }
