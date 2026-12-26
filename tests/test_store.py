"""History made by earlier versions of the app."""

import sqlite3

from pipeline import store


def test_an_old_database_gains_the_new_columns_and_keeps_its_runs():
    db = sqlite3.connect(store.DB)
    db.executescript("""
        CREATE TABLE runs (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL, company TEXT NOT NULL,
            role TEXT NOT NULL, status TEXT NOT NULL, error TEXT, choice TEXT, final_subject TEXT,
            final_email TEXT, note TEXT, decided_at TEXT, imported_from TEXT UNIQUE);
        CREATE TABLE steps (run_id INTEGER, step TEXT, output TEXT, seconds REAL, reused INTEGER, PRIMARY KEY (run_id, step));
        INSERT INTO runs (id, created_at, name, company, role, status) VALUES (1, '2026-01-01T10:00:00+00:00', 'A', 'B', 'CFO', 'rejected');
    """)
    db.commit()
    db.close()
    run = store.get(1)
    assert run["reject_reason"] is None and run["edits"] is None
    store.update(1, reject_reason="Other", edits={"changed": False})
    assert store.get(1)["edits"] == {"changed": False} and store.every_run()[0]["reject_reason"] == "Other"


def test_importing_again_leaves_worked_on_runs_alone(tmp_path, monkeypatch):
    import json

    import import_saved
    from pipeline.research import Research

    (tmp_path / "data" / "facts").mkdir(parents=True)
    (tmp_path / "data" / "research").mkdir()
    name = "priya-20261225-101010.json"
    saved = {"prospect": {"name": "Priya Shah", "company": "Northwind", "role": "CFO"},
             "identity": {"status": "confirmed", "other_names": []}, "facts": [], "rejected": [],
             "judged": {"facts": [], "best_hook": None}, "draft": {"status": "ready", "email": "from the file"}}
    (tmp_path / "data" / "facts" / name).write_text(json.dumps(saved))
    (tmp_path / "data" / "research" / name).write_text("{}")
    monkeypatch.setattr(import_saved, "ROOT", tmp_path)
    monkeypatch.setattr(import_saved, "refilter", lambda *_: Research())
    monkeypatch.setattr(import_saved, "recover", lambda *_: [])
    import_saved.main()
    run_id = store.every_run()[0]["id"]
    redrafted = {"status": "ready", "email": "redrafted", "earlier": [saved["draft"]]}
    store.save_step(run_id, "draft", redrafted)
    import_saved.main()
    assert store.get(run_id)["steps"]["draft"]["output"] == redrafted
    store.save_step(run_id, "draft", saved["draft"])
    store.update(run_id, status="rejected", decided_at=store.now(), reject_reason="Other")
    store.save_step(run_id, "judge", {"facts": [], "best_hook": None, "mine": True})
    import_saved.main()
    run = store.get(run_id)
    assert run["status"] == "rejected" and run["steps"]["judge"]["output"]["mine"]
