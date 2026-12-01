"""End-to-end tests of the app using Streamlit's headless AppTest.

No API key is set, so every model answer comes from recordings/ (the same
cache-first path the deployed app uses for samples). A request with no
recording fails like a provider outage: the check is incomplete, never clean.

Each AppTest is its own browser session; the shared queue (st.cache_resource)
is common to all of them, as in the deployed app, and is reset per test.
"""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from clearpath.workflow import Status

APP = str(Path(__file__).resolve().parent.parent / "streamlit_app.py")
EDIT_1 = "Pay 0% intro APR on new purchases for 12 months."
EDIT_2 = EDIT_1 + " After that, a 19.99%–27.99% variable purchase APR applies."
DEMO = "Card demo: an affiliate card headline"


@pytest.fixture(autouse=True)
def _fresh_app(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    st.cache_resource.clear()  # a fresh shared queue for every test


def _app(password: str = "s3cret") -> AppTest:
    # Always set the secrets explicitly so a developer's local
    # .streamlit/secrets.toml can't change the outcome. Empty = not configured.
    at = AppTest.from_file(APP, default_timeout=30)
    at.secrets["APP_PASSWORD"] = password
    at.secrets["ANTHROPIC_API_KEY"] = ""
    return at.run()


def _signed_in(role: str = "Submitter") -> AppTest:
    at = _app()
    at.text_input[0].input("s3cret")
    at.button[0].click().run()
    _button(at, "go-reviewer" if role == "Reviewer" else "go-submitter").click().run()
    assert not at.exception, at.exception
    return at


def _text(at: AppTest) -> str:
    return "\n".join([m.value for m in at.markdown] + [h.value for h in at.subheader])


def _button(at: AppTest, key: str):
    return next(b for b in at.button if b.key == key)


def _button_starting(at: AppTest, prefix: str):
    return next(b for b in at.button if b.key and b.key.startswith(prefix))


def _show(at: AppTest, status: Status) -> AppTest:
    """Pick a queue filter."""
    return at.segmented_control(key="queue-filter").set_value(status).run()


def _open_drafts(at: AppTest) -> list[str]:
    return [b.key for b in at.button if b.key and b.key.startswith("open-draft-")]


def _check_sample(at: AppTest, label: str = DEMO) -> AppTest:
    at.segmented_control(key="new-source").set_value("Try a sample").run()
    at.selectbox(key="new-sample").select(label).run()
    _button(at, "new-check").click().run()
    assert not at.exception, at.exception
    return at


def _edit(at: AppTest, key: str, section: str, text: str) -> AppTest:
    at.toggle(key=f"{key}-editing").set_value(True).run()
    at.text_area(key=f"{key}-{section}-text").input(text).run()
    _button(at, f"{key}-check").click().run()
    assert not at.exception, at.exception
    return at


# -- password gate -----------------------------------------------------------------------------


def test_locked_when_no_password_configured():
    at = _app(password="")
    assert "no password configured" in at.error[0].value
    assert not any(b.key == "new-check" for b in at.button)


def test_wrong_password_is_rejected():
    at = _app()
    at.text_input[0].input("guess")
    at.button[0].click().run()
    assert at.error[0].value == "Incorrect password."
    assert not any(b.key == "new-check" for b in at.button)


def test_signing_in_opens_the_home_page_then_the_chosen_side():
    at = _app()
    at.text_input[0].input("s3cret")
    at.button[0].click().run()
    assert "ClearPath Compliance Review" in at.title[0].value
    assert any("only the sample ads" in c.value for c in at.caption)
    _button(at, "go-submitter").click().run()
    assert at.title[0].value == "Check an ad"


# -- submitter: pre-check -------------------------------------------------------------------------


def test_card_demo_sequence_edit_and_check_again():
    at = _check_sample(_signed_in())
    assert "2 problems to fix" in at.error[0].value
    _edit(at, "draft-card-demo-v1", "headline", EDIT_1)
    assert "1 problem to fix" in at.error[0].value
    assert any(c.value.startswith("Compared with the previous version: 1 fixed, 1 still open, 0 new")
               for c in at.caption)
    _edit(at, "draft-card-demo-v2", "headline", EDIT_2)
    assert "Nothing found" in at.success[0].value


def test_changing_the_campaign_date_checks_the_next_offer_version():
    at = _check_sample(_signed_in())
    at.toggle(key="draft-card-demo-v1-editing").set_value(True).run()
    at.date_input(key="draft-card-demo-v1-date").set_value("2027-02-01").run()
    _button(at, "draft-card-demo-v1-check").click().run()
    assert "**Checked against:** CARD-MAIN v2" in _text(at)
    assert "Found by AI" in " ".join(c.value for c in at.caption)  # the 60-day eligibility point


def test_a_suggested_fix_can_be_used_before_submitting():
    at = _check_sample(_signed_in())
    _button(at, "draft-card-demo-v1-draft").click().run()
    assert "Suggested fix" in _text(at)
    _button(at, "draft-card-demo-v1-use").click().run()
    assert "Nothing found" in at.success[0].value
    assert any(c.value.startswith("Compared with the previous version: 2 fixed") for c in at.caption)


def test_transcribed_sample_is_labeled():
    at = _check_sample(_signed_in(), "Banner image")
    assert any("typed out from an image" in i.value for i in at.info)
    assert "2 problems to fix" in at.error[0].value


def test_spreadsheet_becomes_ten_ads_to_check():
    at = _check_sample(_signed_in(), "Spreadsheet of 10 ad variations")
    assert len(_open_drafts(at)) == 10
    assert _button(at, "check-all").label == "Check all 10"


def test_a_batch_is_checked_together_and_its_clean_ads_submitted_in_one_click():
    at = _check_sample(_signed_in(), "Spreadsheet of 10 ad variations")
    _button(at, "check-all").click().run()
    assert not at.exception, at.exception
    assert _button(at, "submit-clean").label == "Submit the 4 with nothing found"
    _button(at, "submit-clean").click().run()
    assert at.success[0].value.startswith("Submitted 4 ads: 4 ready to approve")
    assert len(_open_drafts(at)) == 6  # the ones with problems stay, to be fixed


def test_adding_a_second_ad_shows_its_results():
    """After "New ad" and Check, the page used to stay on the form and hide the result."""
    at = _check_sample(_signed_in())
    _button(at, "new-ad").click().run()
    _check_sample(at, "Landing page (HTML)")
    assert not any(b.key == "new-check" for b in at.button)  # the form is gone
    assert "problems to fix" in at.error[0].value
    assert _button(at, "back-to-list").label == "All my ads (2)"


def test_a_refused_upload_says_why():
    """The message used to be drawn and then wiped by the page reloading."""
    at = _signed_in()
    at.segmented_control(key="new-source").set_value("Upload files").run()
    at.file_uploader(key="new-files").upload("tracker.csv", b"headline,notes\n0% APR forever,x\n", "text/csv").run()
    _button(at, "new-check").click().run()
    assert not at.exception, at.exception
    assert any("no copy column" in w.value for w in at.warning)


def test_the_uploaded_file_is_shown_above_the_text_read_from_it():
    at = _check_sample(_signed_in(), "Landing page (HTML)")
    [original] = [e for e in at.expander if e.label.startswith("Original")]
    assert "ad" in original.label and original.proto.expanded  # open on the page where you upload
    [frame] = at.get("iframe")
    assert frame.proto.src.startswith("data:text/html;charset=utf-8;base64,")  # never the page as app HTML
    _button(at, "new-ad").click().run()
    _check_sample(at, "PDF")
    assert any(e.label.startswith("Original") and "pdf" in e.label for e in at.expander)


def test_a_file_the_browser_cannot_show_is_offered_as_a_download():
    at = _check_sample(_signed_in(), "Word document")
    [button] = at.get("download_button")
    assert "Download the original" in button.proto.label and "docx" in button.proto.label
    assert not any(e.label.startswith("Original") for e in at.expander)


def test_channel_is_marked_optional():
    at = _signed_in()
    assert at.selectbox(key="new-channel").label == "Channel (optional)"
    assert "Other / not specified" in at.selectbox(key="new-channel").options


def test_an_uncached_request_is_incomplete_not_clean():
    at = _signed_in()
    at.text_area(key="new-text").input("A brand-new ad nobody has recorded.").run()
    _button(at, "new-check").click().run()
    assert not at.exception
    assert any("failed" in e.value or "No ANTHROPIC_API_KEY" in e.value for e in at.error)


def test_pre_checks_are_not_logged():
    _check_sample(_signed_in())
    reviewer = _signed_in("Reviewer")
    reviewer.switch_page("app/audit.py").run()
    log = reviewer.dataframe[0].value
    assert set(log["Action"]) == {"submitted", "routed"}  # only the seeded submissions
    assert "Demo marketer" in set(log["Who"]) and len(log) == 28


def test_restart_puts_the_demo_back_and_keeps_the_sign_in():
    at = _check_sample(_signed_in())
    next(b for b in at.button if b.key and b.key.endswith("-submit")).click().run()
    assert at.success[0].value.startswith("Submitted")
    _button(at, "restart-Submitter").click().run()
    assert not at.exception, at.exception
    assert any("restarted" in s.value for s in at.success)
    assert not at.text_input  # still signed in: no password form
    _button(at, "go-reviewer").click().run()  # back on the home page, with no side chosen
    at.switch_page("app/audit.py").run()
    log = at.dataframe[0].value
    assert set(log["Action"]) == {"submitted", "routed"} and len(log) == 28  # only the seeded submissions


# -- reviewer: the queue ----------------------------------------------------------------------------


def test_queue_is_seeded_and_routed():
    at = _signed_in("Reviewer")
    assert at.title[0].value == "Review queue"
    _show(at, Status.FAST_LANE)
    fast = [b.key for b in at.button if b.key and b.key.startswith("approve-")]
    assert len(fast) == 4 and not any("ad-png" in k for k in fast)  # the transcribed banner never fast-lanes


def test_fast_lane_one_click_approval():
    at = _signed_in("Reviewer")
    _show(at, Status.FAST_LANE)
    _button_starting(at, "approve-").click().run()
    assert at.success[0].value.startswith("Approved")
    assert at.segmented_control(key="queue-filter").options[3].endswith("(1)")


def test_reviewer_dismisses_a_finding_with_a_reason():
    at = _signed_in("Reviewer")
    _button(at, "open-card-demo").click().run()
    at.text_input(key=next(t.key for t in at.text_input if "-reason-t1|REG-ACTUAL-TERMS|scope" in (t.key or ""))) \
        .input("Approved exception for this partner").run()
    _button_starting(at, "queue-card-demo-v1-dismiss-t1|REG-ACTUAL-TERMS|scope").click().run()
    assert any("Dismissed: Approved exception" in c.value for c in at.caption)
    assert at.text_area[0].value.count("Required change") == 1  # the message drops the dismissed item


def test_approving_with_open_items_needs_a_reason():
    at = _signed_in("Reviewer")
    _button(at, "open-card-demo").click().run()
    _button(at, "approve-card-demo").click().run()
    assert any("still has open items" in e.value for e in at.error)
    # The refusal used to hide the button the reviewer needs next.
    assert any(b.key == "changes-card-demo" for b in at.button)


def test_the_filled_button_is_the_likely_decision():
    at = _signed_in("Reviewer")
    _button(at, "open-card-demo").click().run()  # two open problems: sending it back is the likely decision
    assert _button(at, "changes-card-demo").proto.type == "primary"
    assert _button(at, "approve-card-demo").proto.type == "secondary"


# -- the whole loop, across two sessions --------------------------------------------------------------


def test_submit_request_changes_revise_resubmit_approve():
    marketer = _check_sample(_signed_in())
    _button(marketer, "draft-card-demo-v1-submit").click().run()
    assert "Needs a full review" in marketer.success[0].value

    reviewer = _signed_in("Reviewer")
    _button(reviewer, "open-card-demo-2").click().run()  # "card-demo" is the seeded copy
    _button(reviewer, "changes-card-demo-2").click().run()
    assert "back to Demo marketer" in reviewer.success[0].value

    marketer.switch_page("app/mine.py").run()
    assert "Compliance asked for changes" in marketer.warning[0].value
    _edit(marketer, "mine-card-demo-2-v1", "headline", EDIT_2)
    marketer.text_area(key="mine-card-demo-2-v2-reply").input("Fixed both, as asked.").run()
    _button(marketer, "mine-card-demo-2-v2-resubmit").click().run()
    assert "nothing flagged" in marketer.success[0].value

    reviewer.run()
    _show(reviewer, Status.FAST_LANE)
    _button(reviewer, "open-card-demo-2").click().run()
    assert any("Reply from Demo marketer" in i.value and "Fixed both" in i.value for i in reviewer.info)
    _button(reviewer, "approve-card-demo-2").click().run()

    reviewer.switch_page("app/audit.py").run()
    reviewer.selectbox(key="audit-ad").select("card-demo-2").run()
    log = reviewer.dataframe[0].value
    steps = list(reversed(log["Action"]))
    assert steps == ["submitted", "routed", "changes requested", "resubmitted", "routed", "approved"]
    assert log["Status after"][0] == "Approved" and len(log["Text fingerprint"][0]) == 12


def test_the_demo_script_runs_entirely_from_the_cache():
    """docs/demo.md, step by step, with no API key: any uncached step would fail here."""
    marketer = _check_sample(_signed_in())
    assert "2 problems to fix" in marketer.error[0].value
    _edit(marketer, "draft-card-demo-v1", "headline", EDIT_1)
    _edit(marketer, "draft-card-demo-v2", "headline", EDIT_2)
    assert "Nothing found" in marketer.success[0].value
    _button(marketer, "draft-card-demo-v3-submit").click().run()
    assert "Ready to approve" in marketer.success[0].value

    reviewer = _signed_in("Reviewer")
    _show(reviewer, Status.FAST_LANE)
    _button(reviewer, "approve-card-demo-2").click().run()  # the ad just submitted
    _show(reviewer, Status.NEEDS_REVIEW)
    _button(reviewer, "open-card-demo").click().run()
    _button(reviewer, "queue-card-demo-v1-draft").click().run()
    assert "Suggested fix" in _text(reviewer)
    _button(reviewer, "queue-card-demo-v1-use").click().run()
    assert "Suggested wording (checked by the tool)" in reviewer.text_area[0].value
    _button(reviewer, "changes-card-demo").click().run()
    assert "back to Demo marketer" in reviewer.success[0].value
    reviewer.switch_page("app/audit.py").run()
    assert "changes requested" in set(reviewer.dataframe[0].value["Action"])
    assert not any("failed" in e.value for e in [*reviewer.error, *marketer.error])
