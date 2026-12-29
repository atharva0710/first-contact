"""Open each screen without a browser. No Tavily or Gemini calls."""

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from pipeline import runner, sources, store
from pipeline.ai import AIError
from views.components import esc, fact_date, link, with_known_names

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


def texts(app):
    kinds = (app.markdown, app.warning, app.info, app.error, app.caption, app.code, app.subheader)
    return "\n".join(str(element.value) for kind in kinds for element in kind)


def two_hooks(run_id, **judged):
    other = {**FACT, "id": 2, "statement": "It opened a plant.", "reason": "Second reason", "claim": "c2",
             "event_date": "2026-09", "source_type": "filing", "url": "https://c.com"}
    store.save_step(run_id, "judge", {**store.get(run_id)["steps"]["judge"]["output"], "facts": [FACT, other], **judged})


def redraft_now(monkeypatch, problem=None):
    """Run the redraft at once instead of in the background."""
    def write(p, role, judged, hook_id, change):
        if problem:
            raise AIError(problem)
        return {**DRAFT, "subject": "Plant", "email": "Hi Priya,\n\nA new one.\n\nBest,\n[Your name]", "hook": hook_id,
                "request": change["request"] if change else None, "seen": change}

    def redraft(run_id, hook_id, change=None):
        runner.rewrite(run_id, hook_id, change)
        runner._active.clear()
        return True

    monkeypatch.setattr(runner, "write", write)
    monkeypatch.setattr(runner, "redraft", redraft)


def test_using_another_hook_shows_the_new_draft_and_keeps_the_old_one(monkeypatch):
    run_id = add()
    two_hooks(run_id)
    redraft_now(monkeypatch)
    app = open_page("review.py")
    assert "Used in this draft" in texts(app)
    app.text_input[0].set_value("My unsaved words").run()
    button(app, "Use this hook").click().run()
    assert not app.exception
    assert app.text_input[0].value == "Plant" and "A new one." in app.text_area[0].value
    shown = texts(app)
    assert "Second reason" in shown and "My unsaved words" in shown and "Subject: Subject" in shown
    assert app.expander[0].label == "Earlier drafts (1)"
    dashboard = open_page("dashboard.py")
    assert list(dashboard.dataframe[0].value["Hook"]) == ["It opened a plant."]
    button(app, "Approve").click().run()
    assert store.get(run_id)["final_subject"] == "Plant" and not store.get(run_id)["edits"]["changed"]


def test_the_rep_can_ask_for_a_change_and_their_own_edits_go_with_it(monkeypatch):
    run_id = add()
    redraft_now(monkeypatch)
    app = open_page("review.py")
    app.text_area[0].set_value("Hi Priya,\n\nMy own words.\n\nBest,\nAtharva").run()
    next(box for box in app.text_input if box.label == "What should change?").set_value("isko *chhota* karo")
    button(app, "Rewrite").click().run()
    assert not app.exception
    draft = store.get(run_id)["steps"]["draft"]["output"]
    assert draft["seen"] == {"request": "isko *chhota* karo", "subject": "Subject", "email": "Hi Priya,\n\nMy own words.\n\nBest,\nAtharva"}
    assert draft["hook"] == 1 and "A new one." in app.text_area[0].value
    assert "You asked for: " + esc("isko *chhota* karo") in texts(app) and "My own words." in texts(app)
    button(app, "Shorter").click().run()
    assert "shorter" in store.get(run_id)["steps"]["draft"]["output"]["request"]
    button(app, "Approve").click().run()
    assert store.get(run_id)["edits"]["rewrites"] == 2
    assert "0 approved unchanged, 1 approved after edits" in texts(open_page("dashboard.py"))
    assert "Rewrites you asked for: 2" in texts(open_page("dashboard.py", shown_run=run_id))


def test_an_empty_request_changes_nothing(monkeypatch):
    run_id = add()
    monkeypatch.setattr(runner, "redraft", lambda *_: pytest.fail("nothing was asked"))
    app = open_page("review.py")
    button(app, "Rewrite").click().run()
    assert app.toast[0].value == "Write what should change first."
    assert store.get(run_id)["steps"]["draft"]["output"] == DRAFT


def test_a_request_that_cannot_start_is_not_lost(monkeypatch):
    add()
    monkeypatch.setattr(runner, "redraft", lambda *_: False)
    app = open_page("review.py")
    next(box for box in app.text_input if box.label == "What should change?").set_value("Be direct")
    button(app, "Rewrite").click().run()
    assert "Another run is in progress" in app.toast[0].value
    assert next(box for box in app.text_input if box.label == "What should change?").value == "Be direct"


def test_a_failed_redraft_keeps_the_draft_and_the_edits(monkeypatch):
    run_id = add()
    two_hooks(run_id)
    redraft_now(monkeypatch, "Today's limit is used up")
    app = open_page("review.py")
    app.text_input[0].set_value("My unsaved words").run()
    button(app, "Use this hook").click().run()
    assert app.text_input[0].value == "My unsaved words"
    assert "limit is used up" in app.error[0].value
    assert store.get(run_id)["status"] == "ready"


def test_a_draft_being_rewritten_is_locked_and_edits_survive(monkeypatch):
    run_id = add()
    app = open_page("review.py")
    app.text_input[0].set_value("My unsaved words").run()
    monkeypatch.setattr(runner, "_active", {"run_id": run_id, "step": "draft", "since": time.time(), "redraft": True})
    app.run()
    assert button(app, "Approve").disabled and button(app, "Weak hook").disabled and app.text_input[0].disabled
    runner._active.clear()  # the redraft failed, so the same draft is shown again
    app.run()
    assert not app.text_input[0].disabled and app.text_input[0].value == "My unsaved words"


def test_one_click_rejects_with_a_reason_and_the_dashboard_sums_up():
    run_id = add()
    app = open_page("review.py")
    app.text_input[0].set_value("Better subject").run()
    button(app, "Sounds generic").click().run()
    run = store.get(run_id)
    assert run["status"] == "rejected" and run["reject_reason"] == "Sounds generic"
    assert run["edits"]["added"] == ["Better subject"] and run["edits"]["removed"] == ["Subject"]
    old = add("approved")  # decided before edits were recorded
    store.update(old, final_subject="s", final_email="e", decided_at=store.now())
    app = open_page("dashboard.py")
    summary = texts(app)
    assert "1 rejected" in summary and "Sounds generic" in summary and "0 approved unchanged" in summary
    assert "1 approved, edits not recorded" in summary


def test_warnings_source_types_and_dates_are_shown():
    run_id = add()
    two_hooks(run_id, fit_warnings=[{"kind": "role", "text": "Not a finance buyer."}])
    research = store.get(run_id)["steps"]["research"]["output"]
    research["pages"][0]["read_in_full"] = True
    research["failed"] = {"full_text": "No credits left"}
    store.save_step(run_id, "research", research)
    app = open_page("review.py")
    assert any("Not a finance buyer" in w.value for w in app.warning)
    shown = texts(app)
    assert "Happened Sep 2026" in shown and "Event date unknown, article from 20 Nov 2026" in shown
    assert sources.LABELS["filing"] in shown and sources.LABELS[sources.source_type(FACT["url"], "Northwind")] in shown
    app = open_page("new_run.py", run_id=run_id)
    assert any("1 read in full" in e.label and "searches failed" not in e.label for e in app.expander)
    assert any("fit warning" in e.label for e in app.expander)
    assert any("only extracts" in w.value for w in app.warning)


def test_a_fixed_test_date_is_announced(monkeypatch):
    monkeypatch.setenv("TEST_TODAY", "2026-01-02")
    assert any("2 Jan 2026" in i.value for i in open_page("new_run.py").info)


def open_app(monkeypatch, address="localhost", password=None):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *_, **__: False)  # keep the real .env out of tests
    option = st.get_option
    monkeypatch.setattr(st, "get_option", lambda name: address if name == "server.address" else option(name))
    if password:
        monkeypatch.setenv("APP_PASSWORD", password)
    add()
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20)
    app.run()
    assert not app.exception, app.exception
    return app


@pytest.mark.parametrize("address", ["localhost", "127.0.0.1", "::1"])
def test_no_password_is_needed_on_this_computer_only(monkeypatch, address):
    app = open_app(monkeypatch, address)
    assert app.title[0].value == "Who are you writing to?"


@pytest.mark.parametrize("address", [None, "0.0.0.0", "example.com"])
def test_an_open_app_without_a_password_refuses(monkeypatch, address):
    app = open_app(monkeypatch, address)
    assert "APP_PASSWORD" in app.error[0].value and not app.title and not app.button


def test_the_password_guards_every_screen(monkeypatch):
    waits = []
    monkeypatch.setattr(time, "sleep", waits.append)
    app = open_app(monkeypatch, None, "s3cret-é")
    assert not app.title and len(app.text_input) == 1
    app.text_input[0].set_value("wrong")
    button(app, "Open the app").click().run()
    assert "not right" in app.error[0].value and 2 in waits and not app.title
    app.switch_page("views/dashboard.py").run()
    assert not app.title and not app.dataframe
    app.text_input[0].set_value("s3cret-é")
    button(app, "Open the app").click().run()
    assert app.title
    app.run()
    assert app.title and not app.exception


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


def model_note(app):
    """The one visible line about backup models, then the reasons inside it."""
    note = next(e for e in app.expander if "did part of this run" in e.label)
    return "\n".join([note.label, *(m.value for m in note.markdown)])


def test_steps_done_by_a_backup_model_are_labelled():
    run_id = add()
    store.save_step(run_id, "judge", store.get(run_id)["steps"]["judge"]["output"], 2.0, models=["gemini-3.8-flash"])
    app = open_page("new_run.py", run_id=run_id)
    assert any("Gemini 3.8 Flash as backup" in e.label for e in app.expander)
    for name in ("review.py", "new_run.py"):
        note = model_note(open_page(name, run_id=run_id))
        assert "Gemini 3.8 Flash did part of this run" in note and "reason was not recorded" in note
        assert "daily limit" not in note


def test_history_made_before_models_were_recorded_still_opens(tmp_path):
    import sqlite3
    db = sqlite3.connect(store.DB)
    db.execute("CREATE TABLE steps (run_id INTEGER, step TEXT, output TEXT, seconds REAL, reused INTEGER, PRIMARY KEY (run_id, step))")
    db.execute("INSERT INTO steps VALUES (1, 'research', '{}', 1.0, 0)")
    db.commit()
    db.close()
    assert store.create("A", "B", "C") == 1
    assert store.get(1)["steps"]["research"]["models"] == []


def test_a_bare_current_year_is_not_shown_as_unknown(monkeypatch):
    monkeypatch.setenv("TEST_TODAY", "2026-12-26")
    fact = {"event_date": "2026", "published": "2026-08-14"}
    assert fact_date(fact) == "Happened in 2026, exact date unknown, article from 14 Aug 2026"
    assert fact_date({**fact, "event_date": None}).startswith("Event date unknown")


def test_pages_are_labelled_with_names_learned_later():
    page = {"url": "https://ir.northwindgroup.com/x"}
    run = {"company": "Northwind Foods", "steps": {"identify": {"output": {"other_names": [
        {"name": "Northwind Group", "could_mean_other": False}]}}}}
    assert with_known_names({"pages": [page], "dropped": []}, run)["pages"][0]["source_type"] == "company"


def test_a_double_click_cannot_decide_the_next_draft():
    add(), add()
    app = open_page("review.py")
    button(app, "Weak hook").click().run()
    assert "Draft rejected: Weak hook" in app.success[0].value
    assert not any(b.label in ("Weak hook", "Approve") for b in app.button)
    button(app, "Review the next draft (1 waiting)").click().run()
    assert button(app, "Approve")


def test_a_timeout_is_named_as_the_reason_for_a_backup():
    run_id = add()
    output = {**store.get(run_id)["steps"]["judge"]["output"],
              "skipped_models": [{"model": "gemini-helium", "why": "timed_out"}]}
    store.save_step(run_id, "judge", output, 2.0, models=["gemini-3.6-flash"])
    note = model_note(open_page("review.py"))
    assert "Gemini Helium did not answer within 2 minutes, so Gemini 3.6 Flash did this step" in note
    assert "limit" not in note


def buttons(app):
    return sum(b.label == "Use this hook" for b in app.button)


def test_with_no_automatic_hook_the_rep_can_still_pick_a_fact(monkeypatch):
    run_id = add("low_confidence")
    careful = {**FACT, "id": 2, "use": "choose", "cautions": ["It has no clear link to what Zamp sells."],
               "claim": None, "statement": "It opened a plant."}
    never = {**FACT, "id": 3, "use": "avoid", "cautions": ["Never because."], "claim": None}
    judged = {**store.get(run_id)["steps"]["judge"]["output"], "facts": [careful, never], "best_hook": None}
    store.save_step(run_id, "judge", judged)
    store.save_step(run_id, "draft", {**DRAFT, "status": "low_confidence", "hook": None})
    redraft_now(monkeypatch)
    app = open_page("review.py")
    assert buttons(app) == 2  # the same fact, in the short list and in "All facts"
    assert any("pick a fact below" in w.value for w in app.warning)
    assert "no clear link to what Zamp sells" in texts(app)
    assert any("no clear link" in c.value for c in app.caption)  # beside the button, without opening anything
    button(app, "Use this hook").click().run()
    assert not app.exception and app.text_input[0].value == "Plant"
    assert any("Use with care" in w.value and "no clear link" in w.value for w in app.warning)
    assert buttons(app) == 0  # the only usable fact is now in use


@pytest.mark.parametrize("click, label, heading", [
    ("Approve", "Open the approved email", "**Approved email**"),
    ("Weak hook", "Open the rejected email", "**Rejected email**")])
def test_a_decided_email_can_be_opened_straight_away(monkeypatch, click, label, heading):
    run_id = add()
    app = open_app(monkeypatch, "localhost")  # adds a second draft, so the page stops after the message
    app.session_state["review_id"] = run_id
    app.switch_page("views/review.py").run()
    button(app, click).click().run()
    button(app, label).click().run()
    assert not app.exception and app.title[0].value == "Dashboard"
    assert heading in texts(app) and not app.dataframe
    button(app, "Back to all runs").click().run()
    assert app.dataframe and heading not in texts(app)


def test_review_shows_only_three_other_facts_and_never_a_forbidden_one():
    run_id = add()
    others = [{**FACT, "id": n, "statement": f"Fact number {n}."} for n in range(2, 7)]
    others[0] = {**others[0], "use": "avoid", "cautions": ["Never because."]}
    store.save_step(run_id, "judge", {**store.get(run_id)["steps"]["judge"]["output"], "facts": [FACT, *others]})
    app = open_page("review.py")
    short = [b.key for b in app.button if b.key and b.key.startswith("other")]
    assert short == ["other3", "other4", "other5"]  # not 1, which is in use, nor 2, which is never used
    assert any(e.label == "All 6 facts, with scores and sources (1 never used)" for e in app.expander)


def test_a_run_saved_before_the_three_levels_opens_with_buttons():
    run_id = add()
    old = {**FACT, "id": 2, "use": "background", "limited_by": ["describes a problem or pressure"], "claim": None}
    never = {**FACT, "id": 3, "use": "avoid", "limited_by": ["sensitive topic"]}
    store.save_step(run_id, "judge", {**store.get(run_id)["steps"]["judge"]["output"], "facts": [FACT, old, never]})
    app = open_page("review.py")
    assert buttons(app) == 2 and "describes a problem or pressure" in texts(app)
    open_page("dashboard.py")
    assert open_page("new_run.py", run_id=run_id)


def test_job_board_roles_and_failures_are_shown():
    run_id = add()
    research = store.get(run_id)["steps"]["research"]["output"]
    research["pages"].append({"title": "Controller", "url": "https://jobs.lever.co/northwind/1", "found_by": ["job_board"],
                              "source_type": "job_board", "job": {"status": "open", "reason": "listed", "posted": None}})
    research["failed"] = {"job_board": "Lever did not answer"}
    store.save_step(run_id, "research", research)
    app = open_page("new_run.py", run_id=run_id)
    label = next(e.label for e in app.expander if "pages kept" in e.label)
    assert "1 open finance role" in label and "job board could not be read" in label and "searches failed" not in label
    assert any("open roles may be missing" in w.value for w in app.warning)
    assert sources.LABELS["job_board"] in texts(app)


def test_prototype_mode_is_announced_only_when_on(monkeypatch):
    assert not open_page("new_run.py").warning
    monkeypatch.setenv("PROTOTYPE_MODE", "on")
    [note] = open_page("new_run.py").warning
    assert "Prototype mode is on" in note.value and "Gemini 3.5 Flash Lite" in note.value


@pytest.mark.parametrize("name, key", [("new_run.py", "run_id"), ("review.py", "review_id")])
def test_a_prototype_run_stays_marked_after_the_mode_is_off(name, key):
    run_id = add()
    for step in ("identify", "extract", "draft"):
        store.save_step(run_id, step, store.get(run_id)["steps"][step]["output"], 1.0, models=["gemini-3.5-flash-lite"])
    app = open_page(name, **{key: run_id})
    note = next(w.value for w in app.warning if "Prototype run" in w.value)
    assert "Confirm the person, Extract facts." in note
    if name == "new_run.py":
        assert any("Extract facts** (1s, Gemini 3.5 Flash Lite)" in e.label for e in app.expander)


def test_the_fast_model_as_last_backup_is_labelled_only_where_it_stood_in():
    run_id = add()
    output = {**store.get(run_id)["steps"]["judge"]["output"],
              "skipped_models": [{"model": "gemini-helium", "why": "overloaded"}]}
    store.save_step(run_id, "judge", output, 2.0, models=["gemini-3.5-flash-lite"])
    store.save_step(run_id, "draft", DRAFT, 1.0, models=["gemini-3.5-flash-lite"])  # its normal job
    app = open_page("new_run.py", run_id=run_id)
    assert [e.label.split("**")[1] for e in app.expander if "Lite as backup" in e.label] == ["Choose the hook"]
    [note] = [w.value for w in app.warning if "careful steps" in w.value]
    assert "The last backup was used" in note and "Prototype" not in note
    assert "Write and check" not in model_note(app)


def test_a_normal_run_is_not_marked_as_a_prototype():
    run_id = add()  # models not recorded, like the oldest runs
    store.save_step(run_id, "draft", DRAFT, 1.0, models=["gemini-3.5-flash-lite"])  # writing always uses it
    assert not any("Prototype" in w.value for w in open_page("review.py", review_id=run_id).warning)


def with_second_check(result):
    run_id = add()
    store.save_step(run_id, "draft", {**DRAFT, "second_check": result}, 1.0)
    return run_id


def test_look_closer_names_the_question_and_blocks_nothing():
    run_id = with_second_check({"worried": ["broken grammar", "old news sounding new"]})
    app = open_page("review.py", review_id=run_id)
    [note] = [w.value for w in app.warning if "Look closer" in w.value]
    assert "- broken grammar" in note and "- old news sounding new" in note and "You decide" in note
    assert not app.error and store.get(run_id)["status"] == "ready"
    button(app, "Approve").click().run()
    run = store.get(run_id)
    assert run["status"] == "approved" and run["note"] is None


def test_a_second_check_that_did_not_run_says_so():
    app = open_page("review.py", review_id=with_second_check({"failed": "it did not answer within 10 seconds"}))
    assert any("The second check did not run: it did not answer within 10 seconds" in c.value for c in app.caption)
    assert not any("Look closer" in w.value for w in app.warning) and button(app, "Approve")


def test_silence_is_never_shown_as_approval():
    for run_id in (with_second_check({"worried": []}), add()):  # nothing found, and an old run without the check
        app = open_page("review.py", review_id=run_id)
        shown = " ".join(x.value for x in [*app.warning, *app.caption, *app.success, *app.markdown])
        assert "second check" not in shown.lower() and "Look closer" not in shown


def test_checking_my_edits_runs_the_second_check_on_my_version(monkeypatch):
    monkeypatch.setattr("pipeline.draft.check", lambda *_: ([], [CLAIM]))
    seen = []
    monkeypatch.setattr("pipeline.second_check.look_closer", lambda email, *_: seen.append(email.body) or {"worried": ["broken grammar"]})
    app = open_page("review.py", review_id=with_second_check({"worried": ["an invented link between the news and Zamp"]}))
    app.text_area[0].set_value("Hi Priya,\n\nMy own words.\n\nBest,\n[Your name]").run()
    button(app, "Check my edits").click().run()
    [note] = [w.value for w in app.warning if "Look closer" in w.value]
    assert seen == ["My own words."] and "broken grammar" in note and "invented link" not in note


def in_page_order(block):
    for child in block.children.values():
        yield child
        if hasattr(child, "children"):
            yield from in_page_order(child)


def test_problems_and_look_closer_come_before_the_approve_button():
    run_id = add("needs_attention")
    store.save_step(run_id, "draft", {**DRAFT, "status": "needs_attention", "problems": ["Too long."],
                                      "second_check": {"worried": ["broken grammar"]}})
    shown = [str(getattr(e, "label", "") if e.type == "button" else getattr(e, "value", ""))
             for e in in_page_order(open_page("review.py").main) if e.type in ("error", "warning", "button")]
    approve = shown.index("Approve")
    assert any("Too long." in text for text in shown[:approve])
    assert any("Look closer" in text for text in shown[:approve])


def test_a_claim_with_a_problem_is_in_the_open_and_the_rest_are_folded():
    run_id = add("needs_attention")
    bad = {**CLAIM, "excerpt": "We doubled it.", "supported": False, "why": "Nothing says so."}
    store.save_step(run_id, "draft", {**DRAFT, "claims": [CLAIM, bad]})
    app = open_page("review.py")
    [folded] = [e for e in app.expander if "checked, no problem found" in e.label]
    assert folded.label == "1 other claim checked, no problem found"
    inside = [m.value for m in folded.markdown]
    assert len(inside) == 1 and "Hello there" in inside[0]
    assert sum("We doubled it" in m.value for m in app.markdown) == 1


def test_pressing_a_name_on_the_dashboard_opens_that_run():
    run_id = add()
    add("failed", stop_after="research")  # newer, so the run to open is in the second row
    app = open_page("dashboard.py")
    # AppTest has no click for a button inside a table, so send what the browser would send.
    states = app._tree.get_widget_states()
    click = states.widgets.add()
    click.id = app.dataframe[0].proto.button_click_widgets["Prospect"]
    click.string_trigger_value.data = json.dumps({"row": 1, "label": "Priya Shah"})
    app._run(states)
    assert not app.exception and app.session_state["shown_run"] == run_id and not app.dataframe
    assert button(app, "Review the draft")
    app.run()  # still open after another rerun, so its buttons work
    button(app, "Back to all runs").click().run()
    assert app.dataframe


@pytest.mark.parametrize("status", ["running", "needs_you", "ready", "low_confidence", "needs_attention",
                                    "approved", "rejected", "failed", "interrupted"])
def test_a_run_with_any_status_opens(status):
    run_id = add(status, "not_found" if status == "needs_you" else "confirmed")
    store.update(run_id, error="Broke" if status == "failed" else None)
    open_page("review.py")
    open_page("dashboard.py", open_run=run_id)
    open_page("new_run.py", run_id=run_id)


def test_a_saved_run_can_be_replayed_while_another_run_is_stuck(monkeypatch):
    saved, stuck = add(), add("running", stop_after="research")
    monkeypatch.setattr(runner, "_active", {"run_id": stuck, "step": "identify", "since": time.time()})
    app = open_app(monkeypatch)
    app.session_state["shown_run"] = saved
    app.switch_page("views/dashboard.py").run()
    button(app, "Replay this run").click().run()
    assert not app.exception and any("This is a replay" in i.value for i in app.info)
    # Opening the stuck run from the Dashboard goes back to its live screen, not to the replay.
    app.session_state["shown_run"] = stuck
    app.switch_page("views/dashboard.py").run()
    assert not app.exception and app.session_state["run_id"] == stuck


def test_online_history_starts_from_the_saved_copy_and_is_never_overwritten(monkeypatch):
    st.cache_resource.clear()
    monkeypatch.setattr("dotenv.load_dotenv", lambda *_, **__: False)
    monkeypatch.setenv("APP_PASSWORD", "x")
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not store.DB.exists()  # nothing is restored before the password
    app.session_state["signed_in"] = True
    app.run()
    assert not app.exception and len(store.every_run()) == 10
    new = add()
    st.cache_resource.clear()  # as if the app restarted with its disk kept
    app.run()
    assert len(store.every_run()) == 11 and store.get(new)


BAD = {**FACT, "id": 2, "use": "avoid", "cautions": ["Never because."], "claim": None, "statement": "It announced layoffs.",
       "event_date": "2026-11", "url": "https://news.example/cuts"}
HEADING = "**Is now a good time to write?**"


def ago(days):
    return (datetime.now().astimezone() - timedelta(days=days)).isoformat(timespec="seconds")


def saved(status="ready", days=0, facts=(FACT,), name="Priya Shah", company="Northwind", decided_at=None):
    """A finished run made some days ago."""
    run_id = store.create(name, company, "CFO", status=status, created_at=ago(days))
    store.save_step(run_id, "judge", {"facts": list(facts), "best_hook": 1,
                                      "picture": {"happening": [], "pressure": [], "why_this_person": [], "removed": []}})
    store.save_step(run_id, "draft", DRAFT)
    if status == "approved":
        store.update(run_id, final_subject="s", final_email="e", decided_at=decided_at)
    return run_id


def timing_boxes(app):
    return [w.value for w in app.warning if HEADING in w.value]


def test_no_timing_warning_when_nothing_applies():
    old_news = {**BAD, "event_date": "2025-01"}
    saved("approved", company="Contoso"), saved("approved", name="Sam Lee"), saved("rejected"), saved("failed")
    run_id = saved(days=14, facts=[FACT, old_news])
    assert not timing_boxes(open_page("review.py", review_id=run_id))


def test_review_warns_about_recent_bad_news_and_blocks_nothing():
    news = [{**BAD, "id": n, "statement": f"Layoff number {n}."} for n in range(2, 7)]
    run_id = saved(facts=[FACT, *news])
    app = open_page("review.py")
    [box] = timing_boxes(app)
    assert "Recent bad news" in box and "written without using it" in box
    assert "waiting or skipping" in box and "And 2 more." in box
    assert "Layoff number 4" in box and "Layoff number 5" not in box
    assert "Happened Nov 2026" in box and "(https://news.example/cuts)" in box
    assert "Old research" not in box and "Already approved" not in box
    assert store.get(run_id)["status"] == "ready"
    button(app, "Approve").click().run()
    assert store.get(run_id)["status"] == "approved" and store.get(run_id)["note"] is None


def test_web_text_in_the_timing_warning_is_escaped():
    saved(facts=[FACT, {**BAD, "statement": "Cuts ![x](http://evil)", "url": "javascript:alert(1)"}])
    [box] = timing_boxes(open_page("review.py"))
    assert r"\!\[x\]\(http\://evil\)" in box and "](javascript" not in box


@pytest.mark.parametrize("decided_at, words", [
    ("2026-12-03T10:00:00+00:00", "approved on 3 Dec 2026, in run 1."), (None, "approved, in run 1.")])
def test_review_warns_that_an_email_was_already_approved(decided_at, words):
    saved("approved", company="Northwind Inc.", decided_at=decided_at)
    saved()
    [box] = timing_boxes(open_page("review.py"))
    assert words in box and "may look like a mistake" in box and "bad news" not in box


def test_review_says_when_the_research_is_old():
    saved(days=15, facts=[{**FACT, "event_date": "2026-09"}])
    [box] = timing_boxes(open_page("review.py"))
    assert "This research is 15 days old." in box and "start a new run" in box
    assert r"Hook date: Happened Sep 2026." in box


def test_the_timing_warning_comes_after_problems_and_the_second_check():
    run_id = saved("needs_attention", days=30)
    store.save_step(run_id, "draft", {**DRAFT, "problems": ["Too long."], "second_check": {"worried": ["broken grammar"]}})
    shown = [e.value for e in in_page_order(open_page("review.py").main) if e.type in ("error", "warning")]
    place = [next(i for i, text in enumerate(shown) if words in text) for words in ("Too long.", "Look closer", HEADING)]
    assert place == sorted(place)


def test_an_approved_email_on_the_dashboard_is_warned_about():
    run_id = saved("approved", days=20, facts=[FACT, BAD])
    [box] = timing_boxes(open_page("dashboard.py", open_run=run_id))
    assert "20 days old" in box and "layoffs" in box and "Already approved" not in box
    other = saved("approved")
    [box] = timing_boxes(open_page("dashboard.py", open_run=run_id))
    assert f"in run {other}." in box
    fresh = saved("approved", name="Sam Lee")
    assert not timing_boxes(open_page("dashboard.py", open_run=fresh))


@pytest.mark.parametrize("status", ["rejected", "failed", "needs_you", "ready"])
def test_the_dashboard_warns_only_about_approved_runs(status):
    saved("approved")
    run_id = saved(status, days=30, facts=[FACT, BAD])
    if status == "needs_you":
        store.save_step(run_id, "identify", {"status": "not_found", "message": "M", "people": [], "other_names": []})
    assert not timing_boxes(open_page("dashboard.py", open_run=run_id))


def counted_starts(monkeypatch, busy=False):
    started = []

    def start(*args):
        started.append(args)
        return None if busy else store.create(*args[:3])

    monkeypatch.setattr(runner, "start", start)
    return started


def submit(app, name="Priya Shah", company="Northwind", role="CFO", fresh=False):
    for box, value in zip(app.text_input, (name, company, role)):
        box.set_value(value)
    app.checkbox[0].set_value(fresh)
    button(app, "Start research").click().run()
    assert not app.exception, app.exception
    return app


def question(app):
    return [w.value for w in app.warning if "already" in w.value]


@pytest.mark.parametrize("fresh", [False, True])
def test_researching_someone_again_waits_for_a_yes(monkeypatch, fresh):
    saved("rejected", days=40)
    newest = saved("approved", days=2, company="Northwind Inc.")
    started = counted_starts(monkeypatch)
    app = submit(open_page("new_run.py"), " priya  shah ", role="Finance chief", fresh=fresh)
    [asked] = question(app)
    date = (datetime.now() - timedelta(days=2)).strftime("%-d %b %Y")
    assert "There are already 2 runs for priya shah at Northwind." in asked
    assert f"run {newest}, started {date}. Its status is: Approved." in asked
    app.run()  # still asked after another rerun
    assert question(app) and not started
    button(app, "Research them again").click().run()
    assert not app.exception and started == [("priya shah", "Northwind", "Finance chief", fresh)]
    assert not question(app) and app.session_state["run_id"] == 3


def test_a_new_person_starts_at_once_and_replaces_the_question(monkeypatch):
    saved("failed")
    started = counted_starts(monkeypatch)
    app = submit(open_page("new_run.py"))
    assert "There is already 1 run for" in question(app)[0] and "Its status is: Failed." in question(app)[0]
    submit(app, "Sam Lee")
    assert not question(app) and started == [("Sam Lee", "Northwind", "CFO", False)]


def test_the_same_name_at_another_company_is_not_asked_about(monkeypatch):
    saved()
    started = counted_starts(monkeypatch)
    app = submit(open_page("new_run.py"), company="Contoso")
    assert not question(app) and len(started) == 1


def test_an_incomplete_form_drops_the_question(monkeypatch):
    saved()
    started = counted_starts(monkeypatch)
    app = submit(submit(open_page("new_run.py")), role="")
    assert not question(app) and not started and "Fill in the name" in app.error[0].value


def test_researching_again_while_another_run_works_says_so(monkeypatch):
    saved()
    started = counted_starts(monkeypatch, busy=True)
    app = submit(open_page("new_run.py"))
    button(app, "Research them again").click().run()
    assert not app.exception and len(started) == 1
    assert any("Another run is in progress" in w.value for w in app.warning)
    assert question(app) and button(app, "Research them again")  # can be pressed again later
    app.run()
    assert not any("Another run is in progress" in w.value for w in app.warning)


def test_opening_the_earlier_run_shows_it_and_drops_the_question(monkeypatch):
    started = counted_starts(monkeypatch)
    app = open_app(monkeypatch)  # makes run 1, a finished run for Priya Shah
    submit(app)
    button(app, "Open the earlier run").click().run()
    assert not app.exception and app.title[0].value == "Dashboard" and app.session_state["shown_run"] == 1
    app.switch_page("views/new_run.py").run()
    assert not app.exception and not question(app) and not started


@pytest.mark.parametrize("screen", ["views/dashboard.py", "views/review.py"])
def test_the_question_is_gone_after_opening_a_run_elsewhere(monkeypatch, screen):
    counted_starts(monkeypatch)
    app = open_app(monkeypatch)
    submit(app)
    if screen == "views/dashboard.py":
        app.session_state["shown_run"] = 1
    app.switch_page(screen).run()
    app.switch_page("views/new_run.py").run()
    assert not app.exception and not question(app)


def test_old_runs_open_with_the_new_warnings():
    old = {key: value for key, value in FACT.items() if key != "published"}
    bare = {**old, "id": 2, "use": "avoid", "limited_by": ["sensitive topic"]}
    run_id = saved(days=400, facts=[{**old, "use": "background"}, bare])
    [box] = timing_boxes(open_page("review.py"))
    assert "No date" in box and "400 days old" in box
    store.update(run_id, status="approved", final_subject="s", final_email="e")
    assert timing_boxes(open_page("dashboard.py", open_run=run_id))
