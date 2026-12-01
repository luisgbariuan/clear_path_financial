"""End-to-end tests of the review screen using Streamlit's headless AppTest.

No API key is set, so every model answer comes from recordings/ (the same
cache-first path the deployed app uses for samples). A request with no
recording fails like a provider outage would: the review is incomplete.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "streamlit_app.py")
EDIT_1 = "Pay 0% intro APR on new purchases for 12 months."
EDIT_2 = EDIT_1 + " After that, a 19.99%–27.99% variable purchase APR applies."


@pytest.fixture(autouse=True)
def _no_live_model(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def _app(password: str = "s3cret") -> AppTest:
    # Always set the secrets explicitly so a developer's local
    # .streamlit/secrets.toml can't change the outcome. Empty = not configured.
    at = AppTest.from_file(APP, default_timeout=30)
    at.secrets["APP_PASSWORD"] = password
    at.secrets["ANTHROPIC_API_KEY"] = ""
    return at.run()


def _unlocked() -> AppTest:
    at = _app()
    at.text_input[0].input("s3cret")
    at.button[0].click().run()
    assert not at.exception, at.exception
    return at


def _review_screen_shown(at: AppTest) -> bool:
    return any(b.key == "open_sample" for b in at.button)


def _markdown(at: AppTest) -> str:
    return "\n".join(m.value for m in at.markdown)


def _button(at: AppTest, key: str):
    return next(b for b in at.button if b.key == key)


def _open_sample(at: AppTest, label: str) -> AppTest:
    at.selectbox(key="sample_choice").select(label)
    _button(at, "open_sample").click().run()
    assert not at.exception, at.exception
    return at


# -- password gate --------------------------------------------------------------------------


def test_locked_when_no_password_configured():
    at = _app(password="")
    assert "no password configured" in at.error[0].value
    assert not _review_screen_shown(at)


def test_wrong_password_is_rejected():
    at = _app()
    at.text_input[0].input("guess")
    at.button[0].click().run()
    assert at.error[0].value == "Incorrect password."
    assert not _review_screen_shown(at)


def test_correct_password_unlocks_the_review_screen():
    at = _unlocked()
    assert _review_screen_shown(at)
    assert any("only cached results" in c.value for c in at.sidebar.caption)


# -- the brief's demo sequence ----------------------------------------------------------------


def test_brief_card_sequence_edit_and_re_review():
    at = _open_sample(_unlocked(), "Brief demo: affiliate card headline (pre-sectioned)")
    text = _markdown(at)
    assert "Findings (2)" in text and "cached result" in " ".join(c.value for c in at.caption)

    # Revision 2: only new purchases -> the scope finding clears
    at.text_area(key="card-demo-r1-headline-text").input(EDIT_1)
    _button(at, "card-demo-r1-rereview").click().run()
    assert "Findings (1)" in _markdown(at)
    assert at.success[0].value.startswith("Since revision 1: 1 cleared, 1 still open, 0 new")

    # Revision 3: follow-on APR in the same paragraph -> nothing left
    at.text_area(key="card-demo-r2-headline-text").input(EDIT_2)
    _button(at, "card-demo-r2-rereview").click().run()
    assert "Findings (0)" in _markdown(at)
    assert at.success[0].value.startswith("Since revision 2: 1 cleared, 0 still open, 0 new")
    assert "No changes requested" in at.code[0].value


def test_changing_the_campaign_date_checks_the_next_offer_version():
    at = _open_sample(_unlocked(), "Brief demo: affiliate card headline (pre-sectioned)")
    at.date_input(key="card-demo-r1-date").set_value("2027-02-01")
    _button(at, "card-demo-r1-rereview").click().run()
    captions = " ".join(c.value for c in at.caption)
    assert "checked against CARD-MAIN v2" in captions
    # the transfer scope finding clears; the AI notices the 60-day eligibility condition
    assert "AI judgment · evidence verified" in _markdown(at)


def test_ai_points_on_a_rule_finding_s_words_are_shown_and_can_join_the_request():
    """Offer v2 step: the AI's 3% transfer-fee point overlaps the follow-on finding's words."""
    at = _open_sample(_unlocked(), "Brief demo: affiliate card headline (pre-sectioned)")
    at.date_input(key="card-demo-r1-date").set_value("2027-02-01")
    _button(at, "card-demo-r1-rereview").click().run()
    assert "AI also noted on these words" in _markdown(at) and "3% fee" in _markdown(at)
    assert "3% balance transfer fee" not in at.code[0].value
    add = next(b for b in at.button if b.key.startswith("card-demo-r2-add-also|") and "3% fee" in b.key)
    add.click().run()
    assert "3% balance transfer fee" in at.code[0].value


def test_dismissed_findings_leave_the_revision_request():
    at = _open_sample(_unlocked(), "Brief demo: affiliate card headline (pre-sectioned)")
    assert at.code[0].value.count("Required change") == 2
    reason = next(t for t in at.text_input if t.key.startswith("card-demo-r1-reason-t1|REG-ACTUAL-TERMS|scope"))
    reason.input("Approved exception for this partner").run()
    _button(at, reason.key.replace("-reason-", "-dismiss-")).click().run()
    assert at.code[0].value.count("Required change") == 1
    assert any("Dismissed: Approved exception" in c.value for c in at.caption)


def test_coverage_panel_lists_what_was_not_checked():
    at = _open_sample(_unlocked(), "Brief demo: affiliate card headline (pre-sectioned)")
    text = _markdown(at)
    assert "Never checked by this tool" in text and "Visual prominence and type size" in text
    assert "Rules with nothing to check in this ad" in text


# -- files and batches --------------------------------------------------------------------------


def test_transcribed_sample_is_labeled_and_shows_the_original():
    at = _open_sample(_unlocked(), "Banner image (transcribed)")
    assert at.warning[0].value.startswith("Transcribed")
    assert "Findings (2)" in _markdown(at)  # footnote-only follow-on APR + the transfer implication


def test_spreadsheet_becomes_ten_ads_waiting_for_review():
    at = _open_sample(_unlocked(), "Spreadsheet: 10 ad variations")
    ads = at.sidebar.radio[0]
    assert len(ads.options) == 10 and all("not reviewed" in o for o in ads.options)
    assert any(b.key == "review_all" for b in at.sidebar.button)


def test_a_request_with_no_answer_is_incomplete_not_clean():
    at = _unlocked()
    at.text_area(key="pasted").input("A brand-new ad nobody has recorded.").run()
    _button(at, "review_pasted").click().run()
    assert not at.exception
    assert any("No ANTHROPIC_API_KEY" in e.value or "failed" in e.value for e in at.error)
    assert "incomplete" in at.sidebar.radio[0].options[0]


# -- Stage 5b: verified rewrites ---------------------------------------------------------------


def test_a_verified_rewrite_can_be_applied_as_the_next_revision():
    at = _open_sample(_unlocked(), "Brief demo: affiliate card headline (pre-sectioned)")
    _button(at, "card-demo-r1-draft").click().run()
    assert at.success[0].value.startswith("AI draft · passed re-review on the first try")
    assert "No changes requested" not in at.code[0].value  # the draft isn't applied yet
    _button(at, "card-demo-r1-apply").click().run()
    assert "Findings (0)" in _markdown(at)
    assert any(s.value.startswith("Since revision 1: 2 cleared") for s in at.success)
    assert at.text_area(key="card-demo-r2-headline-text").value.startswith("Make new purchases with ClearPath")


def test_changing_a_decision_discards_a_stale_draft():
    at = _open_sample(_unlocked(), "Brief demo: affiliate card headline (pre-sectioned)")
    _button(at, "card-demo-r1-draft").click().run()
    confirm = next(b for b in at.button if b.key.startswith("card-demo-r1-confirm-"))
    confirm.click().run()
    assert any(b.key == "card-demo-r1-draft" for b in at.button)  # back to "Draft a rewrite"
