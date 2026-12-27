"""Every run, with its status and output."""

from collections import Counter
from datetime import datetime

import streamlit as st

from pipeline import runner, store
from views.components import (STATUS, badge, esc, hook_in_use, show_next_action, show_notice, show_steps, status_of, when)

GROUPS = {
    "All": None,
    "To review": set(store.TO_REVIEW),
    "Needs you": {"needs_you", "failed", "interrupted"},
    "Approved": {"approved"},
    "Rejected": {"rejected"},
}


def show_decisions(runs: list[dict]) -> None:
    """How the rep has decided so far. A run closed without a draft, to follow someone, doesn't count."""
    decided = [run for run in runs if run["status"] in ("approved", "rejected") and run["final_email"]]
    if not decided:
        return
    approved = [run["edits"] for run in decided if run["status"] == "approved"]
    reasons = Counter(run["reject_reason"] or "reason not recorded" for run in decided if run["status"] == "rejected")
    unchanged = sum(e is not None and not e["changed"] for e in approved)
    edited = sum(e is not None and e["changed"] for e in approved)
    parts = [f"{unchanged} approved unchanged", f"{edited} approved after edits"]
    if unknown := len(approved) - unchanged - edited:
        parts.append(f"{unknown} approved, edits not recorded")
    text = f"**Your decisions:** {', '.join(parts)}, {sum(reasons.values())} rejected"
    if reasons:
        text += " (" + ", ".join(f"{esc(reason)}: {count}" for reason, count in reasons.most_common()) + ")"
    st.markdown(text + ".")


def show_decision(run: dict) -> None:
    """Why it was rejected and what was edited, in words."""
    if run["status"] == "rejected":
        st.markdown(f"Reason for rejecting: {esc(run['reject_reason'] or 'not recorded')}")
    edits = run["edits"]
    if edits is None:
        st.markdown("Edits: not recorded")
    elif not edits["changed"]:
        st.markdown("Edits: none, the draft was left as written")
    else:
        st.markdown(f"Edits: {edits['words_added']} words added, {edits['words_removed']} removed")
        for label, texts in (("Added", edits["added"]), ("Removed", edits["removed"])):
            for text in texts:
                st.markdown(f"- {label}: {esc(text)}")


def replay(run_id: int) -> None:
    import time
    st.session_state.run_id, st.session_state.replay = run_id, time.time()
    st.session_state.go_to_run = True


show_notice()
if st.session_state.pop("go_to_run", False):
    st.switch_page("views/new_run.py")

runs = store.every_run()
st.title("Dashboard")
if not runs:
    st.markdown("No runs yet. Start one, and its history will appear here.")
    if st.button("Start a run", type="primary"):
        st.switch_page("views/new_run.py")
    st.stop()

opened = st.session_state.pop("open_run", None)  # set by Review's "Open the approved email" button
run = next((run for run in runs if run["id"] == opened), None)
if run:
    st.button("Back to all runs", icon=":material/arrow_back:")  # any click reruns the page without open_run
else:
    show_decisions(runs)
    counts = {name: sum(wanted is None or status_of(run) in wanted for run in runs) for name, wanted in GROUPS.items()}
    group = st.segmented_control("Show", list(GROUPS), default="All", format_func=lambda g: f"{g} ({counts[g]})",
                                 label_visibility="collapsed") or "All"
    shown = [run for run in runs if GROUPS[group] is None or status_of(run) in GROUPS[group]]
    if not shown:
        st.markdown("No runs here.")
        st.stop()

    rows = []
    for run in shown:
        hook, times = hook_in_use(run), [s["seconds"] for s in run["steps"].values() if s["seconds"] and not s["reused"]]
        rows.append({
            "Prospect": run["name"], "Company": run["company"], "Status": STATUS[status_of(run)][0],
            "Score": hook["score"] if hook else None,
            "Started": datetime.fromisoformat(run["created_at"]),
            "Time": f"{sum(times):.0f}s" if times else None,
            "Hook": hook["statement"] if hook else None,
        })
    st.caption("Tick the box at the left of a row to open that run below.")
    picked = st.dataframe(
        rows, hide_index=True, on_select="rerun", selection_mode="single-row", key=f"table{group}",
        column_config={
            "Hook": st.column_config.TextColumn(width="medium"),
            "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d", width="small"),
            "Started": st.column_config.DatetimeColumn(format="D MMM, HH:mm"),
        },
    ).selection.rows
    if not picked or picked[0] >= len(shown):
        st.stop()
    run = shown[picked[0]]
st.divider()
title, state = st.columns([3, 1], vertical_alignment="center")
title.header(esc(f"{run['name']}, {run['company']}"))
with state:
    badge(run)
source = "Imported from a command-line run, so step times weren't recorded." if run["imported_from"] else ""
st.caption(f"{esc(run['role'])}. Started {when(run['created_at'])}. {source} {esc(run['note'] or '')}")

if run["final_email"]:
    st.markdown("**Approved email**" if run["status"] == "approved" else "**Rejected email**")
    st.code(f"Subject: {run['final_subject']}\n\n{run['final_email']}", language=None, wrap_lines=True)
    show_decision(run)
if run["status"] in store.TO_REVIEW and st.button("Review the draft", type="primary"):
    st.session_state.review_id = run["id"]
    st.switch_page("views/review.py")
show_next_action(run)
if st.session_state.get("run_id") and runner.active().get("run_id") == run["id"]:
    st.switch_page("views/new_run.py")
show_steps(run)
if run["steps"] and not runner.active():
    st.button("Replay this run", icon=":material/history:", on_click=replay, args=(run["id"],))
