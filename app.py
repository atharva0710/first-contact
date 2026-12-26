"""Start with: .venv/bin/streamlit run app.py"""

from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
st.set_page_config(page_title="First contact", page_icon=":material/mark_email_read:", layout="wide")

page = st.navigation(
    [
        st.Page("views/new_run.py", title="New run", icon=":material/person_search:", default=True),
        st.Page("views/review.py", title="Review", icon=":material/rate_review:"),
        st.Page("views/dashboard.py", title="Dashboard", icon=":material/table_rows:"),
    ]
)
with st.sidebar:
    st.caption(
        "Researches a prospect and drafts one email selling Zamp. A person reviews every draft, "
        "and nothing is ever sent."
    )
    st.caption("Case study project, not an official Zamp tool.")
page.run()
