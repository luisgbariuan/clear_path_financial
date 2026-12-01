"""ClearPath Compliance Review: entry point.

A home page explains the tool and asks which side you're on. Pages (one file
each, in app/) depend on that choice:
  Submitter: Check an ad, My submissions
  Reviewer:  Review queue, Audit log
Logic lives in clearpath/; the pages only draw.
"""

import streamlit as st

from clearpath.auth import require_password

st.set_page_config(page_title="ClearPath Compliance Review", page_icon="🛡️", layout="wide")
require_password()

st.session_state.setdefault("Submitter-name", "Demo marketer")
st.session_state.setdefault("Reviewer-name", "Demo reviewer")
role = st.session_state.get("role")
st.session_state.name = st.session_state.get(f"{role}-name", "")

home = st.Page("app/home.py", title="Home", icon="🏠", default=role is None)
pages = {
    None: [],
    "Submitter": [st.Page("app/check.py", title="Check an ad", icon="🔎", default=True),
                  st.Page("app/mine.py", title="My submissions", icon="📨")],
    "Reviewer": [st.Page("app/queue.py", title="Review queue", icon="📥", default=True),
                 st.Page("app/audit.py", title="Audit log", icon="📜")],
}[role]
page = st.navigation([home, *pages], position="top")
if target := st.session_state.pop("go_to", None):  # set by the home page buttons
    st.switch_page(target)

if role and page is not home:
    bar = st.container(horizontal=True, horizontal_alignment="right")
    with bar.popover(f"👤 {st.session_state.name} · {role.lower()}", width="content"):
        st.text_input("Your name (shown in the queue and the audit log)", key=f"{role}-name")
        st.page_link(home, label="Switch between submitter and reviewer", icon="🔁")

page.run()
