"""Run history in one SQLite file. Each step is saved as soon as it finishes."""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DB = Path(os.getenv("RUNS_DB") or Path(__file__).parent.parent / "data" / "runs.db")

# Run statuses:
#   running          a step is in progress
#   needs_you        paused: the rep has to decide who the person is
#   ready, low_confidence, needs_attention   a draft is waiting for review
#   approved, rejected                       the rep has decided
#   failed           a step failed; it can continue from there
TO_REVIEW = ("ready", "low_confidence", "needs_attention")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, name TEXT NOT NULL, company TEXT NOT NULL,
    role TEXT NOT NULL, status TEXT NOT NULL, error TEXT, choice TEXT, final_subject TEXT,
    final_email TEXT, note TEXT, decided_at TEXT, imported_from TEXT UNIQUE, reject_reason TEXT, edits TEXT
);
CREATE TABLE IF NOT EXISTS steps (
    run_id INTEGER NOT NULL REFERENCES runs(id), step TEXT NOT NULL, output TEXT NOT NULL,
    seconds REAL, reused INTEGER NOT NULL DEFAULT 0, models TEXT,
    PRIMARY KEY (run_id, step)
);
"""


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@contextmanager
def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.executescript(SCHEMA)
        if "models" not in {column["name"] for column in db.execute("PRAGMA table_info(steps)")}:
            db.execute("ALTER TABLE steps ADD COLUMN models TEXT")  # history made before models were recorded
        columns = {column["name"] for column in db.execute("PRAGMA table_info(runs)")}
        for column in ("reject_reason", "edits"):  # history made before decisions were analysed
            if column not in columns:
                db.execute(f"ALTER TABLE runs ADD COLUMN {column} TEXT")
        with db:
            yield db
    finally:
        db.close()


def create(name: str, company: str, role: str, status: str = "running", created_at: str | None = None,
           imported_from: str | None = None) -> int:
    with connect() as db:
        return db.execute(
            "INSERT INTO runs (created_at, name, company, role, status, imported_from) VALUES (?,?,?,?,?,?)",
            (created_at or now(), name, company, role, status, imported_from),
        ).lastrowid


def update(run_id: int, **fields) -> None:
    allowed = {"status", "error", "choice", "final_subject", "final_email", "note", "decided_at",
               "reject_reason", "edits"}
    assert set(fields) <= allowed, fields
    for name in ("choice", "edits"):
        if fields.get(name) is not None:
            fields[name] = json.dumps(fields[name])
    with connect() as db:
        db.execute(f"UPDATE runs SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), run_id))


def save_step(run_id: int, step: str, output: dict, seconds: float | None = None, reused: bool = False,
              models: list[str] | None = None) -> None:
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO steps (run_id, step, output, seconds, reused, models) VALUES (?,?,?,?,?,?)",
                   (run_id, step, json.dumps(output, ensure_ascii=False), seconds, int(reused), json.dumps(models or [])))


def get(run_id: int) -> dict | None:
    with connect() as db:
        row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            return None
        steps = db.execute("SELECT * FROM steps WHERE run_id=?", (run_id,)).fetchall()
    return {
        **dict(row),
        "choice": json.loads(row["choice"]) if row["choice"] else None,
        "edits": json.loads(row["edits"]) if row["edits"] else None,
        "steps": {s["step"]: {"output": json.loads(s["output"]), "seconds": s["seconds"], "reused": bool(s["reused"]),
                               "models": json.loads(s["models"] or "[]")}
                  for s in steps},
    }


def every_run() -> list[dict]:
    """All runs, newest first."""
    with connect() as db:
        ids = [row["id"] for row in db.execute("SELECT id FROM runs ORDER BY created_at DESC, id DESC")]
    return [get(run_id) for run_id in ids]
