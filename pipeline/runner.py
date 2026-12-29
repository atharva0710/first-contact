"""Run the steps in order, saving each one, and pause when the rep has to decide.

A run works in the background, so switching screens doesn't stop it. Only one runs at a time, because
Gemini's free tier allows few requests a minute.
"""

import logging
import os
import threading
import time
from collections.abc import Callable

from pipeline import ai, cache, store
from pipeline.ai import AIError
from pipeline.draft import Email, body_of, write
from pipeline.extract import extract
from pipeline.identify import identify
from pipeline.judge import judge
from pipeline.research import Prospect, Research, ResearchError, recover, research
from pipeline.second_check import look_closer

STEPS = {
    "research": "Research",
    "identify": "Confirm the person",
    "extract": "Extract facts",
    "judge": "Choose the hook",
    "draft": "Write and check",
}

_lock = threading.Lock()
_active: dict = {}  # {"run_id", "step", "since"} while a run is working, plus "redraft" for a new draft
INTERRUPTED = "The app closed while the new draft was being written."


def active() -> dict:
    return dict(_active)


def prospect(run: dict) -> Prospect:
    return Prospect(run["name"], run["company"], run["role"])


def person(run: dict) -> dict | None:
    """The person this run is about: the rep's choice, or the one confirmed match."""
    people = run["steps"]["identify"]["output"]["people"]
    choice = run["choice"] or {}
    if choice.get("company_only"):
        return None
    if "person" in choice:
        return people[choice["person"]]
    return next((x for x in people if x["relation"] == "current"), None)


def role(run: dict) -> str:
    found = person(run)
    return (found and found["current_role"]) or run["role"]


def redrafting(run_id: int) -> bool:
    return _active.get("redraft") is True and _active.get("run_id") == run_id


def waiting_for_rep(run: dict) -> bool:
    step = run["steps"].get("identify")
    return bool(step) and step["output"]["status"] != "confirmed" and run["choice"] is None


def do_step(step: str, run: dict) -> dict:
    p, done = prospect(run), {name: s["output"] for name, s in run["steps"].items()}
    if step == "research":
        key = os.getenv("TAVILY_API_KEY", "").strip()
        if not key:
            raise ResearchError("TAVILY_API_KEY is empty. Paste your key into the .env file and save it.")
        return vars(research(p, key))
    if step == "identify":
        # Job adverts say nothing about who the person is.
        return identify(p, [page for page in done["research"]["pages"] if not page.get("job")])
    if step == "extract":
        found = Research(**done["research"])
        recovered = recover(found, p, done["identify"]["other_names"])
        chosen = person(run) if run["choice"] else None
        facts, rejected = extract(p, found.pages, chosen["description"] if chosen else None)
        if (run["choice"] or {}).get("company_only"):
            # We don't know who the person is, so nothing about "them" can be trusted.
            rejected += [{**f, "rejected": "the person could not be confirmed"} for f in facts if f["about"] == "person"]
            facts = [f for f in facts if f["about"] != "person"]
        return {"facts": facts, "rejected": rejected, "recovered": [page["title"] for page in recovered]}
    if step == "judge":
        return judge(p, role(run), done["extract"]["facts"])
    return write_and_look(run)


def write_and_look(run: dict, hook_id: int | None = None, change: dict | None = None) -> dict:
    """Write and check the email, then add the second check's note about the finished draft."""
    judged = run["steps"]["judge"]["output"]
    draft = write(prospect(run), role(run), judged, hook_id=hook_id, change=change)
    hook = next((fact for fact in judged["facts"] if fact["id"] == draft["hook"]), None)
    email = Email(subject=draft["subject"], body=body_of(draft["email"]))
    return {**draft, "second_check": look_closer(email, prospect(run), role(run), hook)}


def record_step(run_id: int, step: str, make: Callable[[], dict]) -> str | None:
    """Do one step and save its result, time and models. If it fails, return why and save nothing."""
    _active.update(run_id=run_id, step=step, since=time.time())
    started, before = time.time(), cache.counts.copy()
    ai.start_recording_models()
    try:
        output = make()
    except (AIError, ResearchError) as error:
        return str(error)
    except Exception as error:
        logging.exception("Step %s failed in run %s", step, run_id)
        return f"Unexpected problem in this step: {type(error).__name__}"
    if skipped := ai.models_skipped():  # so the screen can say why a backup model was used
        output = {**output, "skipped_models": skipped}
    used = cache.counts - before
    reused = bool(used) and not any(name.endswith("new") for name in used)
    store.save_step(run_id, step, output, time.time() - started, reused, ai.models_used())
    return None


def work(run_id: int) -> None:
    """Do every step that isn't saved yet."""
    store.update(run_id, status="running", error=None)
    for step in STEPS:
        run = store.get(run_id)
        if waiting_for_rep(run):
            store.update(run_id, status="needs_you")
            return
        if step in run["steps"]:
            continue
        if problem := record_step(run_id, step, lambda: do_step(step, run)):
            store.update(run_id, status="failed", error=problem)
            return
    store.update(run_id, status=store.get(run_id)["steps"]["draft"]["output"]["status"])


def rewrite(run_id: int, hook_id: int | None, change: dict | None = None) -> None:
    """Do the draft step again with another hook, or with a change the rep asked for. The old draft stays unless the new one is written."""
    run = store.get(run_id)
    old = run["steps"]["draft"]["output"]

    def make() -> dict:
        new = write_and_look(run, hook_id, change)
        return {**new, "earlier": old.get("earlier", []) + [{k: v for k, v in old.items() if k != "earlier"}]}

    # The run keeps its status, so if the app closes now it is still waiting for review, with this reason.
    store.update(run_id, error=INTERRUPTED)
    if problem := record_step(run_id, "draft", make):
        store.update(run_id, error=problem)
        return
    store.update(run_id, status=store.get(run_id)["steps"]["draft"]["output"]["status"], error=None)


def _work_and_release(job: Callable, *args) -> None:
    try:
        job(*args)
    finally:
        cache.FRESH = False
        _active.clear()
        _lock.release()


def resume(run_id: int, fresh: bool = False) -> bool:
    """Start or continue a run in the background. False if another run is working."""
    if not _lock.acquire(blocking=False):
        return False
    _active.update(run_id=run_id, step=None, since=time.time())
    cache.FRESH = fresh
    threading.Thread(target=_work_and_release, args=(work, run_id), daemon=True).start()
    return True


def redraft(run_id: int, hook_id: int | None, change: dict | None = None) -> bool:
    """Write a new draft with another hook or a change the rep asked for, in the background. False if another run is working."""
    if store.get(run_id)["status"] not in store.TO_REVIEW:  # decided meanwhile, in another window
        return False
    if not _lock.acquire(blocking=False):
        return False
    _active.update(run_id=run_id, step="draft", since=time.time(), redraft=True)
    threading.Thread(target=_work_and_release, args=(rewrite, run_id, hook_id, change), daemon=True).start()
    return True


def start(name: str, company: str, role: str, fresh: bool = False) -> int | None:
    """Create a run and start it. None if another run is working."""
    if _active:
        return None
    run_id = store.create(name, company, role)
    if not resume(run_id, fresh):
        store.update(run_id, status="failed", error="Another run was in progress. Continue this one when it finishes.")
    return run_id


def was_interrupted(run: dict) -> bool:
    """Marked as running, but nothing is working on it: the app was closed or restarted."""
    return run["status"] == "running" and _active.get("run_id") != run["id"]
