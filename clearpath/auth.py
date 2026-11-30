"""Shared-password gate for the public demo.

The app is deployed at a public URL and makes paid LLM calls, so every page
sits behind one shared password stored in Streamlit secrets (never in git).
"""

from __future__ import annotations

import hmac

import streamlit as st

PASSWORD_SECRET = "APP_PASSWORD"
_SESSION_KEY = "authenticated"


def check_password(candidate: str, expected: str | None) -> bool:
    """Return True only if `candidate` matches a configured, non-empty password.

    Uses a constant-time comparison so response timing doesn't leak how much
    of the password was right.
    """
    if not expected:
        return False  # fail closed when no password is configured
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def read_secret(name: str) -> str | None:
    """Read a secret, returning None if secrets aren't configured at all."""
    try:
        value = st.secrets.get(name)
    except Exception:  # no secrets.toml locally / no secrets set in the cloud
        return None
    return str(value) if value else None


def require_password() -> None:
    """Render the login form and stop the script until the user is authenticated."""
    if st.session_state.get(_SESSION_KEY):
        return

    expected = read_secret(PASSWORD_SECRET)
    if expected is None:
        st.error(
            "This app has no password configured, so it stays locked. "
            f"Set `{PASSWORD_SECRET}` in the app's secrets."
        )
        st.stop()

    st.title("ClearPath Compliance Review")
    with st.form("login"):
        candidate = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")

    if submitted:
        if check_password(candidate, expected):
            st.session_state[_SESSION_KEY] = True
            st.rerun()
        st.error("Incorrect password.")
    st.stop()
