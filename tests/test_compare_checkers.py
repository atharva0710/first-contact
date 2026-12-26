"""The experiment's own logic, with fake answers. Nothing is sent."""

import json

import pytest

import compare_checkers as c
from pipeline import store
from pipeline.second_check import QUESTIONS


def row(labels, **answers):
    return {"labels": labels, "second": [{"answers": {**dict.fromkeys(QUESTIONS, 0.0), **answers}}]}


def test_the_cut_off_catches_most_within_the_false_alarm_limit():
    good = [row([], unsupported=x) for x in (0.7, 0.42, 0.1)]
    bad = [row(["broken_grammar"], broken_grammar=x) for x in (0.9, 0.62, 0.3)]
    assert c.choose_cut_off(good + bad) == 0.6  # 0.3 would need two false alarms; 0.6 beats 0.45 as the higher of a tie


def test_a_catch_needs_the_right_reason():
    assert c.right_reason(["broken_grammar"], ["broken_grammar", "sounds_new"])
    assert c.right_reason(["unsupported"], ["guess_as_fact"]) and c.right_reason(["guess_as_fact"], ["unsupported"])
    assert not c.right_reason(["sounds_new"], ["broken_grammar"]) and not c.right_reason(["unsupported"], [])


def test_the_test_set_is_split_by_prospect_and_labelled():
    cases = json.loads(c.EMAILS.read_text())
    ids = {case["id"]: case for case in cases}
    assert len(ids) == len(cases) == 51
    assert {x["run"] for x in cases if x["half"] == "cut_off"}.isdisjoint(x["run"] for x in cases if x["half"] == "final")
    for case in cases:
        assert set(case["labels"]) <= set(QUESTIONS)
        if case["kind"] == "planted":
            original = ids[case["copy_of"]]
            assert original["half"] == case["half"] and not original["labels"] and len(case["labels"]) == 1
            assert original["body"] != case["body"]
    for half in ("cut_off", "final"):
        planted = [x["labels"][0] for x in cases if x["half"] == half and x["kind"] == "planted"]
        assert sorted(planted) == sorted([*QUESTIONS] * 2)
        assert sum(x["half"] == half and not x["labels"] for x in cases) == 10
    assert set(c.ASK_TWICE) <= {x["id"] for x in cases if x["half"] == "final"}


@pytest.fixture
def small_set(tmp_path, monkeypatch):
    fact = {"id": 1, "use": "hook", "statement": "Northwind bought 2 bakeries.", "quote": "bought 2 bakeries", "claim": "It works.",
            "published": "2026-11-20", "event_date": "2026-11-03", "category": "acquisition", "about": "company"}
    run_id = store.create("Priya Shah", "Northwind", "CFO", status="ready")
    store.save_step(run_id, "identify", {"status": "confirmed", "people": []})
    store.save_step(run_id, "judge", {"facts": [fact]})
    ids = (("cut_off", "a", []), ("cut_off", "b", ["sounds_new"]), ("final", "c", []), ("final", "d", ["sounds_new"]))
    (tmp_path / "emails.json").write_text(json.dumps([
        {"id": id, "half": half, "run": run_id, "hook": 1, "today": "2026-12-26", "labels": labels, "subject": id, "body": id}
        for half, id, labels in ids]))
    monkeypatch.setattr(c, "EMAILS", tmp_path / "emails.json")
    monkeypatch.setattr(c, "OUTPUT", tmp_path / "out")
    monkeypatch.setattr(c, "ASK_TWICE", ("d",))
    monkeypatch.setattr(c, "load_dotenv", lambda path: None)
    asked = {"second": [], "current": []}

    def second(email, p, role, hook):
        asked["second"].append(email.subject)
        return {"answers": {**dict.fromkeys(QUESTIONS, 0.0), "sounds_new": 0.8 if email.subject in "bd" else 0.1}}

    def current(email, *rest):
        asked["current"].append(email.subject)
        return [], []

    monkeypatch.setattr(c, "second_check", second)
    monkeypatch.setattr(c, "check", current)
    return asked


def test_the_whole_experiment_in_order(small_set, capsys):
    before = store.DB, store.DB.read_bytes()
    with pytest.raises(SystemExit):
        c.main(["final", "--yes"])
    c.main(["cut_off", "--yes"])
    assert "Chosen cut-off: 0.8" in capsys.readouterr().out and small_set["current"] == []
    c.main(["final", "--yes"])
    out = capsys.readouterr().out
    assert "ONLY Decisions flagged: 1" in out and "right reason" in out and "False alarms Decisions ADDED: 0" in out
    assert small_set == {"second": ["a", "b", "c", "d", "d"], "current": ["c", "d"]}
    c.main(["final", "--yes"])
    assert len(small_set["second"]) == 5  # saved, so nothing was asked again
    with pytest.raises(SystemExit):  # the cut-off can't be changed after the final half was seen
        c.main(["cut_off", "--yes"])
    assert (store.DB, store.DB.read_bytes()) == before


def test_a_failure_stops_the_cut_off_and_only_it_is_asked_again(small_set, monkeypatch, capsys):
    working = c.second_check
    monkeypatch.setattr(c, "second_check", lambda email, *x: {"failed": "too slow"} if email.subject == "b" else working(email, *x))
    c.main(["cut_off", "--yes"])
    assert "b: too slow" in capsys.readouterr().out and not (c.OUTPUT / "chosen_cut_off.txt").exists()
    monkeypatch.setattr(c, "second_check", working)
    monkeypatch.setattr("builtins.input", lambda _: "")
    c.main(["cut_off"])
    assert "To send: 1 Decisions" in capsys.readouterr().out and small_set["second"] == ["a"]  # still asks first
    c.main(["cut_off", "--yes"])
    assert small_set["second"] == ["a", "b"] and (c.OUTPUT / "chosen_cut_off.txt").read_text() == "0.8"


def test_nothing_is_sent_without_a_yes(small_set, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "")
    c.main(["cut_off"])
    assert small_set["second"] == []
