"""Open each screen without a browser. No Tavily or Gemini calls."""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from pipeline import runner, store
from views.components import esc, link

ROOT = Path(__file__).parent.parent
FACT = {"id": 1, "use": "hook", "score": 88, "ratings": {"recency": 5}, "reason": "Good reason", "limited_by": [], "claim": "c",
        "statement": "It spent $5 million and $6 million.", "quote": "spent $5 million", "url": "https://a.com/x", "published": "2026-11-20"}
CLAIM = {"excerpt": "Hello there.", "kind": "courtesy", "supported": True, "why": "No claim."}
DRAFT = {"status": "ready", "subject": "Subject", "email": "Hi Priya,\n\nHello there.\n\nBest,\n[Your name]", "problems": [],
         "claims": [CLAIM], "attempts": [{"subject": "Subject", "body": "Hello there.", "problems": [], "claims": [CLAIM]}]}
PERSON = {"description": "A CFO", "relation": "former", "current_company": "Contoso", "current_role": "CFO", "quote": "has left", "url": "https://a.com"}


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "runs.db")


def add(status="ready", identity="confirmed", stop_after=None):
    run_id = store.create("Priya Shah", "Northwind", "CFO", status=status)
    outputs = {
        "research": {"pages": [{"title": "T", "url": "https://a.com", "job": {"status": "closed", "reason": "gone"}}],
                     "dropped": [{"title": "D", "url": "https://b.com", "dropped": "about the share price"}], "failed": {}},
        "identify": {"status": identity, "message": "Message", "people": [PERSON], "other_names": []},
        "extract": {"facts": [FACT], "rejected": [], "recovered": []},
        "judge": {"facts": [FACT], "best_hook": 1, "picture": {"happening": [], "pressure": [], "why_this_person": [], "removed": []}},
        "draft": DRAFT,
    }
    for step, output in outputs.items():
        store.save_step(run_id, step, output, 1.0)
        if step == stop_after:
            break
    return run_id


def open_page(name, **state):
    app = AppTest.from_file(str(ROOT / "views" / name), default_timeout=20)
    for key, value in state.items():
        app.session_state[key] = value
    app.run()
    assert not app.exception, app.exception
    return app


def button(app, label):
    return next(b for b in app.button if b.label == label)


@pytest.mark.parametrize("name", ["new_run.py", "review.py", "dashboard.py"])
def test_empty_screens_open(name):
    open_page(name)


@pytest.mark.parametrize("name", ["review.py", "dashboard.py"])
def test_screens_open_with_runs(name):
    add(), add("needs_you", "changed_job", "identify"), add("failed", stop_after="research")
    open_page(name)


def test_approving_saves_the_edited_version():
    run_id = add()
    app = open_page("review.py")
    app.text_input[0].set_value("My subject").run()
    assert any("changed the draft" in w.value for w in app.warning)
    button(app, "Approve").click().run()
    run = store.get(run_id)
    assert run["status"] == "approved" and run["final_subject"] == "My subject"
    assert "not checked" in run["note"]


def test_new_run_needs_all_three_fields(monkeypatch):
    monkeypatch.setattr(runner, "start", lambda *_: pytest.fail("should not start"))
    app = open_page("new_run.py")
    app.text_input[0].set_value("Priya Shah")
    button(app, "Start research").click().run()
    assert "Fill in the name" in app.error[0].value


@pytest.mark.parametrize("identity, label", [("changed_job", "Research them at Contoso"), ("not_found", "Use company facts only")])
def test_paused_run_offers_a_way_forward(identity, label):
    app = open_page("new_run.py", run_id=add("needs_you", identity, "identify"))
    assert button(app, label)


def test_finished_run_offers_review():
    assert button(open_page("new_run.py", run_id=add()), "Review the draft")


def test_web_text_is_shown_as_written():
    assert esc("$5 and $6 ![x](http://evil)") == r"\$5 and \$6 \!\[x\]\(http\://evil\)"
    assert link("javascript:alert(1)", "Click") == "Click"
    assert json.dumps(link("https://a.com/(x)", "T")) == '"[T](https://a.com/%28x%29)"'


def test_following_someone_to_a_new_job_starts_a_new_run(monkeypatch):
    old = add("needs_you", "changed_job", "identify")
    started = []

    def start(*args):
        started.append(args)
        return store.create(*args)

    monkeypatch.setattr(runner, "start", start)
    app = open_page("new_run.py", run_id=old)
    button(app, "Research them at Contoso").click().run()
    assert started == [("Priya Shah", "Contoso", "CFO")]
    assert store.get(old)["status"] == "rejected" and "Contoso" in store.get(old)["note"]


def test_two_runs_for_the_same_person_are_not_mixed_up():
    older, newer = add(), add()
    app = open_page("review.py")
    app.text_input[0].set_value("Only for the newer run").run()
    assert app.text_input[0].value == "Only for the newer run"
    button(app, "Approve").click().run()
    assert store.get(newer)["final_subject"] == "Only for the newer run"
    assert store.get(older)["status"] == "ready"


def test_steps_done_by_a_backup_model_are_labelled():
    run_id = add()
    store.save_step(run_id, "judge", store.get(run_id)["steps"]["judge"]["output"], 2.0, models=["gemini-3.8-flash"])
    app = open_page("new_run.py", run_id=run_id)
    assert any("Gemini 3.8 Flash as backup" in e.label for e in app.expander)
    for name in ("review.py", "new_run.py"):
        assert any("Gemini 3.8 Flash did part of this run" in i.value for i in open_page(name, run_id=run_id).info)


def test_history_made_before_models_were_recorded_still_opens(tmp_path):
    import sqlite3
    db = sqlite3.connect(store.DB)
    db.execute("CREATE TABLE steps (run_id INTEGER, step TEXT, output TEXT, seconds REAL, reused INTEGER, PRIMARY KEY (run_id, step))")
    db.execute("INSERT INTO steps VALUES (1, 'research', '{}', 1.0, 0)")
    db.commit()
    db.close()
    assert store.create("A", "B", "C") == 1
    assert store.get(1)["steps"]["research"]["models"] == []
