import json

import pytest
import requests
from pydantic import BaseModel

from pipeline import ai, cache, jobs
from pipeline import research as r

PRIYA = r.Prospect("Priya Shah", "Northwind Foods", "VP Finance")


class Answer(BaseModel):
    word: str


class Reply:
    def __init__(self, status=200, body=None, text="message"):
        self.status_code, self.ok, self.text, self._body = status, status == 200, text, body

    def json(self):
        return self._body


def answer(text):
    return Reply(body={"steps": [{"type": "thought"}, {"type": "model_output", "content": [{"type": "text", "text": text}]}]})


@pytest.fixture
def post(monkeypatch):
    """Queue of replies shared by the Tavily and Gemini clients."""
    queue, sent = [], []

    def fake(url, **kwargs):
        sent.append(kwargs["json"])
        return queue.pop(0)

    monkeypatch.setattr("requests.post", fake)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-key")
    return queue, sent


def test_after_a_crash_only_the_unfinished_searches_run_again(post, monkeypatch):
    monkeypatch.setattr(jobs, "finance_jobs", lambda *_: [])  # the job feeds are not part of this test
    queue, sent = post
    done = list(r.build_searches(PRIYA).values())[:4]
    queue += [Reply(body={"results": []})] * 4
    for params in done:
        r.search(params, "key")
    sent.clear()  # the program "crashes" here and is started again
    queue += [Reply(body={"results": []})] * 2
    r.research(PRIYA, "key")
    assert len(sent) == 2


def test_ai_answers_are_reused_until_the_question_changes(post):
    queue, sent = post
    queue += [answer('{"word": "one"}'), answer('{"word": "two"}')]
    assert ai.ask("rules", "pages", Answer).word == "one"
    assert ai.ask("rules", "pages", Answer).word == "one"
    assert len(sent) == 1
    assert ai.ask("new rules", "pages", Answer).word == "two"


def test_failures_are_not_saved(post):
    queue, _ = post
    queue += [Reply(status=400), answer('{"word": "ok"}')]
    with pytest.raises(ai.AIError, match="400"):
        ai.ask("rules", "pages", Answer)
    assert ai.ask("rules", "pages", Answer).word == "ok"


def test_badly_shaped_answer_is_asked_again(post):
    queue, _ = post
    queue += [answer("not json"), answer('{"word": "ok"}')]
    assert ai.ask("rules", "pages", Answer).word == "ok"


def test_fresh_old_and_damaged_responses_are_asked_again(monkeypatch):
    values = iter(range(10))
    get = lambda age=100: cache.cached("t", {"q": 1}, lambda: next(values), max_age=age)
    assert [get(), get()] == [0, 0]
    assert get(age=-1) == 1
    [path] = cache.ROOT.glob("t/*.json")
    path.write_text('{"saved_at": 1')
    assert get() == 2
    monkeypatch.setattr(cache, "FRESH", True)
    assert get() == 3


def test_keys_are_never_written_to_disk(post):
    queue, _ = post
    queue += [answer('{"word": "ok"}'), Reply(body={"results": []})]
    ai.ask("rules", "pages", Answer)
    r.search({"query": "q"}, "secret-tavily-key")
    files = list(cache.ROOT.rglob("*.json"))
    assert len(files) == 2 and all("secret" not in f.read_text() for f in files)
    assert json.loads(files[0].read_text())["saved_at"]


def test_daily_limit_stops_at_once_but_a_minute_limit_waits(post, monkeypatch):
    queue, sent = post
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    queue += [Reply(429, text="limit: 5 requests per minute. Please retry in 13s"), answer('{"word": "ok"}')]
    assert ai.ask("rules", "pages", Answer).word == "ok" and waits == [14]


DAY_LIMIT = "limit: 20 requests per day. Please retry in 11h36m20s"


def test_backups_take_over_in_order_and_used_up_models_are_not_asked_again(post):
    queue, sent = post
    queue += [Reply(429, text=DAY_LIMIT), Reply(429, text=DAY_LIMIT), answer('{"word": "a"}'), answer('{"word": "b"}')]
    ai.start_recording_models()
    assert ai.ask("rules", "pages", Answer).word == "a"
    assert ai.ask("rules", "more pages", Answer).word == "b"
    assert [body["model"] for body in sent] == [*ai.CAREFUL_MODELS[:3], ai.CAREFUL_MODELS[2]]
    assert ai.models_used() == [ai.CAREFUL_MODELS[2]]


def test_the_first_model_returns_when_its_limit_resets(post, monkeypatch):
    queue, sent = post
    queue += [Reply(429, text=DAY_LIMIT), answer('{"word": "backup"}'), answer('{"word": "main"}')]
    assert ai.ask("rules", "pages", Answer).word == "backup"
    monkeypatch.setattr(ai, "_pacific_date", lambda: "2099-01-01")
    assert ai.ask("rules", "pages", Answer).word == "main"
    assert sent[-1]["model"] == ai.CAREFUL_MODELS[0]


def test_saved_answers_still_work_when_the_limit_is_used_up(post):
    queue, sent = post
    queue += [answer('{"word": "saved"}'), Reply(429, text=DAY_LIMIT), answer('{"word": "backup"}')]
    ai.ask("rules", "pages", Answer)
    ai.ask("rules", "other pages", Answer)
    assert ai.ask("rules", "pages", Answer).word == "saved" and len(sent) == 3


def test_all_limits_used_up_gives_a_clear_message(post):
    queue, sent = post
    queue += [Reply(429, text=DAY_LIMIT)] * 4
    with pytest.raises(ai.AIError, match="used up.*reset at midnight Pacific"):
        ai.ask("rules", "pages", Answer)
    assert len(sent) == 4


def test_other_errors_do_not_switch_models(post):
    queue, sent = post
    queue += [Reply(400)]
    with pytest.raises(ai.AIError, match="400"):
        ai.ask("rules", "pages", Answer)
    assert len(sent) == 1


def test_an_overloaded_model_hands_over_at_once_and_is_skipped_for_a_while(post):
    queue, sent = post
    queue += [Reply(429, text=DAY_LIMIT), Reply(503), answer('{"word": "a"}'), answer('{"word": "b"}')]
    assert ai.ask("rules", "pages", Answer).word == "a"
    assert ai.ask("rules", "more", Answer).word == "b"
    assert [body["model"] for body in sent] == [*ai.CAREFUL_MODELS[:3], ai.CAREFUL_MODELS[2]]


def test_the_last_model_retries_and_its_error_is_shown(post, monkeypatch):
    queue, sent = post
    queue += [Reply(429, text=DAY_LIMIT)] + [Reply(503)] * 6
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    with pytest.raises(ai.AIError, match="Gave up after 4 attempts: gemini-3.5-flash-lite.*503"):
        ai.ask("rules", "pages", Answer)
    assert [body["model"] for body in sent] == [*ai.CAREFUL_MODELS, *ai.FAST_MODELS * 3]
    assert waits == [10, 30, 60]


def test_the_fast_model_stands_in_last_and_thinks_harder_only_then(post):
    queue, sent = post
    queue += [Reply(503)] * 3 + [answer('{"word": "lite"}'), answer('{"word": "email"}')]
    ai.start_recording_models()
    assert ai.ask("rules", "pages", Answer).word == "lite"
    assert ai.models_used() == [*ai.FAST_MODELS] and len(ai.models_skipped()) == 3
    ai.ask("rules", "write", Answer, models=ai.FAST_MODELS)
    assert [body.get("generation_config") for body in sent] == [None] * 3 + [{"thinking_level": "high"}, None]


def test_busy_and_used_up_models_together_give_an_accurate_message(post):
    queue, sent = post
    queue += [Reply(429, text=DAY_LIMIT), Reply(503), Reply(429, text=DAY_LIMIT), Reply(429, text=DAY_LIMIT)]
    with pytest.raises(ai.AIError, match="gemini-3.8-flash was overloaded.*Try again in a few minutes"):
        ai.ask("rules", "pages", Answer)


def test_with_a_fixed_date_old_answers_are_reused(monkeypatch):
    values = iter(range(10))
    get = lambda request={"q": 1}: cache.cached("t", request, lambda: next(values), max_age=-1)  # already too old
    assert [get(), get()] == [0, 1]
    monkeypatch.setenv("TEST_TODAY", "2026-12-25")
    assert [get(), get()] == [1, 1]
    assert get({"q": 2}) == 2  # never saved, so asked as normal
    monkeypatch.setattr(cache, "FRESH", True)
    assert get() == 3


def test_the_list_of_careful_models_is_read_when_asking(post, monkeypatch):
    queue, sent = post
    monkeypatch.setattr(ai, "CAREFUL_MODELS", ("only-this",))
    queue += [answer('{"word": "a"}'), answer('{"word": "b"}')]
    ai.ask("rules", "pages", Answer)
    ai.ask("rules", "pages", Answer, models=("another",))
    assert [body["model"] for body in sent] == ["only-this", "another"]


def test_a_timeout_is_called_a_timeout_and_not_a_limit(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    replies = [requests.Timeout(), Reply(429, text=DAY_LIMIT), answer('{"word": "a"}'), answer('{"word": "b"}')]

    def send(*args, **kwargs):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr("requests.post", send)
    skipped = [{"model": ai.CAREFUL_MODELS[0], "why": "timed_out"}, {"model": ai.CAREFUL_MODELS[1], "why": "daily_limit"}]
    ai.start_recording_models()
    assert ai.ask("rules", "pages", Answer).word == "a" and ai.models_skipped() == skipped
    ai.start_recording_models()  # the next step still knows why the first model is being rested
    assert ai.ask("rules", "more", Answer).word == "b" and ai.models_skipped() == skipped


@pytest.mark.parametrize("value, on", [("", False), ("off", False), ("false", False), ("0", False), ("onn", False),
                                       ("on", True), (" On ", True), ("true", True), ("1", True), ("yes", True)])
def test_prototype_mode_is_off_unless_clearly_turned_on(monkeypatch, value, on):
    monkeypatch.setenv("PROTOTYPE_MODE", value)
    assert ai.careful_models() == (ai.FAST_MODELS if on else ai.CAREFUL_MODELS)
    monkeypatch.delenv("PROTOTYPE_MODE")
    assert ai.careful_models() == ai.CAREFUL_MODELS


def test_saved_answers_are_never_shared_between_models(post, monkeypatch):
    queue, sent = post
    queue += [answer('{"word": "helium"}'), answer('{"word": "lite"}')]
    given = []
    for mode in ("off", "on", "off", "on"):
        monkeypatch.setenv("PROTOTYPE_MODE", mode)
        ai.start_recording_models()
        given.append((ai.ask("rules", "same pages", Answer).word, ai.models_used()))
    helium, lite = ("helium", [ai.CAREFUL_MODELS[0]]), ("lite", [*ai.FAST_MODELS])
    assert given == [helium, lite, helium, lite]
    assert [body["model"] for body in sent] == [ai.CAREFUL_MODELS[0], ai.FAST_MODELS[0]]


def test_prototype_mode_never_falls_back_to_a_scarce_model(post, monkeypatch):
    queue, sent = post
    monkeypatch.setenv("PROTOTYPE_MODE", "on")
    queue += [Reply(429, text=DAY_LIMIT)]
    with pytest.raises(ai.AIError, match="gemini-3.5-flash-lite"):
        ai.ask("rules", "pages", Answer)
    assert [body["model"] for body in sent] == [*ai.FAST_MODELS]
