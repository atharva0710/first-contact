"""Start a run and watch each step."""

import time

import streamlit as st

from pipeline import clock, runner, store
from pipeline.ai import FAST_MODELS, careful_models, prototype_mode
from pipeline.timing import same_prospect
from views.components import (STATUS, badge, day, esc, show_next_action, model_name, show_notice, show_steps, status_of,
                              when)

REPLAY_SECONDS = 1.5  # per step
TAVILY_CREDITS = 7  # for a new prospect: 6 searches, and about 1 to read the best pages in full


def begin(name: str, company: str, role: str, fresh: bool) -> None:
    run_id = runner.start(name, company, role, fresh)
    if run_id is None:
        st.session_state.busy = True  # said below; a pending question stays, so the rep can press again
        return
    st.session_state.run_id = run_id
    st.session_state.pop("replay", None)
    st.session_state.pop("asked", None)


def open_earlier(run_id: int) -> None:
    st.session_state.pop("asked", None)
    st.session_state.open_run = run_id


show_notice()
if "open_run" in st.session_state:
    st.switch_page("views/dashboard.py")  # a button's callback can't change page itself
st.title("Who are you writing to?")
if clock.is_fixed():
    st.info(f"Test mode: today is fixed at {day(clock.today().isoformat())}, and saved responses are reused "
            "however old they are.", icon=":material/event_busy:")
if prototype_mode():
    st.warning(f"**Prototype mode is on.** {model_name(FAST_MODELS[0])} does every step, so you can try more prospects a "
               "day. It makes more mistakes about who the person is and which fact is best. Turn it off for real drafts.",
               icon=":material/science:")

with st.form("prospect", border=False):
    name, company, role = st.columns(3)
    name = name.text_input("Name", max_chars=80, placeholder="Calven Swinea")
    company = company.text_input("Company", max_chars=80, placeholder="Lakeland Fire + Safety")
    role = role.text_input("Role", max_chars=80, placeholder="CFO")
    fresh = st.checkbox("Ignore saved responses", help=f"Asks every service again. Uses about {TAVILY_CREDITS} Tavily credits "
                        "(searching and reading pages) and 3 careful Gemini requests, plus 2 to 4 to write and check, and 1 quick second check. "
                        "A request that times out also counts, and is then tried again or sent to another model. "
                        f"{model_name(careful_models()[0])}, used first, allows {500 if prototype_mode() else 20} a day.")
    submitted = st.form_submit_button("Start research", type="primary", width=240)

if submitted:
    st.session_state.pop("asked", None)  # whatever was asked before, this replaces it
    name, company, role = (" ".join(x.split()) for x in (name, company, role))
    if not all(len(x) >= 2 for x in (name, company, role)):
        st.error("Fill in the name, company and role. All three help find the right person.")
    elif same_prospect(store.every_run(), name, company):
        st.session_state.asked = (name, company, role, fresh)  # ask before anything is requested
    else:
        begin(name, company, role, fresh)

if asked := st.session_state.get("asked"):
    earlier = same_prospect(store.every_run(), asked[0], asked[1])
    newest = earlier[0]
    count = "is already 1 run" if len(earlier) == 1 else f"are already {len(earlier)} runs"
    st.warning(f"**There {count} for {esc(asked[0])} at {esc(asked[1])}.** The newest is run {newest['id']}, "
               f"started {day(newest['created_at'])}. Its status is: {STATUS[status_of(newest)][0]}. "
               "Nothing new has been requested yet.", icon=":material/content_copy:")
    with st.container(horizontal=True):
        st.button("Open the earlier run", on_click=open_earlier, args=(newest["id"],), type="primary")
        st.button("Research them again", on_click=begin, args=asked)
if st.session_state.pop("busy", False):
    st.warning("Another run is in progress. Start this one when it finishes.")

run_id = st.session_state.get("run_id") or runner.active().get("run_id")
if run_id is None:
    st.markdown(
        "**What happens next**\n\n"
        "1. Search public pages about them and the company.\n"
        "2. Check it is the right person.\n"
        "3. Pull out facts, each with a quote from its source.\n"
        "4. Pick the one fact most worth mentioning.\n"
        "5. Write a short email and check every claim.\n\n"
        "Then you review it. A new prospect usually takes two to eight minutes, depending on how quickly "
        "Gemini answers."
    )
    st.stop()

replay = st.session_state.get("replay")
is_live = runner.active().get("run_id") == run_id


@st.fragment(run_every=1 if is_live or replay else None)
def progress() -> None:
    now_live = runner.active().get("run_id") == run_id
    if now_live != is_live or st.session_state.get("run_id", run_id) != run_id:
        st.rerun()  # it started, finished or was replaced: redraw the whole screen
    run = store.get(run_id)
    if run is None:
        return
    st.divider()
    title, state = st.columns([3, 1], vertical_alignment="center")
    title.header(esc(f"{run['name']}, {run['company']}"))
    reveal = None
    if replay:
        reveal = int((time.time() - replay) / REPLAY_SECONDS)
        if reveal > len(run["steps"]):
            st.session_state.pop("replay", None)
            st.rerun()
        state.badge("Replay", color="gray", icon=":material/history:")
        st.info(f"This is a replay of a saved run from {when(run['created_at'])}. Nothing is being requested now.")
    else:
        with state:
            badge(run)
    show_steps(run, reveal)
    if replay:
        return
    if run["status"] in store.TO_REVIEW:
        if st.button("Review the draft", type="primary", key="to_review"):
            st.session_state.review_id = run_id
            st.switch_page("views/review.py")
    elif not is_live:
        show_next_action(run)


progress()
