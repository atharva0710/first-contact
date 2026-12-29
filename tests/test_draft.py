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
LOSS = {"id": 2, "use": "choose", "statement": "It made a net loss.", "quote": "net loss", "published": None,
        "event_date": None, "url": "u", "claim": None}
DATED = "I read in November that Northwind Foods bought 2 bakeries."
PAD = "This sentence only adds plain words so that the length is fine. " * 4
GOOD = d.Email(subject="After the bakery purchases", body=f"{DATED} {PAD}Would a short call help?")
JUDGED = {"facts": [HOOK, LOSS], "best_hook": 1, "picture": {"pressure": [], "why_this_person": []}}


def claim(excerpt, kind="courtesy", supported=True):
    return d.Claim(excerpt=excerpt, kind=kind, supported=supported, why="w")


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setenv("TEST_TODAY", "2026-12-25")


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
        ({"body": GOOD.body.replace("a short call help", "it help to grow without adding headcount")}, "no customers, results"),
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
    assert not any("quote them" in p for p in d.rule_problems(email, quoted, CLAIM))


def test_review_turns_findings_into_problems():
    email = d.Email(subject="s", body="You made a loss. You need help. It works. Nobody checked this.")
    review = d.Review(
        claims=[claim("You made a loss.", "about_prospect", False), claim("You need help.", "guess"),
                claim("It works.", "about_seller"), claim("Not in the email at all", "about_prospect", False)],
        leaks=[d.Leak(fact=2, excerpt="You made a loss."), d.Leak(fact=99, excerpt="It works.")],
    )
    problems = d.review_problems(email, review, {2: LOSS})
    assert len(problems) == 4
    for expected in ("Unsupported", "guess is worded as a fact", "Could not be checked", "you did not choose"):
        assert any(expected in p for p in problems)


def run(monkeypatch, replies, judged=JUDGED, **choices):
    sent = []

    def fake_ask(instructions, content, shape, reads_pages=True, models=None):
        sent.append((shape, json.loads(content)))
        reply = replies.pop(0)
        if shape is d.Written:
            return d.Written(subject=reply.subject, paragraphs=[reply.body])
        return reply

    monkeypatch.setattr(d, "ask", fake_ask)
    return d.write(PRIYA, "CFO", judged, **choices), sent


def test_good_draft_is_ready_and_the_writer_never_sees_other_facts(monkeypatch):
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


def test_a_known_event_date_is_the_only_date_the_ai_sees(monkeypatch):
    """The checker once called "January" wrong because the article it was given was from February."""
    hook = {**HOOK, "event_date": "2026-11-03"}
    _, sent = run(monkeypatch, [GOOD, approve(GOOD)], {**JUDGED, "facts": [hook, LOSS]})
    assert all("2026-11-20" not in json.dumps(content) and "2026-11-03" in json.dumps(content) for _, content in sent)


def test_a_tie_keeps_the_later_draft(monkeypatch):
    first = GOOD.model_copy(update={"subject": "After the layoffs"})
    second = GOOD.model_copy(update={"subject": "About the layoffs"})
    result, _ = run(monkeypatch, [first, approve(first), second, approve(second)])
    assert result["subject"] == "About the layoffs"


ON_SCREEN = {"subject": "Bakeries", "email": f"Hi Dr Shah,\n\n{GOOD.body}\n\nBest,\nAtharva"}


def test_a_requested_change_starts_from_the_email_on_screen(monkeypatch):
    short = GOOD.model_copy(update={"body": f"{DATED} I'm with Zamp, and it works on top of the ERP you have today. "
                                            "Would a short call help?"})
    assert any("words" in p for p in d.rule_problems(short, HOOK, CLAIM))  # too short unless the rep asked
    result, sent = run(monkeypatch, [short, approve(short)], hook_id=1, change={**ON_SCREEN, "request": "Shorter"})
    assert result["status"] == "ready" and result["request"] == "Shorter"
    brief = sent[0][1]
    assert brief["current_email"] == {"subject": "Bakeries", "body": GOOD.body} and brief["rep_request"] == "Shorter"
    assert result["email"].startswith("Hi Dr Shah,\n\n") and result["email"].endswith("\n\nBest,\nAtharva")
    assert "net loss" not in json.dumps(brief)


def test_a_request_we_cannot_back_up_is_kept_but_flagged(monkeypatch):
    told = GOOD.model_copy(update={"body": GOOD.body.replace("Would", "We cut costs by 40%. Would")})
    result, sent = run(monkeypatch, [told, approve(told)] * 2, change={**ON_SCREEN, "request": "Say we cut costs by 40%"})
    assert result["status"] == "needs_attention" and "40%" in result["email"]
    assert any("number 40" in p for p in result["problems"]) and sent[2][1]["rep_request"]


def test_the_change_rules_are_sent_only_when_the_rep_asked(monkeypatch):
    told = []

    def fake(instructions, content, shape, **_):
        told.append(instructions)
        return d.Written(subject=GOOD.subject, paragraphs=[GOOD.body]) if shape is d.Written else approve(GOOD)

    monkeypatch.setattr(d, "ask", fake)
    d.write(PRIYA, "CFO", JUDGED)
    d.write(PRIYA, "CFO", JUDGED, change={**ON_SCREEN, "request": "Warmer"})
    assert [text for text in told if text != d.CHECKER] == [d.WRITER, d.WRITER + d.CHANGE]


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
    never = {**LOSS, "id": 4, "use": "avoid"}
    judged["facts"].append(never)
    for bad in (4, 99):
        with pytest.raises(ValueError):
            d.write(PRIYA, "CFO", judged, hook_id=bad)


def test_the_writer_is_told_when_the_event_date_is_unknown(monkeypatch):
    _, sent = run(monkeypatch, [GOOD, approve(GOOD)])
    assert "event date unknown" in sent[0][1]["hook_age"]
    assert "event date unknown" in sent[1][1]["allowed_facts"][1]


def test_the_rep_can_choose_a_careful_fact_and_it_is_not_hidden(monkeypatch):
    careful = {**HOOK, "use": "choose", "cautions": ["c"]}
    old = {**HOOK, "id": 5, "use": "background"}  # a run saved before the three levels
    never = {**LOSS, "id": 4, "use": "avoid"}
    for chosen in (careful, old):
        judged = {**JUDGED, "facts": [chosen, LOSS, never], "best_hook": None}
        sent = []
        replies = [GOOD, approve(GOOD)]

        def fake(instructions, content, shape, **_):
            sent.append(json.loads(content))
            reply = replies.pop(0)
            return d.Written(subject=reply.subject, paragraphs=[reply.body]) if shape is d.Written else reply

        monkeypatch.setattr(d, "ask", fake)
        result = d.write(PRIYA, "CFO", judged, hook_id=chosen["id"])
        assert result["hook"] == chosen["id"] and result["status"] == "ready"
        assert set(sent[1]["must_not_mention"]) == {"2", "4"}


UNLINKED = {**HOOK, "use": "choose", "claim": None}


def test_no_claim_means_no_invented_link(monkeypatch):
    judged = {**JUDGED, "facts": [UNLINKED], "best_hook": None,
              "picture": {"pressure": [{"text": "They may be busy."}], "why_this_person": []}}
    replies = [GOOD, approve(GOOD)]
    sent = []

    def fake(instructions, content, shape, **_):
        sent.append(json.loads(content))
        reply = replies.pop(0)
        return d.Written(subject=reply.subject, paragraphs=[reply.body]) if shape is d.Written else reply

    monkeypatch.setattr(d, "ask", fake)
    d.write(PRIYA, "CFO", judged, hook_id=1)
    seller = d.load_seller()
    assert sent[0]["seller"]["claim"] == seller["one_liner"] and sent[0]["no_known_link"] is True
    assert sent[0]["our_guesses"] == [] and "They may be busy" not in json.dumps(sent)
    assert sent[1]["link_to_hook"] == "none known" and sent[1]["must_not_mention"] == {}


@pytest.mark.parametrize(
    "sentence, flagged",
    [
        ("That's why I wanted you to hear about Zamp.", True),
        ("Which is where we come in.", True),
        ("Zamp can help with that.", True),
        ("We handle that kind of work.", True),
        ("That's why I'm writing.", False),
        ("Zamp builds AI employees for finance work.", False),
        ("Would it help if I sent an example?", False),
    ],
)
def test_linking_phrases_only_matter_without_a_link(sentence, flagged):
    email = draft_about(f"{DATED} {sentence}")
    assert any("no link" in p for p in d.rule_problems(email, UNLINKED, CLAIM)) == flagged
    assert not any("no link" in p for p in d.rule_problems(email, HOOK, CLAIM))


@pytest.mark.parametrize(
    "sentence, published, event, problem",
    [
        ("You recently bought 2 bakeries, as I read in February.", "2026-02-17", "2026-02-10", "recently"),
        ("I read in February that you just bought 2 bakeries.", "2026-02-17", "2026-02-10", "just bought"),
        ("I read in November about your newly bought bakeries.", "2026-11-20", None, "newly"),
        ("I saw your latest bakery purchase in a November article.", "2026-11-20", None, "latest"),
        ("I read in February that you bought 2 bakeries.", "2026-02-17", "2026-02-10", None),
        ("Just a quick note: I read in February that you bought 2 bakeries.", "2026-02-17", None, None),
        ("I just wanted to say I read in February about your bakeries.", "2026-02-17", None, None),
        ("It's not just about your bakeries, which I read about in February.", "2026-02-17", None, None),
        ("Your bakery purchase caught my eye.", "2026-02-17", None, "Does not say when"),
        ("You may remember your bakery purchase.", "2026-02-17", None, "Does not say when"),
        ("I read this year that you bought 2 bakeries.", "2026-02-17", "2025-09", "this year"),
        ("I read last year that you bought 2 bakeries.", "2026-02-17", "2025-09", None),
        ("I read last year that you bought 2 bakeries.", "2026-02-17", None, "last year"),
        ("I read earlier this year that you bought 2 bakeries.", "2026-02-17", None, None),
        ("I read last month that you bought 2 bakeries.", "2026-02-17", None, "last month"),
        ("In February, you bought 2 bakeries.", "2026-02-17", None, "Say when you read it"),
        ("In September, you bought 2 bakeries.", "2026-02-17", "2025-09", None),
        # Sergey's real draft: announced on 22 January, but copied by a newspaper in February.
        ("I read in February that Northwind Foods bought 2 bakeries.", "2026-02-14", "2026-01-22", "happened in January"),
        ("I saw that Northwind Foods bought 2 bakeries in January.", "2026-02-14", "2026-01-22", None),
    ],
)
def test_old_news_must_not_look_new(sentence, published, event, problem):
    hook = {**HOOK, "published": published, "event_date": event}
    problems = d.rule_problems(draft_about(sentence, "Would a short call help?"), hook, CLAIM)
    dating = [p for p in problems if "number" not in p]
    assert dating == [] if problem is None else any(problem in p for p in dating), problems


def test_recent_news_needs_no_date_and_may_be_called_recent():
    hook = {**HOOK, "event_date": "2026-12-01"}
    assert d.rule_problems(draft_about("You recently bought 2 bakeries."), hook, CLAIM) == []


@pytest.mark.parametrize(
    "sentence, broken",
    [
        ("I's with Zamp.", True),
        ("I’s with Zamp.", True),
        ("I is with Zamp.", True),
        ("I are with Zamp.", True),
        ("We's a small team.", True),
        ("We is a small team.", True),
        ("You's busy.", True),
        ("I hear that you is busy.", True),
        ("We work on the the books.", True),
        ("I'm with Zamp.", False),
        ("You and I are in the same field.", False),
        ("The question for you is simple.", False),
        ("What would help you is a short note.", False),
        ("I know that that close had had problems.", False),
        ("Teams log in in the morning.", False),
    ],
)
def test_broken_grammar(sentence, broken):
    problems = d.rule_problems(draft_about(sentence), None, CLAIM)
    assert any("Broken grammar" in p for p in problems) == broken


def test_the_checker_can_report_a_broken_sentence_that_is_really_there():
    email = d.Email(subject="s", body="We does books.")
    review = d.Review(claims=[claim("We does books.", "about_seller")], leaks=[],
                      broken_sentences=["We does books.", "Not in the email."])
    assert d.review_problems(email, review, {}) == ['Broken grammar: "We does books."']
    assert d.Review.model_validate({"claims": [], "leaks": []}).broken_sentences == []  # saved answers


def test_the_greeting_skips_a_title(monkeypatch):
    monkeypatch.setattr(d, "ask", lambda instructions, content, shape, **_: (
        d.Written(subject=GOOD.subject, paragraphs=[GOOD.body]) if shape is d.Written else approve(GOOD)))
    result = d.write(Prospect("Dr. Amy Lee", "Northwind Foods", "CFO"), "CFO", JUDGED)
    assert result["email"].startswith("Hi Amy,")
