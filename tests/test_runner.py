"""Pausing, resuming and saving. None of these call Tavily or Gemini."""

import pytest

from pipeline import runner, store
from pipeline.ai import AIError
from pipeline.research import Research

NOW = {"description": "d", "relation": "current", "current_company": "Northwind", "current_role": "Group CFO"}
OUTPUTS = {
    "research": {"pages": [], "dropped": [], "failed": {}},
    "identify": {"status": "confirmed", "message": "m", "people": [NOW], "other_names": []},
    "extract": {"facts": [], "rejected": [], "recovered": []},
    "judge": {"facts": [], "best_hook": None, "picture": {}},
    "draft": {"status": "low_confidence"},
}


@pytest.fixture
def steps(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "runs.db")
    outputs, calls = dict(OUTPUTS), []

    def fake(step, run):
        calls.append(step)
        if isinstance(outputs[step], Exception):
            raise outputs[step]
        return outputs[step]

    monkeypatch.setattr(runner, "do_step", fake)
    return outputs, calls


def new():
    return store.create("Priya Shah", "Northwind", "CFO")


def test_a_full_run_saves_every_step(steps):
    run_id = new()
    runner.work(run_id)
    run = store.get(run_id)
    assert run["status"] == "low_confidence" and set(run["steps"]) == set(runner.STEPS)
    assert runner.role(run) == "Group CFO"


@pytest.mark.parametrize("error, message", [(AIError("limit used up"), "limit used up"), (KeyError("x"), "KeyError")])
def test_a_failed_run_continues_from_the_failed_step(steps, error, message):
    outputs, calls = steps
    outputs["judge"] = error
    run_id = new()
    runner.work(run_id)
    failed = store.get(run_id)
    assert failed["status"] == "failed" and message in failed["error"]
    outputs["judge"] = OUTPUTS["judge"]
    calls.clear()
    runner.work(run_id)
    assert calls == ["judge", "draft"] and store.get(run_id)["error"] is None


def test_an_unclear_person_pauses_until_the_rep_decides(steps):
    outputs, calls = steps
    people = [NOW, {**NOW, "current_role": "Clerk"}]
    outputs["identify"] = {**OUTPUTS["identify"], "status": "choose", "people": people}
    run_id = new()
    runner.work(run_id)
    assert store.get(run_id)["status"] == "needs_you" and calls == ["research", "identify"]
    runner.work(run_id)
    assert calls == ["research", "identify"]  # continuing without an answer does nothing
    store.update(run_id, choice={"person": 1})
    runner.work(run_id)
    run = store.get(run_id)
    assert run["status"] == "low_confidence" and runner.role(run) == "Clerk"


def test_company_only_drops_facts_about_the_unconfirmed_person(monkeypatch):
    facts = [{"about": "person"}, {"about": "company"}]
    monkeypatch.setattr(runner, "extract", lambda *_: (facts, []))
    run = {"name": "P", "company": "N", "role": "CFO", "choice": {"company_only": True},
           "steps": {"research": {"output": OUTPUTS["research"]}, "identify": {"output": {**OUTPUTS["identify"], "people": []}}}}
    output = runner.do_step("extract", run)
    assert [f["about"] for f in output["facts"]] == ["company"] and len(output["rejected"]) == 1
    assert runner.role(run) == "CFO"


def test_only_one_run_works_at_a_time(steps, monkeypatch):
    monkeypatch.setattr(runner, "_active", {"run_id": 99})
    assert runner.start("A", "B", "C") is None
    run_id = new()
    assert runner.was_interrupted(store.get(run_id))


def drafted(steps):
    run_id = new()
    runner.work(run_id)
    return run_id


def written(hook_id):
    return {"status": "ready", "hook": hook_id, "subject": "S", "email": "Hi Priya,\n\nHello.\n\nBest,\n[Your name]"}


def test_a_redraft_reruns_only_the_draft_and_keeps_the_earlier_one(steps, monkeypatch):
    run_id = drafted(steps)
    asked = []
    monkeypatch.setattr(runner, "write", lambda p, role, judged, hook_id, change: asked.append(hook_id) or written(hook_id))
    monkeypatch.setattr(runner, "look_closer", lambda *_: {"worried": []})
    steps[1].clear()
    runner.rewrite(run_id, 2)
    runner.rewrite(run_id, 3)
    run = store.get(run_id)
    draft = run["steps"]["draft"]["output"]
    assert asked == [2, 3] and steps[1] == [] and run["status"] == "ready" and run["error"] is None
    assert draft["hook"] == 3 and draft["earlier"] == [{"status": "low_confidence"}, {**written(2), "second_check": {"worried": []}}]


@pytest.mark.parametrize("error, message", [(AIError("limit used up"), "limit used up"), (ValueError("x"), "ValueError")])
def test_a_failed_redraft_leaves_the_old_draft_and_says_why(steps, monkeypatch, error, message):
    run_id = drafted(steps)

    def fail(*_, **__):
        raise error

    monkeypatch.setattr(runner, "write", fail)
    runner.rewrite(run_id, 2)
    run = store.get(run_id)
    assert run["status"] == "low_confidence" and message in run["error"]
    assert run["steps"]["draft"]["output"] == {"status": "low_confidence"}


def test_a_redraft_cut_off_by_closing_the_app_stays_reviewable(steps, monkeypatch):
    run_id = drafted(steps)

    def closed(*_, **__):
        raise SystemExit

    monkeypatch.setattr(runner, "write", closed)
    with pytest.raises(SystemExit):
        runner.rewrite(run_id, 2)
    run = store.get(run_id)
    assert run["status"] == "low_confidence" and run["error"] == runner.INTERRUPTED
    assert not runner.was_interrupted(run)


def test_redraft_waits_its_turn_and_only_touches_drafts_awaiting_review(steps, monkeypatch):
    run_id = drafted(steps)
    with runner._lock:
        assert not runner.redraft(run_id, 2)
    store.update(run_id, status="approved")
    assert not runner.redraft(run_id, 2)
    assert runner._lock.acquire(blocking=False)  # the lock was given back
    runner._lock.release()


def test_redraft_works_in_the_background_and_frees_the_lock(steps, monkeypatch):
    run_id = drafted(steps)
    monkeypatch.setattr(runner, "write", lambda *_, **__: written(2))
    assert runner.redraft(run_id, 2)
    assert runner._lock.acquire(timeout=5)  # released when the redraft ends
    runner._lock.release()
    assert store.get(run_id)["steps"]["draft"]["output"]["hook"] == 2 and not runner.redrafting(run_id)


def test_starting_a_run_works_in_the_background(steps):
    run_id = runner.start("A", "B", "C")
    assert runner._lock.acquire(timeout=5)
    runner._lock.release()
    assert store.get(run_id)["status"] == "low_confidence" and not runner.active()


def test_job_adverts_are_not_used_to_identify_the_person(monkeypatch):
    seen = []
    monkeypatch.setattr(runner, "identify", lambda p, pages: seen.extend(pages) or {})
    pages = [{"url": "a"}, {"url": "b", "job": {"status": "open"}}]
    run = {"name": "P", "company": "N", "role": "CFO", "choice": None,
           "steps": {"research": {"output": {**OUTPUTS["research"], "pages": pages}}}}
    runner.do_step("identify", run)
    assert seen == pages[:1]


@pytest.mark.parametrize("skipped", [[], [{"model": "gemini-helium", "why": "timed_out"}]])
def test_skipped_models_are_saved_only_when_there_are_some(monkeypatch, skipped):
    monkeypatch.setattr(runner.ai, "models_skipped", lambda: skipped)
    run_id = new()
    assert runner.record_step(run_id, "judge", lambda: {"facts": []}) is None
    assert store.get(run_id)["steps"]["judge"]["output"].get("skipped_models", []) == skipped
    assert ("skipped_models" in store.get(run_id)["steps"]["judge"]["output"]) == bool(skipped)


@pytest.mark.parametrize("found", [{"worried": ["broken grammar"]}, {"failed": "it did not answer within 10 seconds"}])
@pytest.mark.parametrize("status", ["ready", "low_confidence", "needs_attention"])
def test_the_second_check_only_adds_a_note(monkeypatch, found, status):
    """Whatever it finds, the draft, its problems and its status stay exactly as the current checker left them."""
    fact = {"id": 2, "use": "hook", "statement": "It bought a bakery."}
    draft, seen = {**written(2), "status": status, "problems": ["p"]}, []
    monkeypatch.setattr(runner, "write", lambda *_, **__: dict(draft))
    monkeypatch.setattr(runner, "look_closer", lambda *given: seen.append(given) or found)
    run = {"name": "Priya Shah", "company": "Northwind", "role": "CFO", "choice": None,
           "steps": {"identify": {"output": {"status": "confirmed", "people": []}}, "judge": {"output": {"facts": [fact]}}}}
    assert runner.write_and_look(run) == {**draft, "second_check": found}
    [(email, p, role, hook)] = seen
    assert (email.subject, email.body, role, hook) == ("S", "Hello.", "CFO", fact)
