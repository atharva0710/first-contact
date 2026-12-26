import pytest

import measure_consistency as m
from pipeline import ai, cache, runner, store


def fact(number, use, score, url="u", quote=None):
    return {"id": number, "use": use, "score": score, "url": url,
            "quote": quote or f"quote number {number}", "statement": f"Fact {number}"}


def test_changes_between_repeats_are_counted():
    results = [
        {"best_hook": 1, "facts": [fact(1, "hook", 88), fact(2, "choose", 40)]},
        {"best_hook": 1, "facts": [fact(1, "hook", 80), fact(2, "choose", 40)]},
        {"best_hook": None, "facts": [fact(1, "choose", 55), fact(2, "choose", 45)]},
    ]
    found = m.compare(results)
    assert (found["same_hook"], found["top_hook"], found["found_in_all"], found["never_changed"]) == (2, "Fact 1", 2, 1)
    assert [x["fact"]["id"] for x in found["flipped"]] == [1]
    text = m.report(found)
    assert "Same hook in 2 of 3" in text and "hook 2 time(s), choose 1 time(s)" in text
    assert "HHC" in text and "55-88" in text


def test_facts_from_new_extractions_match_on_page_and_quote():
    quote = "the company bought two smaller firms in May"
    results = [
        {"best_hook": 1, "facts": [fact(1, "hook", 80, quote=quote)]},
        {"best_hook": 7, "facts": [fact(7, "hook", 70, quote="bought two smaller firms"),
                                   fact(8, "choose", 10, url="other", quote=quote)]},
    ]
    found = m.compare(results, m.same_evidence)
    assert (len(found["facts"]), found["found_in_all"], found["same_hook"]) == (2, 1, 2)
    assert "HH" in m.report(found) and "-C" in m.report(found)


@pytest.fixture
def saved_run(tmp_path, monkeypatch):
    """A run with its facts saved, and a judge step that goes through ai.ask without the network."""
    monkeypatch.setattr(m, "OUTPUT", tmp_path / "consistency")
    monkeypatch.setenv("TEST_TODAY", "2026-12-25")
    run_id = store.create("Priya Shah", "Northwind Foods", "VP Finance", status="ready")
    store.save_step(run_id, "identify", {"status": "confirmed", "people": []})
    store.save_step(run_id, "extract", {"facts": []})
    sent = []

    def fake_step(step, run):
        answer = cache.cached("gemini", {"models": ai.careful_models()}, lambda: send(), max_age=1)
        return {"best_hook": 1, "facts": [fact(1, "hook", answer)]}

    def send():
        if len(sent) == limit[0]:
            raise ai.AIError("Today's free Gemini limit is used up")
        sent.append(ai.careful_models())
        return 80

    limit = [99]
    monkeypatch.setattr(runner, "do_step", fake_step)
    return run_id, sent, limit


def test_each_repeat_is_new_and_a_limit_wastes_nothing(saved_run, monkeypatch, capsys):
    run_id, sent, limit = saved_run
    monkeypatch.setenv("PROTOTYPE_MODE", "on")  # must not replace the model being measured
    before = cache.ROOT, ai.CAREFUL_MODELS
    limit[0] = 2
    m.main([str(run_id), "--yes", "--model", "one-model"])
    out = capsys.readouterr().out
    assert "Stopped after 2 of 3" in out and "Same hook in 2 of 2" in out
    limit[0] = 99
    m.main([str(run_id), "--yes", "--model", "one-model"])
    assert sent == [("one-model",)] * 3  # only the missing repeat was sent the second time
    assert "Same hook in 3 of 3" in capsys.readouterr().out
    assert (cache.ROOT, ai.CAREFUL_MODELS) == before


def test_nothing_is_sent_without_a_yes(saved_run, monkeypatch, capsys):
    run_id, sent, _ = saved_run
    monkeypatch.setattr("builtins.input", lambda _: "")
    m.main([str(run_id)])
    out = capsys.readouterr().out
    assert "Up to 3 careful requests" in out and "Nothing sent" in out and not sent
