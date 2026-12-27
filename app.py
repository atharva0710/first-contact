"""Start with: .venv/bin/streamlit run app.py"""

import hmac
import os
import time
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
st.set_page_config(page_title="First contact", page_icon=":material/mark_email_read:", layout="wide")


def require_password() -> None:
    """Stop here, before any page or data is shown, unless this visitor may use the app."""
    password = os.getenv("APP_PASSWORD", "")
    if not password:
        if st.get_option("server.address") in ("localhost", "127.0.0.1", "::1"):
            return
        st.error("This app is open to other computers and has no password, so it will not start. "
                 "Set the APP_PASSWORD environment variable, or set server.address to localhost.")
        st.stop()
    if st.session_state.get("signed_in"):
        return
    with st.form("sign_in"):
        entered = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Open the app", type="primary")
    if submitted:
        if hmac.compare_digest(entered.encode(), password.encode()):
            st.session_state.signed_in = True
            st.rerun()
        time.sleep(2)  # slows down guessing
        st.error("That password is not right.")
    st.stop()


require_password()
page = st.navigation(
    [
        st.Page("views/new_run.py", title="New run", icon=":material/person_search:", default=True),
        st.Page("views/review.py", title="Review", icon=":material/rate_review:"),
        st.Page("views/dashboard.py", title="Dashboard", icon=":material/table_rows:"),
    ],
    position="top",
)
if page.title != "Dashboard":
    st.session_state.pop("shown_run", None)  # the Dashboard starts with the list again
# The footer is drawn before the page runs, so it stays even when a page stops early.
body = st.container()
st.caption("Researches a prospect and drafts one email selling Zamp. A person reviews every draft, "
           "and nothing is ever sent. Case study project, not an official Zamp tool.")
with body:
    page.run()
