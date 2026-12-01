"""ClearPath Compliance Review: entry point.

Pages (one file each, in app/) depend on the role picked in the sidebar:
  Submitter: Check an ad, My submissions
  Reviewer:  Review queue, Audit log
Logic lives in clearpath/; the pages only draw.
"""

import streamlit as st

from clearpath.auth import read_secret, require_password

st.set_page_config(page_title="ClearPath Compliance Review", page_icon="🛡️", layout="wide")
require_password()

from app.common import SESSION_LIMIT  # noqa: E402  (after the password gate)

st.session_state.setdefault("submitter-name", "Demo marketer")
st.session_state.setdefault("reviewer-name", "Demo reviewer")
with st.sidebar:
    st.markdown("### 🛡️ ClearPath Compliance Review")
    role = st.radio("I am…", ["Submitter", "Reviewer"], key="role",
                    captions=["Marketing or an affiliate partner", "The compliance team"])
    name_key = "submitter-name" if role == "Submitter" else "reviewer-name"
    st.text_input("Your name", key=name_key, help="Shown in the queue and the audit log.")
    st.session_state.name = st.session_state[name_key]

pages = {
    "Submitter": [st.Page("app/check.py", title="Check an ad", icon="🔎", default=True),
                  st.Page("app/mine.py", title="My submissions", icon="📨")],
    "Reviewer": [st.Page("app/queue.py", title="Review queue", icon="📥", default=True),
                 st.Page("app/audit.py", title="Audit log", icon="📜")],
}[role]
page = st.navigation(pages)

with st.sidebar:
    st.divider()
    if read_secret("ANTHROPIC_API_KEY") is None:
        st.caption("⚪ No model API key is configured: only cached results (the samples) are available.")
    st.caption(f"Shared demo: anyone with the password sees the same queue. Everything resets when the app "
               f"restarts. Live checks this session: {st.session_state.get('live_reviews', 0)} of {SESSION_LIMIT}.")

page.run()
