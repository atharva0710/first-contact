"""Pieces shared by the three screens."""

import re
import time
from datetime import datetime

import streamlit as st

from pipeline import runner, store
from pipeline.ai import CAREFUL_MODELS

STATUS = {  # label, colour, icon
    "running": ("Running", "blue", "progress_activity"),
    "needs_you": ("Needs your decision", "orange", "help"),
    "ready": ("Ready to review", "green", "mark_email_read"),
    "low_confidence": ("Low confidence", "orange", "signal_cellular_alt_1_bar"),
    "needs_attention": ("Has problems", "red", "report"),
    "approved": ("Approved", "green", "check_circle"),
    "rejected": ("Rejected", "gray", "cancel"),
    "failed": ("Failed", "red", "error"),
    "interrupted": ("Interrupted", "orange", "pause_circle"),
}
USES = {
    "hook": ("Hook", "green", "Can be mentioned in the email"),
    "background": ("Background", "orange", "Shapes the angle, never mentioned"),
    "avoid": ("Avoid", "red", "A warning for you only"),
}


def esc(text) -> str:
    """Show text from the web exactly as written, never as formatting, links or formulas."""
    return re.sub(r"([\\`*_{}\[\]()#+\-!|<>$~:])", r"\\\1", " ".join(str(text).split()))


def link(url: str | None, label: str) -> str:
    if not re.match(r"https?://", url or ""):
        return esc(label)
    safe = url.replace("(", "%28").replace(")", "%29").replace(" ", "%20").replace("<", "%3C").replace(">", "%3E")
    return f"[{esc(label)}]({safe})"


def site(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).split("/")[0]


def when(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%-d %b %Y, %H:%M")


def day(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%-d %b %Y")
    except (TypeError, ValueError):
        return iso or "no date"


def status_of(run: dict) -> str:
    return "interrupted" if runner.was_interrupted(run) else run["status"]


def badge(run: dict) -> None:
    label, colour, icon = STATUS[status_of(run)]
    st.badge(label, color=colour, icon=f":material/{icon}:")


def model_name(model: str) -> str:
    return model.replace("-", " ").title()


def backups_used(run: dict) -> list[str]:
    return [m for m in CAREFUL_MODELS[1:] if any(m in s["models"] for s in run["steps"].values())]


def show_backup_note(run: dict) -> None:
    if names := backups_used(run):
        st.info(f"{' and '.join(model_name(m) for m in names)} did part of this run because "
                f"{model_name(CAREFUL_MODELS[0])} was at its daily limit or overloaded. "
                "We haven't compared their results, so check the evidence closely.", icon=":material/swap_horiz:")


def best_hook(run: dict) -> dict | None:
    judged = run["steps"].get("judge", {}).get("output")
    return next((f for f in judged["facts"] if f["id"] == judged["best_hook"]), None) if judged else None


# --- What each step found -------------------------------------------------------------------------

def step_summary(step: str, out: dict) -> str:
    if step == "research":
        text = f"{len(out['pages'])} pages kept, {len(out['dropped'])} dropped"
        return text + (f", {len(out['failed'])} of 6 searches failed" if out["failed"] else "")
    if step == "identify":
        return out["message"]
    if step == "extract":
        return f"{len(out['facts'])} facts with checked quotes, {len(out['rejected'])} rejected"
    if step == "judge":
        hook = next((f for f in out["facts"] if f["id"] == out["best_hook"]), None)
        return f"Best hook scored {hook['score']}" if hook else "No hook was strong enough"
    tries = len(out["attempts"])
    if out["problems"]:
        left = len(out["problems"])
        return f"{left} problem{'s' if left > 1 else ''} left after {tries} drafts"
    return "Passed every check" + (" after one rewrite" if tries > 1 else "")


def show_research(out: dict) -> None:
    for name, problem in out["failed"].items():
        st.warning(f"The {name.replace('_', ' ')} search failed, so results are incomplete. {esc(problem)}")
    adverts = [p for p in out["pages"] if p.get("job")]
    if adverts:
        st.markdown("**Job adverts, checked one by one**")
        for page in adverts:
            job = page["job"]
            st.markdown(f"- {job['status'].capitalize()}: {link(page['url'], page['title'])}, {esc(job['reason'])}")
    kept, dropped = st.columns(2)
    with kept:
        st.markdown("**Kept**")
        for page in out["pages"]:
            st.markdown(f"- {link(page['url'], page['title'][:90])}")
    with dropped:
        st.markdown("**Dropped, and why**")
        for page in out["dropped"]:
            st.markdown(f"- {link(page['url'], page['title'][:90])}  \n  {esc(page['dropped'])}")


def show_identify(out: dict) -> None:
    for x in out["people"]:
        st.markdown(f"{esc(x['description'])}  \n> {esc(x['quote'])}\n\n{link(x['url'], site(x['url']))}")
    if out["other_names"]:
        st.markdown("**Also known as:** " + ", ".join(esc(n["name"]) for n in out["other_names"]))


def show_extract(out: dict) -> None:
    if out["recovered"]:
        st.markdown("**Pages brought back** after learning the company's other names")
        for title in out["recovered"]:
            st.markdown(f"- {esc(title)}")
    for fact in out["facts"]:
        st.markdown(f"- {esc(fact['statement'])} {link(fact['url'], site(fact['url']))}")
    if out["rejected"]:
        st.markdown("**Rejected by our checks**")
        for fact in out["rejected"]:
            st.markdown(f"- {esc(fact['statement'])}  \n  {esc(fact['rejected'])}")


def show_judge(out: dict) -> None:
    for column, use in zip(st.columns(3), USES):
        label, colour, meaning = USES[use]
        facts = [f for f in out["facts"] if f["use"] == use]
        with column:
            st.badge(f"{label}, {len(facts)}", color=colour)
            st.caption(meaning)
            for fact in facts:
                with st.expander(f"**{fact['score']}** {esc(fact['statement'])}"):
                    st.markdown(esc(fact["reason"]))
                    if fact["limited_by"]:
                        st.markdown("Rules applied: " + esc("; ".join(fact["limited_by"])))
                    for name, rating in fact["ratings"].items():
                        st.progress(rating / 5, f"{name.replace('_', ' ').capitalize()}, {rating} of 5")
                    st.markdown(f"> {esc(fact['quote'])}\n\n{link(fact['url'], site(fact['url']))}, {day(fact['published'])}")


def show_picture(picture: dict) -> None:
    known, guessed = st.columns(2)
    with known:
        st.markdown("**What the sources say**")
        for s in picture.get("happening", []):
            st.markdown(f"- {esc(s['text'])}")
    with guessed:
        st.markdown("**What we're guessing**")
        for s in picture.get("pressure", []) + picture.get("why_this_person", []):
            st.markdown(f"- {esc(s['text'])}")
    for s in picture.get("removed", []):
        st.caption(f"Removed, {esc(s['removed'])}: {esc(s['text'])}")


def show_draft(out: dict) -> None:
    for number, attempt in enumerate(out["attempts"], start=1):
        st.markdown(f"**Draft {number}: {esc(attempt['subject'])}**")
        st.markdown("\n\n".join(esc(p) for p in attempt["body"].split("\n\n")))
        for problem in attempt["problems"]:
            st.markdown(f"- :red[Problem:] {esc(problem)}")
        if not attempt["problems"]:
            st.markdown(":green[No problems found.]")


SHOW = {"research": show_research, "identify": show_identify, "extract": show_extract, "draft": show_draft}


def show_steps(run: dict, reveal: int | None = None) -> None:
    """The five steps with their results. reveal limits how many are shown, for a replay."""
    if reveal is None:
        show_backup_note(run)
    next_step = next((step for step in runner.STEPS if step not in run["steps"]), None)
    working = runner.active() if runner.active().get("run_id") == run["id"] else {}
    for index, (step, title) in enumerate(runner.STEPS.items()):
        saved = run["steps"].get(step)
        replaying = reveal is not None and index >= reveal
        if saved and not replaying:
            out = saved["output"]
            paused = step == "identify" and out["status"] != "confirmed"
            details = [f"{saved['seconds']:.0f}s"] if saved["seconds"] and not saved["reused"] else []
            details += [model_name(m) + (" as backup" if m in CAREFUL_MODELS[1:] else "") for m in saved["models"]]
            took = f" ({', '.join(details)})" if details else ""
            icon = ":material/help:" if paused else ":material/check:"
            with st.expander(f"**{title}**{took}: {esc(step_summary(step, out))}", icon=icon):
                if saved["reused"]:
                    st.caption("Used saved responses, so no new requests were made.")
                if step == "judge":
                    show_judge(out)
                    show_picture(out["picture"])
                else:
                    SHOW[step](out)
        elif (replaying and index == reveal) or working.get("step") == step:
            seconds = "" if replaying else f", {time.time() - working['since']:.0f}s"
            st.status(f"**{title}**: working{seconds}", state="running")
        elif run["status"] == "failed" and step == next_step:
            st.markdown(f":red[:material/error: {title}: stopped here]")
        else:
            st.markdown(f":gray[:material/radio_button_unchecked: {title}]")


# --- Decisions that pause a run -------------------------------------------------------------------

def carry_on(run_id: int) -> None:
    if not runner.resume(run_id):
        st.session_state.notice = "Another run is in progress. Try again when it finishes."
        return
    st.session_state.run_id = run_id
    st.session_state.pop("replay", None)


def choose(run_id: int, choice: dict) -> None:
    store.update(run_id, choice=choice)
    carry_on(run_id)


def follow_to_new_job(run: dict, x: dict) -> None:
    new_id = runner.start(run["name"], x["current_company"], x["current_role"] or run["role"])
    if new_id is None:
        st.session_state.notice = "Another run is in progress. Try again when it finishes."
        return
    store.update(run["id"], status="rejected", decided_at=store.now(), note=f"Followed to {x['current_company']}")
    st.session_state.run_id = new_id


def show_next_action(run: dict) -> None:
    """What the rep can do when a run has paused or stopped."""
    status, key = status_of(run), f"run{run['id']}"
    if status == "failed":
        st.error(f"Stopped: {esc(run['error'])}")
        st.button("Continue from this step", key=f"{key}retry", type="primary", on_click=carry_on, args=(run["id"],))
    elif status == "interrupted":
        st.warning("The app closed during this run. Finished steps are saved.")
        st.button("Continue run", key=f"{key}cont", type="primary", on_click=carry_on, args=(run["id"],))
    elif status == "needs_you":
        identity = run["steps"]["identify"]["output"]
        with st.container(border=True):
            st.subheader(esc(identity["message"]))
            if identity["status"] == "changed_job":
                x = next(x for x in identity["people"] if x["relation"] == "former")
                st.markdown(f"> {esc(x['quote'])}\n\n{link(x['url'], site(x['url']))}")
                if x["current_company"]:
                    st.button(f"Research them at {x['current_company']}", key=f"{key}move", type="primary",
                              on_click=follow_to_new_job, args=(run, x))
            else:
                for index, x in enumerate(identity["people"]):
                    st.markdown(f"{esc(x['description'])} {link(x['url'], site(x['url']))}")
                    st.button("This is the person", key=f"{key}p{index}", on_click=choose, args=(run["id"], {"person": index}))
                st.markdown("You can also continue without facts about the person, using company news only.")
                st.button("Use company facts only", key=f"{key}company", on_click=choose,
                          args=(run["id"], {"company_only": True}))


def show_notice() -> None:
    if notice := st.session_state.pop("notice", None):
        st.toast(notice)
