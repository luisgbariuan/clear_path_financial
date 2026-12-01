"""Home: what the tool is for, which side you're on, and how to use it."""

from __future__ import annotations

import streamlit as st

from app.common import start_over_control
from clearpath.auth import read_secret

st.title("ClearPath Compliance Review", icon=":material/verified_user:")
if st.session_state.pop("started_over", False):
    st.success("Everything was cleared: no submissions, an empty audit log, no drafts.", icon=":material/restart_alt:")
if read_secret("ANTHROPIC_API_KEY") is None:
    st.warning("AI checking isn't set up here (no API key), so new ads can't be checked.", icon=":material/key_off:")
st.markdown(
    "Checks marketing ads for ClearPath's cards, loans, and mortgages **before** they go live: it compares "
    "every claim with the approved offer and the advertising rules, explains each problem, and suggests a fix. "
    "Marketers check and submit ads; the compliance team reviews them in one shared queue. "
    "**A person makes every decision.**")

c1, c2 = st.columns(2, gap="medium")
with c1.container(border=True, key="card-home-submitter"):
    st.subheader("I'm submitting an ad", icon=":material/edit_square:", anchor=False)
    st.markdown("Marketing team or affiliate partner. Check your ad, fix what's flagged, and send it to compliance.")
    if st.button("Start as a submitter", type="primary", key="go-submitter", use_container_width=True):
        st.session_state.role, st.session_state.go_to = "Submitter", "app/check.py"
        st.rerun()
with c2.container(border=True, key="card-home-reviewer"):
    st.subheader("I'm reviewing ads", icon=":material/verified_user:", anchor=False)
    st.markdown("Compliance team. Work through the queue, approve ads, or send them back with a clear message.")
    if st.button("Start as a reviewer", type="primary", key="go-reviewer", use_container_width=True):
        st.session_state.role, st.session_state.go_to = "Reviewer", "app/queue.py"
        st.rerun()

with st.expander("How to use it", icon=":material/help:", expanded=True):
    left, right = st.columns(2, gap="medium")
    left.markdown(
        "**Submitting ads**\n"
        "1. Press **Start as a submitter**.\n"
        "2. Upload your ads, one file or many at once, or paste the copy. Say which offer they are for.\n"
        "3. Press **Check** to see what's wrong with each ad, the exact words, and a suggested fix. "
        "Or press **Check and submit** to send them to compliance in one step.\n"
        "4. Fix what's flagged, by editing the ad or with **Fix it for me**, then press **Submit**.\n"
        "5. Follow your ads under **My submissions**. If compliance asks for changes, revise and resubmit there.")
    right.markdown(
        "**Reviewing ads**\n"
        "1. Press **Start as a reviewer**. The queue shows what's waiting.\n"
        "2. **Ready to approve** holds the ads where nothing was found. Read the preview and approve in one click.\n"
        "3. **Needs full review** holds the rest. Open an ad: each result is numbered, and the same number "
        "marks its words in the ad.\n"
        "4. Dismiss anything that isn't a problem, with a reason. Then **Approve**, or **Request changes** with "
        "the message already written for you.\n"
        "5. Every decision is kept in the **Audit log**.")

with st.popover("Start over", icon=":material/restart_alt:"):
    start_over_control("home")
