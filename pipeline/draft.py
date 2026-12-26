"""Steps 6 and 7: write the email, then check it.

The writer sees only the best hook, one seller claim and our inferences. It never sees Background or
Avoid facts. A separate AI call then lists every claim in the email, and code decides if it passes.
A failed draft is rewritten once. If it still fails, the rep sees the problems.
"""

import json
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from pipeline.ai import FAST_MODELS, ask
from pipeline.extract import numbers
from pipeline.judge import CAUTIOUS, SENSITIVE, age_in_days, load_seller
from pipeline.names import simplify
from pipeline.research import Prospect

SHORTEST, LONGEST = 50, 130  # words, without greeting and sign-off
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
- Never write "it was reported", "according to", or "I do not know how things stand". Write "I read in
  February that...". Only if "prospect_said_it" is true may you write "Back in June you said...".
- Do not paste the seller description. Say it the way you would aloud.

Honesty:
- The only thing you may say about the prospect or their company is what is in "hook". If hook is null,
  say nothing specific about them or their company: write honestly about what people in their role often
  deal with, and do not pretend to have researched them.
- "our_guesses" are inferences to help you choose an angle. You may use one, reworded cautiously with
  "may", "might", "could" or "probably". Never repeat any figure, problem or event that appears only there.
- Respect "hook_age". If the hook is more than 3 months old, make its date clear and do not imply that it is
  still true today: "you were leading", not "you're leading".
- The people who handle exceptions are the customer's own team, never the seller's.
- Do not exaggerate or add to the seller claim. No customer names, results, numbers or promises.
- No flattery, no congratulations on anything more than 2 months old, no buzzwords, no exclamation marks.

Subject: 3 to 7 words, sentence case, specific, like one colleague would write to another.
No greeting, sign-off, links or placeholders."""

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
- guess: true if it is a reasonable possibility given the allowed facts.
- general: true if it is modest and widely accepted.
- courtesy: true.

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


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!])\s+|\n+", text) if simplify(s)]


def rule_problems(email: Email, hook: dict | None, claim: str) -> list[str]:
    """Checks that need no AI."""
    text = f"{email.subject}\n{email.body}"
    problems = []
    words = len(email.body.split())
    if not SHORTEST <= words <= LONGEST:
        problems.append(f"The body has {words} words. It should have {SHORTEST} to {LONGEST}.")
    lowered = text.casefold().replace("’", "'")
    problems += [f'Uses the cliché "{phrase}".' for phrase in CLICHES if phrase in lowered]
    allowed = claim + (f" {hook['statement']} {hook['quote']} {hook['published']} {hook['event_date']}" if hook else "")
    for number in sorted(numbers(text) - numbers(allowed)):
        problems.append(f"Contains the number {number}, which is not in the hook.")
    known = simplify(allowed).split()
    for word in dict.fromkeys(match[0].casefold() for match in AMOUNT_WORDS.finditer(text)):
        if word not in known:
            problems.append(f'Uses the amount "{word}", which is not in the hook. Leave it out or copy the exact figure.')
    said_it = hook is not None and hook["category"] == "own_words" and hook["about"] == "person"
    if not said_it and (match := SAYS_THEY_SAID.search(text.replace("’", "'"))):
        problems.append(f'Says "{match[0]}", but the source does not quote them. Write "I read that" instead.')
    if match := re.search(r"\bour (people|team|staff|experts)\b", text, re.IGNORECASE):
        problems.append(f'Says "{match[0]}". The customer\'s own team handles exceptions.')
    if match := SENSITIVE.search(text):
        problems.append(f'Mentions a sensitive topic: "{match[0]}".')
    if text.count("?") != 1:
        problems.append("Should ask exactly one question.")
    if re.search(r"https?://|www\.|\[|\{", text):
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
    for leak in review.leaks:
        if leak.fact in hidden and simplify(leak.excerpt) in text:
            fact = hidden[leak.fact]
            problems.append(f'Reveals a fact marked {fact["use"].title()}: "{leak.excerpt}" ({fact["statement"]})')
    return problems


def check(email: Email, role: str, p: Prospect, hook: dict | None, claim: str, facts: list[dict]) -> tuple[list[str], list[dict]]:
    """Return (problems, the checker's claim list)."""
    hidden = {fact["id"]: fact for fact in facts if fact["use"] != "hook"}
    content = {
        "today": date.today().isoformat(),
        "email": email.model_dump(),
        "allowed_facts": [f"{p.name} is {role} at {p.company}."]
        + ([f"{hook['statement']} Source, published {hook['published']}: {hook['quote']}"] if hook else []),
        "seller_claims": [load_seller()["one_liner"], claim],
        "must_not_mention": {number: fact["statement"] for number, fact in hidden.items()},
    }
    review = ask(CHECKER, json.dumps(content, ensure_ascii=False, indent=1), Review, reads_pages=False, models=FAST_MODELS)
    problems = rule_problems(email, hook, claim) + review_problems(email, review, hidden)
    return problems, [item.model_dump() for item in review.claims]


def write(p: Prospect, role: str, judged: dict) -> dict:
    """Write and check the email. status is "ready", "low_confidence" or "needs_attention"."""
    seller = load_seller()
    facts = judged["facts"]
    hook = next((fact for fact in facts if fact["id"] == judged["best_hook"]), None)
    claim = hook["claim"] if hook else seller["claims"][0]
    guesses = [s["text"] for part in ("pressure", "why_this_person") for s in judged["picture"][part]]
    days = age_in_days(hook, date.today()) if hook else None
    brief = {
        "today": date.today().isoformat(),
        "to": {"name": p.name, "role": role, "company": p.company},
        "hook": {"fact": hook["statement"], "source_quote": hook["quote"], "published": hook["published"]} if hook else None,
        "prospect_said_it": bool(hook and hook["category"] == "own_words" and hook["about"] == "person"),
        "hook_age": f"about {max(1, round(days / 30))} month(s)" if days is not None else None,
        "seller": {"name": seller["name"], "what_it_is": seller["one_liner"], "claim": claim},
        "our_guesses": guesses if hook else [],
    }
    attempts = []
    for _ in range(2):
        written = ask(WRITER, json.dumps(brief, ensure_ascii=False, indent=1), Written, reads_pages=False, models=FAST_MODELS)
        email = Email(subject=written.subject, body="\n\n".join(x.strip() for x in written.paragraphs))
        problems, claims = check(email, role, p, hook, claim, facts)
        attempts.append({**email.model_dump(), "problems": problems, "claims": claims})
        if not problems:
            break
        brief["your_last_draft"] = email.model_dump()
        brief["fix_these_problems"] = problems

    best = min(attempts, key=lambda attempt: len(attempt["problems"]))
    status = "needs_attention" if best["problems"] else "ready" if hook else "low_confidence"
    first_name = p.name.split()[0]
    return {
        "status": status,
        "subject": best["subject"],
        "email": f"Hi {first_name},\n\n{best['body'].strip()}\n\nBest,\n[Your name]",
        "problems": best["problems"],
        "claims": best["claims"],
        "hook": hook["id"] if hook else None,
        "source": hook["url"] if hook else None,
        "attempts": attempts,
    }
