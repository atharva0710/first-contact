"""Read the draft beside its evidence, edit it, and decide."""

from functools import partial

import streamlit as st

from pipeline import runner, store
from pipeline.ai import AIError
from pipeline.draft import LENGTH, LENGTH_ON_REQUEST, Email, body_of, check, claim_for
from pipeline.edits import compare
from pipeline.judge import cautions, level, load_seller
from pipeline.second_check import look_closer
from views.components import (badge, esc, fact_date, hook_in_use, link, show_fit_warnings, show_judge,
                              show_notice, show_model_notes, show_other_hooks, show_picture, show_second_check,
                              show_timing, site, source_label)

KINDS = {"about_prospect": "About them", "guess": "Our guess", "about_seller": "About Zamp",
         "general": "General", "courtesy": "No claim"}
REASONS = ["Wrong person", "Weak hook", "Something is untrue", "Sounds generic", "Not a good fit", "Other"]
SHORTCUTS = {
    "Shorter": "Make it shorter: 35 to 55 words. Keep the question.",
    "Longer": "Make it a little longer: 90 to 120 words. Explain the points already there more fully, in plain words. "
              "Add no new benefit, result, need or fact about them or the seller.",
    "Warmer": "Make it warmer and more personal, without flattery. Keep the length about the same.",
}


def version_of(draft: dict) -> int:
    """0 for the first draft, 1 after one redraft. Each version gets its own boxes on screen."""
    return len(draft.get("earlier", []))


def requests_in(draft: dict) -> int:
    """How many times the rep asked for a change, up to this draft."""
    return sum(bool(d.get("request")) for d in [*draft.get("earlier", []), draft])


def decide(run_id: int, version: int, decision: str, note: str | None, reason: str | None = None) -> None:
    run = store.get(run_id)
    draft = run["steps"]["draft"]["output"]
    if run["status"] not in store.TO_REVIEW or runner.redrafting(run_id) or version_of(draft) != version:
        st.session_state.notice = "This draft has changed. Look again before deciding."
        return
    subject, text = st.session_state[f"subject{run_id}-{version}"], st.session_state[f"email{run_id}-{version}"]
    store.update(run_id, status=decision, decided_at=store.now(), note=note, error=None,
                 final_subject=subject, final_email=text, reject_reason=reason,
                 edits={**compare(draft["subject"], draft["email"], subject, text), "rewrites": requests_in(draft)})
    st.session_state.pop("review_id", None)
    st.session_state.decided = "Draft approved." if decision == "approved" else f"Draft rejected: {reason}."
    st.session_state.decided_id = run_id


def open_decided(run_id: int) -> None:
    st.session_state.open_run = run_id


def new_draft(run_id: int, draft: dict, hook_id: int | None, request: str | None = None) -> None:
    """Write again with another hook, or with a change to the email as it stands on screen."""
    version = version_of(draft)
    subject, text = st.session_state[f"subject{run_id}-{version}"], st.session_state[f"email{run_id}-{version}"]
    change = {"request": request, "subject": subject, "email": text} if request else None
    if not runner.redraft(run_id, hook_id, change):
        st.session_state.notice = "Another run is in progress. Try again when it finishes."
    elif (subject, text) != (draft["subject"], draft["email"]):
        st.session_state[f"kept{run_id}"] = {"version": version, "subject": subject, "text": text}


def ask_for_change(run_id: int, draft: dict, hook_id: int | None) -> None:
    if request := st.session_state[f"request{run_id}-{version_of(draft)}"].strip():
        new_draft(run_id, draft, hook_id, request)
    else:
        st.session_state.notice = "Write what should change first."


@st.fragment(run_every=1)
def wait_for_redraft(run_id: int) -> None:
    if not runner.redrafting(run_id):
        st.rerun()  # finished: show the whole screen again
    st.status("Writing and checking a new draft. The one below stays until it is ready.", state="running")


def show_earlier(run_id: int, draft: dict, facts: list[dict]) -> None:
    kept = st.session_state.get(f"kept{run_id}")
    if kept and kept["version"] < version_of(draft):
        st.info("You had unsaved edits to an earlier draft. They are kept here so you can copy them.")
        st.code(f"Subject: {kept['subject']}\n\n{kept['text']}", language=None, wrap_lines=True)
    if not draft.get("earlier"):
        return
    with st.expander(f"Earlier drafts ({version_of(draft)})"):
        for old in reversed(draft["earlier"]):
            hook = next((f for f in facts if f["id"] == old.get("hook")), None)
            st.markdown(f"**Hook:** {esc(hook['statement']) if hook else 'none'}")
            if old.get("request"):
                st.markdown(f"**You asked for:** {esc(old['request'])}")
            st.code(f"Subject: {old['subject']}\n\n{old['email']}", language=None, wrap_lines=True)
            for problem in old.get("problems", []):
                st.markdown(f"- :red[Problem:] {esc(problem)}")


def show_claim(claim: dict) -> None:
    icon = ":green[:material/check_circle:]" if claim["supported"] else ":red[:material/cancel:]"
    st.markdown(f"{icon} {esc(claim['excerpt'])}  \n:gray[{KINDS[claim['kind']]}. {esc(claim['why'])}]")


def show_claims(claims: list[dict]) -> None:
    """Claims with a problem in full. The others are one click away."""
    passed = [claim for claim in claims if claim["supported"]]
    for claim in claims:
        if not claim["supported"]:
            show_claim(claim)
    if passed:
        other = "other " if len(passed) < len(claims) else ""
        with st.expander(f"{len(passed)} {other}claim{'s' if len(passed) > 1 else ''} checked, no problem found"):
            for claim in passed:
                show_claim(claim)


def recheck(run: dict, subject: str, text: str) -> None:
    hook = hook_in_use(run)
    claim = claim_for(hook, load_seller())
    email = Email(subject=subject, body=body_of(text))
    length = LENGTH_ON_REQUEST if requests_in(run["steps"]["draft"]["output"]) else LENGTH
    with st.spinner("Checking your version"):
        try:
            problems, claims = check(email, runner.role(run), runner.prospect(run), hook, claim,
                                     run["steps"]["judge"]["output"]["facts"], length)
        except AIError as error:
            st.error(esc(error))
            return
        second = look_closer(email, runner.prospect(run), runner.role(run), hook)
    st.session_state[f"checked{run['id']}"] = {"version": version_of(run["steps"]["draft"]["output"]),
                                                "subject": subject, "text": text, "problems": problems, "claims": claims, "second_check": second}


show_notice()
if "open_run" in st.session_state:
    st.switch_page("views/dashboard.py")  # a button's callback can't change page itself
working = runner.active()  # read before the runs, so a redraft that finishes meanwhile still refreshes the screen
runs = store.every_run()
waiting = [run for run in runs if run["status"] in store.TO_REVIEW]
decided = st.session_state.pop("decided", None)
if decided or not waiting:
    st.title("Review drafts")
if decided:
    st.success(f"{decided} You can find it on the dashboard.")
    decision = "approved" if decided.startswith("Draft approved") else "rejected"
    st.button(f"Open the {decision} email", on_click=open_decided, args=(st.session_state.pop("decided_id"),))
    # Stop here, so a double click can't also decide the next draft.
    if waiting:
        st.button(f"Review the next draft ({len(waiting)} waiting)", type="primary")
        st.stop()
if not waiting:
    st.markdown("Nothing is waiting for review. Start a run, and its draft will appear here.")
    if st.button("Start a run", type="primary"):
        st.switch_page("views/new_run.py")
    st.stop()

ids = [run["id"] for run in waiting]
wanted = st.session_state.get("review_id")
# The run number keeps labels unique: Streamlit confuses options whose labels match.
names = {run["id"]: f"{run['name']}, {run['company']} (run {run['id']})" for run in waiting}
who, picker = st.columns([3, 2], vertical_alignment="bottom")
run_id = picker.selectbox(f"{len(ids)} waiting", ids, index=ids.index(wanted) if wanted in ids else 0,
                          format_func=names.get)
st.session_state.review_id = run_id
st.session_state.pop("asked", None)  # a run has been opened, so New run's question is out of date
run = next(run for run in waiting if run["id"] == run_id)
draft = run["steps"]["draft"]["output"]
judged = run["steps"]["judge"]["output"]
hook = hook_in_use(run)
in_use = draft.get("hook", judged["best_hook"])
version = version_of(draft)
busy = bool(working.get("redraft")) and working.get("run_id") == run_id

with who:
    st.title(esc(run["name"]), anchor=False)
    with st.container(horizontal=True, vertical_alignment="center"):
        state = st.empty()
        st.caption(f"{esc(run['role'])} at {esc(run['company'])}", width="content")
# Everything to know before approving goes here, above the email. It is filled in further down.
alerts = st.container()
email, evidence = st.columns([6, 5], gap="large")
with email:
    subject = st.text_input("Subject", draft["subject"], key=f"subject{run_id}-{version}", disabled=busy)
    text = st.text_area("Email", draft["email"], height="content", key=f"email{run_id}-{version}", disabled=busy)
    edited = compare(draft["subject"], draft["email"], subject, text)["changed"]
    checked = st.session_state.get(f"checked{run_id}")
    current = checked if checked and (checked["version"], checked["subject"], checked["text"]) == (version, subject, text) else None
    result = current or draft
    with state.container(width="content"):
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
    approve, again = st.columns(2)
    approve.button("Approve", type="primary", on_click=decide, args=(run_id, version, "approved", note),
                   width="stretch", disabled=busy)
    if again.button("Check my edits", disabled=busy or not edited, width="stretch"):
        recheck(run, subject, text)
        st.rerun()
    st.caption("Approving saves this version. It does not send anything.")
    with st.container(border=True):
        st.markdown("**Ask for a change.** The AI rewrites the email above, including your own edits, and checks it again.")
        with st.form(f"change{run_id}-{version}", border=False):
            st.text_input("What should change?", max_chars=500, key=f"request{run_id}-{version}", disabled=busy,
                          placeholder="Say that we met in Houston, and be more direct")
            st.form_submit_button("Rewrite", on_click=ask_for_change, args=(run_id, draft, in_use), disabled=busy)
        with st.container(horizontal=True):
            for label, request in SHORTCUTS.items():
                st.button(label, on_click=new_draft, args=(run_id, draft, in_use, request), disabled=busy)
        st.caption("The checks can miss something new, so read the result before approving. To open with a different "
                   "fact, press Use this hook further down.")
        if draft.get("request"):
            st.caption(f"You asked for: {esc(draft['request'])}")
    with st.container(border=True):
        st.markdown("**Or reject it.** One click on a reason rejects the draft.")
        with st.container(horizontal=True):  # buttons wrap to the next line, so their labels are never cut
            for number, reason in enumerate(REASONS):
                st.button(reason, on_click=decide, args=(run_id, version, "rejected", None, reason),
                          disabled=busy, key=f"reject{number}")
    show_earlier(run_id, draft, judged["facts"])

with alerts:
    if busy:
        wait_for_redraft(run_id)
    elif run["error"]:
        st.error(f"**The new draft was not written.** Your earlier draft is unchanged. {esc(run['error'])}")
    if result["problems"]:
        st.error("**Fix before using**\n" + "".join(f"\n- {esc(p)}" for p in result["problems"]))
    show_second_check(result.get("second_check"))
    show_timing(run, runs)
    show_fit_warnings(judged)
    if not hook:
        can_pick = any(level(fact) != "avoid" for fact in judged["facts"])
        advice = "You can pick a fact below, or skip this prospect." if can_pick else "Consider skipping this prospect."
        st.warning(f"**No hook was used.** This is an honest, general email. {advice}")
    elif level(hook) == "choose" and cautions(hook):
        st.warning("**Use with care.**" + "".join(f"\n- {esc(c)}" for c in cautions(hook)))
    show_model_notes(run)

with evidence:
    if hook:
        st.subheader("Why this hook")
        st.markdown(f"{esc(hook['reason'])}\n\n> {esc(hook['quote'])}\n\n{link(hook['url'], site(hook['url']))}, "
                    f"{source_label(hook, run['company'])}. Scored {hook['score']} of 100.  \n{esc(fact_date(hook))}")
    st.subheader("Claims in the email")
    if edited and not current:
        st.caption("These are for the original draft.")
    show_claims(result["claims"])

facts = judged["facts"]
switch = partial(new_draft, run_id, draft)
st.subheader("Other facts you could use" if hook else "Facts you could use")
show_other_hooks(facts, in_use, switch, busy)
never = sum(level(fact) == "avoid" for fact in facts)
with st.expander(f"All {len(facts)} facts, with scores and sources ({never} never used)"):
    show_judge(judged, run["company"], in_use, use_hook=switch, busy=busy)
with st.expander("The company picture: what the sources say, and what we're guessing"):
    show_picture(judged["picture"])
