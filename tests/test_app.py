"""End-to-end tests of the password gate using Streamlit's headless AppTest."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "streamlit_app.py")


def _app(password: str = "s3cret") -> AppTest:
    # Always set the secret explicitly so a developer's local
    # .streamlit/secrets.toml can't change the outcome. Empty = not configured.
    at = AppTest.from_file(APP)
    at.secrets["APP_PASSWORD"] = password
    return at.run()


def _page_text(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def test_locked_when_no_password_configured():
    at = _app(password="")
    assert "no password configured" in at.error[0].value
    assert "Deployment check" not in [h.value for h in at.subheader]


def test_wrong_password_is_rejected():
    at = _app()
    at.text_input[0].input("guess")
    at.button[0].click().run()
    assert at.error[0].value == "Incorrect password."
    assert "Deployment check" not in [h.value for h in at.subheader]


def test_correct_password_unlocks_app():
    at = _app()
    at.text_input[0].input("s3cret")
    at.button[0].click().run()
    assert not at.error
    assert "Deployment check" in [h.value for h in at.subheader]
    assert "Password gate is working" in _page_text(at)
