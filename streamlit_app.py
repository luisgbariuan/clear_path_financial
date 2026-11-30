"""Streamlit entry point. Stage 0: password gate + deployment smoke test."""

import streamlit as st

from clearpath.auth import read_secret, require_password

st.set_page_config(page_title="ClearPath Compliance Review", layout="wide")

require_password()

st.title("ClearPath Compliance Review")
st.caption("Stage 0 skeleton: the review pipeline arrives in later stages.")

st.subheader("Deployment check")
api_key_set = read_secret("ANTHROPIC_API_KEY") is not None
st.write("✅ Password gate is working (you're signed in).")
st.write(
    "✅ `ANTHROPIC_API_KEY` is configured."
    if api_key_set
    else "⚪ `ANTHROPIC_API_KEY` is not configured yet (needed from Stage 3)."
)
