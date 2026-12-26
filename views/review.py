"""Read the draft beside its evidence, edit it, and decide."""

import streamlit as st

from pipeline import runner, store
from pipeline.ai import AIError
from pipeline.draft import Email, check
from pipeline.judge import load_seller
from views.components import (badge, best_hook, day, esc, link, show_backup_note, show_judge, show_notice, show_picture, site, when)

KINDS = {"about_prospect": "About them", "guess": "Our guess", "about_seller": "About Zamp",
         "general": "General", "courtesy": "No claim"}


def decide(run_id: int, decision: str, note: str | None) -> None:
    store.update(run_id, status=decision, decided_at=store.now(), note=note,
                 final_subject=st.session_state[f"subject{run_id}"], final_email=st.session_state[f"email{run_id}"])
    st.session_state.pop("review_id", None)
    st.session_state.notice = "Draft approved. Find it on the dashboard." if decision == "approved" else "Draft rejected."


def recheck(run: dict, subject: str, text: str) -> None:
    hook = best_hook(run)
    claim = hook["claim"] if hook else load_seller()["claims"][0]
    body = "\n\n".join(p for p in text.split("\n\n") if not p.startswith(("Hi ", "Best,")))
    with st.spinner("Checking your version"):
        try:
            problems, claims = check(Email(subject=subject, body=body), runner.role(run), runner.prospect(run),
                                     hook, claim, run["steps"]["judge"]["output"]["facts"])
        except AIError as error:
            st.error(esc(error))
            return
    st.session_state[f"checked{run['id']}"] = {"subject": subject, "text": text, "problems": problems, "claims": claims}


show_notice()
waiting = [run for run in store.every_run() if run["status"] in store.TO_REVIEW]
st.title("Review drafts")
if not waiting:
    st.markdown("Nothing is waiting for review. Start a run, and its draft will appear here.")
    if st.button("Start a run", type="primary"):
        st.switch_page("views/new_run.py")
    st.stop()

ids = [run["id"] for run in waiting]
wanted = st.session_state.get("review_id")
# The run number keeps labels unique: Streamlit confuses options whose labels match.
names = {run["id"]: f"{run['name']}, {run['company']} (run {run['id']}, {when(run['created_at'])})" for run in waiting}
run_id = st.selectbox(f"{len(ids)} waiting", ids, index=ids.index(wanted) if wanted in ids else 0, format_func=names.get)
st.session_state.review_id = run_id
run = next(run for run in waiting if run["id"] == run_id)
draft = run["steps"]["draft"]["output"]
hook = best_hook(run)

show_backup_note(run)
email, evidence = st.columns([6, 5], gap="large")
with email:
    state = st.empty()
    subject = st.text_input("Subject", draft["subject"], key=f"subject{run_id}")
    text = st.text_area("Email", draft["email"], height=400, key=f"email{run_id}")
    edited = (subject, text) != (draft["subject"], draft["email"])
    checked = st.session_state.get(f"checked{run_id}")
    current = checked if checked and (checked["subject"], checked["text"]) == (subject, text) else None
    result = current or draft
    with state:
        if edited and not current:
            st.badge("Edited, not checked", color="orange", icon=":material/edit:")
        elif current:
            badge({**run, "status": "needs_attention" if result["problems"] else "ready"})
        else:
            badge(run)
    # Keep a record if someone approves a version that has problems or wasn't checked.
    count, note = len(result["problems"]), None
    if edited and not current:
        note = "Approved after an edit that was not checked."
    elif count:
        note = f"Approved with {count} known problem{'s' if count > 1 else ''}."
    if edited and not current:
        st.warning("You've changed the draft, so the evidence beside it may not match. Check your version before approving.")
    approve, reject, again = st.columns(3)
    approve.button("Approve", type="primary", on_click=decide, args=(run_id, "approved", note), width="stretch")
    reject.button("Reject", on_click=decide, args=(run_id, "rejected", None), width="stretch")
    if again.button("Check my edits", disabled=not edited, width="stretch"):
        recheck(run, subject, text)
        st.rerun()
    st.caption("Approving saves this version. It does not send anything.")

with evidence:
    if result["problems"]:
        st.error("**Fix before using**\n" + "".join(f"\n- {esc(p)}" for p in result["problems"]))
    elif run["status"] == "low_confidence":
        st.warning("**No strong hook was found.** This is an honest, general email. Consider skipping this prospect.")
    if hook:
        st.subheader("Why this hook")
        st.markdown(f"{esc(hook['reason'])}\n\n> {esc(hook['quote'])}\n\n{link(hook['url'], site(hook['url']))}, {day(hook['published'])}. Scored {hook['score']} of 100.")
    st.subheader("Every claim in the email")
    if edited and not current:
        st.caption("These are for the original draft.")
    for claim in result["claims"]:
        icon = ":green[:material/check_circle:]" if claim["supported"] else ":red[:material/cancel:]"
        st.markdown(f"{icon} {esc(claim['excerpt'])}  \n:gray[{KINDS[claim['kind']]}. {esc(claim['why'])}]")

st.divider()
st.header("What we know, and how it may be used")
show_judge(run["steps"]["judge"]["output"])
st.header("The company picture")
show_picture(run["steps"]["judge"]["output"]["picture"])
