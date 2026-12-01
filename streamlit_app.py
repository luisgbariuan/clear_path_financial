"""ClearPath Compliance Review: entry point.

A home page explains the tool and asks which side you're on. Pages (one file
each, in app/) depend on that choice:
  Submitter: Check an ad, My submissions
  Reviewer:  Review queue, Audit log
Logic lives in clearpath/; the pages only draw.
"""

import streamlit as st

from app.common import chrome
from clearpath.auth import require_password

st.set_page_config(page_title="ClearPath Compliance Review", page_icon=":material/verified_user:", layout="wide")
chrome()
require_password()

st.session_state.setdefault("Submitter-name", "Marketing team")
st.session_state.setdefault("Reviewer-name", "Compliance team")
role = st.session_state.get("role")
st.session_state.name = st.session_state.get(f"{role}-name", "")

home = st.Page("app/home.py", title="Home", icon=":material/home:", default=role is None)
pages = {
    None: [],
    "Submitter": [st.Page("app/check.py", title="Check an ad", icon=":material/fact_check:", default=True),
                  st.Page("app/mine.py", title="My submissions", icon=":material/outbox:")],
    "Reviewer": [st.Page("app/queue.py", title="Review queue", icon=":material/inbox:", default=True),
                 st.Page("app/audit.py", title="Audit log", icon=":material/history:")],
}[role]
page = st.navigation([home, *pages], position="top")
if target := st.session_state.pop("go_to", None):  # set by the home page buttons
    st.switch_page(target)

page.run()
