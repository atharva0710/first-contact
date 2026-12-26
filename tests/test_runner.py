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
