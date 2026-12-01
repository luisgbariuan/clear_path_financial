"""Home: what the tool does, and which side you're on."""

from __future__ import annotations

import streamlit as st

from app.common import SESSION_LIMIT, restart_control
from clearpath.auth import read_secret

st.title("ClearPath Compliance Review", icon=":material/verified_user:")
if st.session_state.pop("restarted", False):
    st.success("The demo was restarted: the sample ads are back in the queue and the audit log is empty.",
               icon=":material/restart_alt:")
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

with st.expander("How it works", icon=":material/info:"):
    st.markdown(
        "1. **The ad is read by AI**, which lists what it promises (rates, fees, \"approved\", \"no fees\"…) "
        "with the exact words.\n"
        "2. **Rules check each promise** against the approved offer: is the rate right, does the promotion "
        "cover what the ad says, is the required disclosure next to it?\n"
        "3. **AI reads the whole ad** for anything misleading no rule covers. It must cite the offer, and the "
        "tool checks its citations; anything it can't back up is shown only as a *possible issue*.\n"
        "4. **A person decides.** Clean ads arrive *ready to approve*; the rest get a full review.")
notes = ["Shared demo: anyone with the password sees the same queue. It starts with a few sample ads.",
         f"Each person gets {SESSION_LIMIT} new AI checks per session; the sample ads are free and instant."]
if read_secret("ANTHROPIC_API_KEY") is None:
    notes.append("No AI key is configured here, so only the sample ads can be checked.")
st.caption(" ".join(notes))
with st.popover("Restart the demo", icon=":material/restart_alt:"):
    restart_control("home")
