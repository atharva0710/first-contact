"""The rules around the writer and checker. None of these call Gemini."""

import json

import pytest

from pipeline import draft as d
from pipeline.research import Prospect

PRIYA = Prospect("Priya Shah", "Northwind Foods", "CFO")
CLAIM = "Works on top of the ERP."
HOOK = {"id": 1, "use": "hook", "statement": "Northwind Foods bought 2 bakeries.", "quote": "bought 2 bakeries",
        "published": "2026-11-20", "event_date": None, "url": "https://a.com", "claim": CLAIM,
        "category": "acquisition", "about": "company"}
LOSS = {"id": 2, "use": "background", "statement": "It made a net loss.", "quote": "net loss", "published": None,
        "event_date": None, "url": "u", "claim": None}
PAD = "This sentence only adds plain words so that the length is fine. " * 4
GOOD = d.Email(subject="After the bakery purchases", body=f"Northwind Foods bought 2 bakeries. {PAD}Would a short call help?")
JUDGED = {"facts": [HOOK, LOSS], "best_hook": 1, "picture": {"pressure": [], "why_this_person": []}}


def claim(excerpt, kind="courtesy", supported=True):
    return d.Claim(excerpt=excerpt, kind=kind, supported=supported, why="w")


def approve(email, **extra):
    return d.Review(claims=[claim(s) for s in d.sentences(email.body)], leaks=[], **extra)


@pytest.mark.parametrize(
    "change, problem",
    [
        ({}, None),
        ({"body": "Too short. OK?"}, "words"),
        ({"body": GOOD.body.replace("2 bakeries", "9 bakeries")}, "number 9"),
        ({"body": GOOD.body.replace("only adds", "will streamline")}, "cliché"),
        ({"body": GOOD.body.replace("2 bakeries", "nearly eight bakeries")}, 'amount "eight"'),
        ({"body": GOOD.body.replace("is fine", "is done in half the time")}, 'amount "half"'),
        ({"body": GOOD.body.replace("plain words", "words from our team")}, "own team"),
        ({"subject": "After the layoffs"}, "sensitive"),
        ({"subject": "Bakeries?"}, "one question"),
        ({"body": GOOD.body + " [link]"}, "placeholder"),
    ],
)
def test_rule_problems(change, problem):
    problems = d.rule_problems(GOOD.model_copy(update=change), HOOK, CLAIM)
    assert (problems == []) if problem is None else any(problem in p for p in problems)


def test_only_a_real_quote_may_be_put_in_their_mouth():
    email = GOOD.model_copy(update={"subject": "What you mentioned in June"})
    assert any("does not quote them" in p for p in d.rule_problems(email, HOOK, CLAIM))
    quoted = {**HOOK, "category": "own_words", "about": "person"}
    assert d.rule_problems(email, quoted, CLAIM) == []


def test_review_turns_findings_into_problems():
    email = d.Email(subject="s", body="You made a loss. You need help. It works. Nobody checked this.")
    review = d.Review(
        claims=[claim("You made a loss.", "about_prospect", False), claim("You need help.", "guess"),
                claim("It works.", "about_seller"), claim("Not in the email at all", "about_prospect", False)],
        leaks=[d.Leak(fact=2, excerpt="You made a loss."), d.Leak(fact=99, excerpt="It works.")],
    )
    problems = d.review_problems(email, review, {2: LOSS})
    assert len(problems) == 4
    for expected in ("Unsupported", "guess is worded as a fact", "Could not be checked", "marked Background"):
        assert any(expected in p for p in problems)


def run(monkeypatch, replies, judged=JUDGED):
    sent = []

    def fake_ask(instructions, content, shape, reads_pages=True, models=None):
        sent.append((shape, json.loads(content)))
        reply = replies.pop(0)
        if shape is d.Written:
            return d.Written(subject=reply.subject, paragraphs=[reply.body])
        return reply

    monkeypatch.setattr(d, "ask", fake_ask)
    return d.write(PRIYA, "CFO", judged), sent


def test_good_draft_is_ready_and_the_writer_never_sees_background(monkeypatch):
    result, sent = run(monkeypatch, [GOOD, approve(GOOD)])
    assert result["status"] == "ready" and result["email"].startswith("Hi Priya,")
    assert "net loss" not in json.dumps(sent[0][1])
    assert "net loss" in json.dumps(sent[1][1])


def test_bad_draft_is_rewritten_once_with_the_problems(monkeypatch):
    bad = GOOD.model_copy(update={"subject": "After the layoffs"})
    result, sent = run(monkeypatch, [bad, approve(bad), GOOD, approve(GOOD)])
    assert result["status"] == "ready" and len(result["attempts"]) == 2
    assert "sensitive" in sent[2][1]["fix_these_problems"][0]


def test_still_failing_is_flagged_not_hidden(monkeypatch):
    bad = GOOD.model_copy(update={"subject": "After the layoffs"})
    result, _ = run(monkeypatch, [bad, approve(bad), bad, approve(bad)])
    assert result["status"] == "needs_attention" and result["problems"]


def test_no_hook_gives_a_low_confidence_draft(monkeypatch):
    email = GOOD.model_copy(update={"body": GOOD.body.replace("bought 2 bakeries", "is a company")})
    judged = {**JUDGED, "facts": [LOSS], "best_hook": None}
    result, sent = run(monkeypatch, [email, approve(email)], judged)
    assert result["status"] == "low_confidence" and sent[0][1]["hook"] is None


CLOSING = "Does your team currently use any automation?"


def draft_about(sentence, closing=CLOSING):
    return GOOD.model_copy(update={"body": f"{sentence} {PAD}{closing}"})


@pytest.mark.parametrize(
    "sentence, published, event, flagged",
    [
        ("I read that you were leading an ERP move, so your close is complex right now.", "2026-02-17", None, True),
        ("As you're integrating the bakeries, the close gets harder.", "2026-02-17", "2026-02-17", True),
        ("You're leading the ERP move.", "2026-11-20", None, True),  # recent article, event date unknown
        ("Your close is complex right now.", "2026-11-20", "2026-11-20", False),
        ("Many finance teams currently close by hand.", "2026-02-17", None, False),
        ("I read that you were leading an ERP move.", "2026-02-17", None, False),
    ],
)
def test_present_tense_about_old_news(monkeypatch, sentence, published, event, flagged):
    monkeypatch.setenv("TEST_TODAY", "2026-12-25")
    hook = {**HOOK, "published": published, "event_date": event}
    problems = d.rule_problems(draft_about(sentence), hook, CLAIM)
    assert any("past news" in p for p in problems) == flagged


@pytest.mark.parametrize(
    "sentence, flagged",
    [
        ("You brought in a few new bakeries.", True),
        ("I saw several deals there.", True),
        ("Many finance teams juggle multiple systems.", False),
        ("I'd like a few minutes of your time.", False),
    ],
)
def test_vague_amounts(sentence, flagged):
    problems = d.rule_problems(draft_about(sentence), HOOK, CLAIM)
    assert any("vague amount" in p for p in problems) == flagged
    assert not any("vague" in p for p in d.rule_problems(draft_about(sentence), None, CLAIM))


def test_the_rep_can_choose_another_hook(monkeypatch):
    other = {**HOOK, "id": 3, "url": "https://c.com"}
    judged = {**JUDGED, "facts": [HOOK, other, LOSS]}
    replies = [GOOD, approve(GOOD)]
    monkeypatch.setattr(d, "ask", lambda i, c, shape, **_: (
        d.Written(subject=replies[0].subject, paragraphs=[replies.pop(0).body]) if shape is d.Written else replies.pop(0)))
    result = d.write(PRIYA, "CFO", judged, hook_id=3)
    assert result["hook"] == 3 and result["source"] == "https://c.com"
    for bad in (2, 99):
        with pytest.raises(ValueError):
            d.write(PRIYA, "CFO", judged, hook_id=bad)


def test_the_writer_is_told_when_the_event_date_is_unknown(monkeypatch):
    _, sent = run(monkeypatch, [GOOD, approve(GOOD)])
    assert "event date unknown" in sent[0][1]["hook_age"]
    assert "event date unknown" in sent[1][1]["allowed_facts"][1]
