"""Step 5: write the email, then check it.

The writer sees only the chosen hook, one seller claim and our inferences. It never sees any other
fact. A separate AI call then lists every claim in the email, and code decides if it passes.
A failed draft is rewritten once. If it still fails, the rep sees the problems.
The rep can also ask for a change in their own words. The result goes through the same checks.
"""

import json
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from pipeline import clock
from pipeline.ai import FAST_MODELS, ask
from pipeline.extract import LINK, numbers
from pipeline.judge import CAUTIOUS, SENSITIVE, age_in_days, date_basis, level, load_seller
from pipeline.names import plain_name, simplify
from pipeline.research import Prospect

LENGTH = (50, 130)  # words, without greeting and sign-off
LENGTH_ON_REQUEST = (25, 200)  # once the rep has asked for a change, which may be to its length
CLICHES = [
    "hope this email finds you well", "hope you're doing well", "hope this finds you", "game changer",
    "game-changer", "revolutionize", "revolutionise", "synergy", "cutting-edge", "cutting edge",
    "in today's fast-paced", "touch base", "circle back", "i was impressed", "i came across your profile",
    "quick question", "pick your brain", "it was reported", "unlock", "supercharge", "streamlin",
]

# Amounts written as words get past a check for digits: "nearly eight billion" for 8,776 million.
AMOUNT_WORDS = re.compile(
    r"\b(hundreds?|thousands?|millions?|billions?|percent|half|halve[ds]?|doubl\w+|tripl\w+|twice|dozens?"
    r"|two|three|four|five|six|seven|eight|nine|ten)\b",
    re.IGNORECASE,
)

SAYS_THEY_SAID = re.compile(
    r"\byou(?:'ve| have)? (said|noted|mentioned|told|shared|spoke|talked|wrote|described|stated|announced)\b",
    re.IGNORECASE,
)

OLD_NEWS_DAYS = 90
PRESENT_TENSE = re.compile(
    r"\b(?:right now|currently|at the moment|these days|at present|presently)\b"
    r"|\b(?:as|while|now that) (?:you(?:'re| are)|your team(?:'s| is)) \w+ing\b"
    r"|\byou(?:'re| are) (?:leading|integrating|implementing|rolling out|migrating|expanding|hiring|absorbing|onboarding)\b",
    re.IGNORECASE,
)
# Words that make old news sound new. "Just" only counts before something that happened, so "just a
# quick note" and "I just wanted to ask" are fine.
SOUNDS_NEW = re.compile(
    r"\b(?:recent|recently|newly|latest|freshly)\b"
    r"|(?<!\bnot )(?<!\bI )(?<!\bI'm )(?<!\bI'd )\bjust[ -](?!wanted|wondering|asking|checking|interested|reaching|writing)"
    r"(?:\w+ed|\w+ing|bought|made|took|got|gone|been|become|brought|won|sold|built|set up|last (?:week|month))\b",
    re.IGNORECASE,
)
# Month names must be capitalised, and "May" needs a word before it: "it may help" is not a date.
MONTH = (r"(?-i:January|February|March|April|June|July|August|September|October|November|December"
         r"|(?<=in )May|(?<=last )May)")
TIME_MARKER = re.compile(
    rf"\b(?:{MONTH}|(?:19|20)\d\d|last (?:year|month|quarter|spring|summer|autumn|fall|winter)"
    r"|(?:earlier )?this (?:past )?(?:year|spring|summer|autumn|fall|winter)|earlier in the year)\b",
    re.IGNORECASE,
)
THIS_YEAR = re.compile(r"\b(?:this (?:past )?(?:year|spring|summer|autumn|fall|winter)|earlier in the year)\b", re.IGNORECASE)
LAST_YEAR = re.compile(r"\blast year\b", re.IGNORECASE)
JUST_NOW = re.compile(r"\b(?:last week|last month|yesterday|this morning)\b", re.IGNORECASE)
READ_IT = re.compile(r"\b(?:read|saw|seen|noticed|article|published|report\w*|news|announce\w*|coverage|story)\b", re.IGNORECASE)
# For a fact with no known link to what we sell: phrases that claim one anyway.
CLAIMS_A_LINK = re.compile(
    r"\b(?:that(?:'s| is)|which is|this is) (?:why(?! I(?:'m| am| wrote| reached)\b)|where|exactly|what|something)\b"
    r"|\bwhere (?:we|zamp) (?:come|comes|can)\b"
    r"|\b(?:with (?:that|this) in mind|given (?:that|this)|in light of (?:that|this))\b"
    r"|\bhelps? (?:you |your team )?(?:with )?(?:exactly )?(?:that|this|it)\b"
    r"|\b(?:that|this) (?:kind|sort|type) of (?:work|thing)\b",
    re.IGNORECASE,
)
# Clear-cut mistakes only. "You and I are", "the question for you is" and "that that" are correct.
BROKEN = re.compile(
    r"\bI's\b|(?<!\band )\bI (?:is|are)\b|\b(?i:we's|we is|you's)\b"
    r"|(?:^|[.!?]\s+|\b(?:that|if|when|because)\s+)(?i:you is)\b"
    r"|\b(?i:(the|a|an|and|of|to|your|our|their|with|for|from|we|are|or|but|by))[ \t]+(?i:\1)\b",
    re.MULTILINE,
)
VAGUE_AMOUNTS = re.compile(
    r"\b(?:a few|a couple|a handful|a number of|several|multiple|numerous)\b(?! (?:of )?(?:minutes|words|lines)\b)",
    re.IGNORECASE,
)
ABOUT_OTHERS = re.compile(r"\b(?:many|most|teams|companies|businesses|people)\b", re.IGNORECASE)
# Our claims name no customers and promise nothing, so an email must not either.
SELLER_PROOF = re.compile(
    r"\b(?:our|zamp(?:'s)?) (?:customers|clients)\b|\b(?:teams|companies) like yours\b|\bguarantee\w*"
    r"|\bwithout (?:adding|hiring|increasing|growing)\b|\bheadcount\b", re.IGNORECASE
)
BARE_DOMAIN = re.compile(r"\b[\w-]+\.(?:com|net|org|io|ai|co|example|info|xyz|ly|me)\b", re.IGNORECASE)

WRITER = """You write a first email from a sales rep at the seller to a finance leader. It should sound
like a thoughtful person talking to another: plain, specific and brief. Use contractions.

Three short paragraphs, 60 to 100 words in total:
1. The hook in one short sentence, in your own words, then what it might mean for their work.
2. How the seller could help with exactly that, using only the seller claim you are given. Make the link to
   paragraph 1 obvious. Make clear the rep works at the seller.
3. One easy, low-pressure question they could answer in a line.

Sounding human:
- They know their own business. Mention the hook briefly to show why you are writing. Do not recite its
  details, goals or figures back to them. Usually leave figures out. If you need one, copy it exactly.
- Never write "it was reported", "according to", or "I do not know how things stand". Only if
  "prospect_said_it" is true may you write "Back in June you said...".
- Do not paste the seller description. Say it the way you would aloud.

Honesty:
- The only thing you may say about the prospect or their company is what is in "hook". If hook is null,
  say nothing specific about them or their company: write honestly about what people in their role often
  deal with, and do not pretend to have researched them.
- "our_guesses" are inferences to help you choose an angle. You may use one, reworded cautiously with
  "may", "might", "could" or "probably". Never repeat any figure, problem or event that appears only there.
- Respect "hook_age". If the hook is more than 3 months old or its event date is unknown, make clear it is
  past news: "you were leading", not "you're leading", and no "right now" or "currently".
- If the event date is unknown, say when you read it or when it was published, never that it happened then.
- No vague amounts such as "a few" or "several" about them. Copy the exact figure or give no amount.
- The people who handle exceptions are the customer's own team, never the seller's.
- Do not exaggerate or add to the seller claim. No customer names, results, numbers or promises.
- No flattery, no congratulations on anything more than 2 months old, no buzzwords, no exclamation marks.

When:
- If the hook is more than 3 months old or its event date is unknown, say when, with a month or a year.
  If the event date is known, say when it happened and not when you read it: "I saw that you bought X in March".
  If the event date is unknown, say when it was published: "I read in January that...".
- Never call such news "recent", "new", "latest" or say they "just" did it.

If "no_known_link" is true, we know of no link between the hook and what the seller does. This replaces
the instructions about linking above:
- Paragraph 1 only says why you are writing. Do not say what it might mean for their work.
- Paragraph 2 introduces the seller on its own, with the claim.
- Never connect the two: no "that's why", "which is where we come in", "with that" or "help with this".

Subject: 3 to 7 words, sentence case, specific, like one colleague would write to another.
No greeting, sign-off, links or placeholders."""

CHANGE = """

The rep has read "current_email" and wants the change in "rep_request". This replaces the length, layout
and tone above:
- Do what the rep asks. They may write in any language. The email stays in English unless they ask otherwise.
- Start from current_email and change only what the request needs. Keep the rest, including the rep's own edits.
- The rep may tell you something new about the prospect or the seller. Use exactly that and add nothing to it.
  The honesty rules still hold for everything else.
- If "fix_these_problems" lists something the rep asked for, keep it. The rep will see the warning and decide."""

CHECKER = """You check a sales email before a person reviews it. Be suspicious: your job is to find
problems, not to approve.

Break the subject and body into claims. Cover every sentence. Copy each excerpt exactly from the email.
For each, choose kind:
- "about_prospect": says something about the prospect, their company, their team or their situation as fact
- "guess": says something about them, worded as uncertain
- "about_seller": says what the seller is or does
- "general": says something about finance teams or work in general
- "courtesy": a question, greeting or request that claims nothing
Any result, saving, speed or customer ("teams like yours finish faster") is "about_seller", even if it is
worded as general. A question that assumes something about them ("how are you handling the backlog?") is "about_prospect".

supported:
- about_prospect: true only if "allowed_facts" clearly says it. Implying more than the source says, or a
  current status the source does not show, is not supported.
- about_seller: true only if "seller_claims" says it, without exaggeration. Results and customers that are
  not listed there are never supported.
- Something published over 3 months ago must be worded as past or dated, not as true today.
- If a fact's event date is unknown, the email may say when it was read or published, not when it happened.
- guess: true if it is a reasonable possibility given the allowed facts.
- general: true if it is modest and widely accepted.
- courtesy: true.

If "link_to_hook" says there is none, any words that say or imply the seller helps with the hook, or
that the hook creates work for the seller, are not supported.

List in broken_sentences every sentence with broken grammar, such as "I's with Zamp", copied exactly.
Only real errors, not style.

Then compare the email with "must_not_mention". List a fact's number in leaks if the email reveals or
clearly hints at it. Do not list a fact when the email only repeats something in allowed_facts."""


class Email(BaseModel):
    subject: str
    body: str


class Written(BaseModel):
    subject: str
    paragraphs: list[str]


class Claim(BaseModel):
    excerpt: str
    kind: Literal["about_prospect", "guess", "about_seller", "general", "courtesy"]
    supported: bool
    why: str = Field(description="One short sentence")


class Leak(BaseModel):
    fact: int
    excerpt: str


class Review(BaseModel):
    claims: list[Claim]
    leaks: list[Leak]
    broken_sentences: list[str] = Field(default_factory=list, description="Sentences with broken grammar, copied exactly")


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!])\s+|\n+", text) if simplify(s)]


def statements_about_them(text: str) -> list[str]:
    """Sentences that may say something about the prospect: not questions, not general remarks."""
    return [
        s for s in sentences(text)
        if not s.rstrip().endswith("?")
        and (re.search(r"\byou(?:r|'re|'ve)?\b", s, re.IGNORECASE) or not ABOUT_OTHERS.search(s))
    ]


def claim_for(hook: dict | None, seller: dict) -> str:
    """The seller claim the email makes. With no known link to the hook, only the general description."""
    if not hook:
        return seller["claims"][0]
    return hook.get("claim") or seller["one_liner"]


def old_news_problems(text: str, hook: dict) -> list[str]:
    """Old news, or news of unknown date, must not look new and must say when."""
    today = clock.today()
    basis = date_basis(hook, today)
    if basis == "event" and age_in_days(hook, today) <= OLD_NEWS_DAYS:
        return []
    problems = []
    if len(hook["event_date"] or "") >= 7:  # we know the month, so any other month misleads
        month = datetime.strptime(hook["event_date"][:7], "%Y-%m").strftime("%B")
        for sentence in statements_about_them(text):
            for named in re.findall(rf"\b{MONTH}\b", sentence):
                if named != month:
                    problems.append(f'Says "{named}", but it happened in {month}. Say when it happened, not when you read it.')
    happened = basis == "event" or hook["event_date"] == str(today.year)
    dated = hook["event_date"] if happened else hook["published"]  # what "this year" is checked against
    about_them = statements_about_them(text)
    if match := PRESENT_TENSE.search("\n".join(about_them)):
        problems.append(f'Says "{match[0]}", but the news is old or its date is unknown. Write it as past news.')
    not_general = "\n".join(s for s in sentences(text) if re.search(r"\byour?\b", s, re.IGNORECASE) or not ABOUT_OTHERS.search(s))
    if match := SOUNDS_NEW.search(not_general):
        problems.append(f'Says "{match[0]}", but the news is old or its date is unknown.')
    if basis == "none" and not happened:
        return problems
    if not TIME_MARKER.search(text):
        problems.append("Does not say when. Name the month or year it happened, or when you read it.")
    year = int(dated[:4])
    for sentence in about_them:
        if (match := THIS_YEAR.search(sentence)) and year != today.year:
            problems.append(f'Says "{match[0]}", but it dates from {year}.')
        if (match := LAST_YEAR.search(sentence)) and year != today.year - 1:
            problems.append(f'Says "{match[0]}", but it dates from {year}.')
        if (match := JUST_NOW.search(sentence)) and age_in_days(hook, today) > OLD_NEWS_DAYS:
            problems.append(f'Says "{match[0]}", but it is more than 3 months old.')
        if not happened and TIME_MARKER.search(sentence) and not READ_IT.search(sentence):
            problems.append(f'Says when it happened, which we don\'t know. Say when you read it: "{sentence}"')
    return problems


def shown_dates(hook: dict) -> dict:
    """The dates the AI sees. A known event date stands alone: a later article's date would only confuse it."""
    if date_basis(hook, clock.today()) == "event":
        return {"event_date": hook["event_date"]}
    return {"published": hook["published"], "event_date": hook["event_date"] or "unknown"}


def rule_problems(email: Email, hook: dict | None, claim: str, length: tuple[int, int] = LENGTH) -> list[str]:
    """Checks that need no AI."""
    text = f"{email.subject}\n{email.body}"
    problems = []
    words = len(email.body.split())
    if not length[0] <= words <= length[1]:
        problems.append(f"The body has {words} words. It should have {length[0]} to {length[1]}.")
    lowered = text.casefold().replace("’", "'")
    problems += [f'Uses the cliché "{phrase}".' for phrase in CLICHES if phrase in lowered]
    allowed = claim + (f" {hook['statement']} {hook['quote']} {hook['published']} {hook['event_date']}" if hook else "")
    for number in sorted(numbers(text) - numbers(allowed)):
        problems.append(f"Contains the number {number}, which is not in the hook.")
    known = simplify(allowed).split()
    for word in dict.fromkeys(match[0].casefold() for match in AMOUNT_WORDS.finditer(text)):
        if word not in known:
            problems.append(f'Uses the amount "{word}", which is not in the hook. Leave it out or copy the exact figure.')
    if match := BROKEN.search(text.replace("’", "'")):
        problems.append(f'Broken grammar: "{match[0].strip(" .!?")}".')
    if hook:
        plain = text.replace("’", "'")
        about_them = "\n".join(statements_about_them(plain))
        problems += old_news_problems(plain, hook)
        if not hook.get("claim") and (match := CLAIMS_A_LINK.search(plain)):
            problems.append(f'Says "{match[0]}", but we know of no link between this fact and what we sell.')
        source = simplify(f"{hook['statement']} {hook['quote']}")
        for phrase in dict.fromkeys(match[0].casefold() for match in VAGUE_AMOUNTS.finditer(about_them)):
            if f" {phrase} " not in f" {source} ":
                problems.append(f'Uses the vague amount "{phrase}", which is not in the hook.')
    if match := SELLER_PROOF.search(text.replace("’", "'")):
        problems.append(f'Says "{match[0]}". Our claims include no customers, results or promises.')
    said_it = hook is not None and hook["category"] == "own_words" and hook["about"] == "person"
    if not said_it and (match := SAYS_THEY_SAID.search(text.replace("’", "'"))):
        problems.append(f'Says "{match[0]}", but the source does not quote them. Write "I read that" instead.')
    if match := re.search(r"\bour (people|team|staff|experts)\b", text, re.IGNORECASE):
        problems.append(f'Says "{match[0]}". The customer\'s own team handles exceptions.')
    if match := SENSITIVE.search(text):
        problems.append(f'Mentions a sensitive topic: "{match[0]}".')
    if text.count("?") != 1:
        problems.append("Should ask exactly one question.")
    domains = [d for d in BARE_DOMAIN.findall(text) if d.casefold() not in allowed.casefold()]
    if LINK.search(text) or domains or re.search(r"\[|\{", text):
        problems.append("Contains a link or an unfilled placeholder.")
    return problems


def review_problems(email: Email, review: Review, hidden: dict[int, dict]) -> list[str]:
    """Turn the checker's findings into problems, without trusting it blindly."""
    text = simplify(f"{email.subject}\n{email.body}")
    problems, covered = [], []
    for claim in review.claims:
        excerpt = simplify(claim.excerpt)
        if not excerpt or excerpt not in text:
            continue  # not really in the email, so it can't count as covering anything
        covered.append(excerpt)
        if not claim.supported:
            problems.append(f'Unsupported: "{claim.excerpt}" {claim.why}')
        elif claim.kind == "guess" and not CAUTIOUS.search(claim.excerpt):
            problems.append(f'A guess is worded as a fact: "{claim.excerpt}"')
    for sentence in sentences(email.body):
        plain = simplify(sentence)
        if not any(plain in excerpt or excerpt in plain for excerpt in covered):
            problems.append(f'Could not be checked: "{sentence}"')
    for sentence in review.broken_sentences:
        if simplify(sentence) and simplify(sentence) in text:
            problems.append(f'Broken grammar: "{sentence}"')
    for leak in review.leaks:
        if leak.fact in hidden and simplify(leak.excerpt) in text:
            fact = hidden[leak.fact]
            which = "that is never used" if level(fact) == "avoid" else "you did not choose"
            problems.append(f'Reveals a fact {which}: "{leak.excerpt}" ({fact["statement"]})')
    return problems


def allowed_facts(p: Prospect, role: str, hook: dict | None) -> list[str]:
    """Everything the email may say about them, as a checker sees it."""
    allowed = [f"{p.name} is {role} at {p.company}."]
    if hook:
        dates = ", ".join(f"{name.replace('_', ' ')} {value}" for name, value in shown_dates(hook).items())
        allowed.append(f"{hook['statement']} Source, {dates}: {hook['quote']}")
    return allowed


def check(email: Email, role: str, p: Prospect, hook: dict | None, claim: str, facts: list[dict],
          length: tuple[int, int] = LENGTH) -> tuple[list[str], list[dict]]:
    """Return (problems, the checker's claim list)."""
    chosen = hook["id"] if hook else None
    hidden = {fact["id"]: fact for fact in facts if level(fact) != "hook" and fact["id"] != chosen}
    content = {
        "today": clock.today().isoformat(),
        "email": email.model_dump(),
        "allowed_facts": allowed_facts(p, role, hook),
        "seller_claims": [load_seller()["one_liner"], claim],
        "must_not_mention": {number: fact["statement"] for number, fact in hidden.items()},
    }
    if hook and not hook.get("claim"):
        content["link_to_hook"] = "none known"
    review = ask(CHECKER, json.dumps(content, ensure_ascii=False, indent=1), Review, reads_pages=False, models=FAST_MODELS)
    problems = rule_problems(email, hook, claim, length) + review_problems(email, review, hidden)
    return problems, [item.model_dump() for item in review.claims]


def body_of(text: str) -> str:
    """The email without its greeting and sign-off, which is what the checkers read."""
    return "\n\n".join(part for part in text.split("\n\n") if not part.startswith(("Hi ", "Best,")))


def around(text: str, p: Prospect) -> tuple[str, str]:
    """The greeting and sign-off to use: the rep's own if they are in the text, or else the usual ones."""
    parts = text.split("\n\n")
    greeting = parts[0] if parts[0].startswith("Hi ") else f"Hi {plain_name(p.name).split()[0]},"
    return greeting, parts[-1] if parts[-1].startswith("Best,") else "Best,\n[Your name]"


def write(p: Prospect, role: str, judged: dict, hook_id: int | None = None, change: dict | None = None) -> dict:
    """Write and check the email. status is "ready", "low_confidence" or "needs_attention".

    hook_id is the rep's choice of hook. None means the best one.
    change is what the rep asked for: {"request", "subject", "email"}, with the email as it stands on screen.
    """
    seller = load_seller()
    facts = judged["facts"]
    wanted = judged["best_hook"] if hook_id is None else hook_id
    hook = next((fact for fact in facts if fact["id"] == wanted and level(fact) != "avoid"), None)
    if hook_id is not None and hook is None:
        raise ValueError(f"Fact {hook_id} can't be used.")
    claim = claim_for(hook, seller)
    linked = bool(hook and hook.get("claim"))
    guesses = [s["text"] for part in ("pressure", "why_this_person") for s in judged["picture"][part]]
    today = clock.today()
    days = age_in_days(hook, today) if hook else None
    age = f"about {max(1, round(days / 30))} month(s)" if days is not None else None
    if hook and date_basis(hook, today) != "event":
        age = f"event date unknown; published {age} ago" if age else "event date unknown"
    brief = {
        "today": today.isoformat(),
        "to": {"name": p.name, "role": role, "company": p.company},
        "hook": {"fact": hook["statement"], "source_quote": hook["quote"], **shown_dates(hook)} if hook else None,
        "prospect_said_it": bool(hook and hook["category"] == "own_words" and hook["about"] == "person"),
        "hook_age": age,
        "seller": {"name": seller["name"], "what_it_is": seller["one_liner"], "claim": claim},
        "our_guesses": guesses if linked else [],  # guesses would only invite an invented link
    }
    if hook and not linked:
        brief["no_known_link"] = True
    instructions, length = WRITER, LENGTH
    if change:
        instructions, length = WRITER + CHANGE, LENGTH_ON_REQUEST
        brief["current_email"] = {"subject": change["subject"], "body": body_of(change["email"])}
        brief["rep_request"] = change["request"]
    attempts = []
    for _ in range(2):
        written = ask(instructions, json.dumps(brief, ensure_ascii=False, indent=1), Written, reads_pages=False, models=FAST_MODELS)
        email = Email(subject=written.subject, body="\n\n".join(x.strip() for x in written.paragraphs))
        problems, claims = check(email, role, p, hook, claim, facts, length)
        attempts.append({**email.model_dump(), "problems": problems, "claims": claims})
        if not problems:
            break
        brief["your_last_draft"] = email.model_dump()
        brief["fix_these_problems"] = problems

    # On a tie, keep the later draft: it was written to fix the first one's problems.
    best = min(reversed(attempts), key=lambda attempt: len(attempt["problems"]))
    status = "needs_attention" if best["problems"] else "ready" if hook else "low_confidence"
    greeting, sign_off = around(change["email"] if change else "", p)
    return {
        "status": status,
        "subject": best["subject"],
        "email": f"{greeting}\n\n{best['body'].strip()}\n\n{sign_off}",
        "problems": best["problems"],
        "claims": best["claims"],
        "hook": hook["id"] if hook else None,
        "source": hook["url"] if hook else None,
        "attempts": attempts,
        "request": change["request"] if change else None,
    }
