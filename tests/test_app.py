"""End-to-end tests of the app using Streamlit's headless AppTest.

No API key is set, so every model answer comes from recordings/ (the same
cache-first path the deployed app uses). The files uploaded here are the ones
in demo-uploads/ and samples/, whose answers are recorded. A request with no
recording fails like a provider outage: the check is incomplete, never clean.

Each AppTest is its own browser session; the shared queue (st.cache_resource)
is common to all of them, as in the deployed app, and is reset per test.
"""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from clearpath.workflow import Status

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "streamlit_app.py")
FILES = {p.name: p for folder in ("samples", "demo-uploads") for p in (ROOT / folder).iterdir()}
PACK = sorted(n for n in FILES if n[:2].isdigit())  # the twelve demo uploads: 24 ads, 8 with nothing found
PAGE, BANNER, BROCHURE = "01-card-landing-page.html", "03-card-social-banner.png", "04-card-brochure.pdf"
FLYER = "05-card-scanned-flyer.pdf"  # one problem: 0% on balance transfers
SLIDE = "06-card-partner-slide.pptx"  # one problem ("No fees, ever"), and a recorded fix that passes
TRACKER = "07-mixed-offers-campaign-tracker.xlsx"  # 12 ads, 4 with nothing found
SLIDE_ID = "06-card-partner-slide-pptx"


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


def _button_ending(at: AppTest, suffix: str):
    return next(b for b in at.button if b.key and b.key.endswith(suffix))


def _show(at: AppTest, status: Status) -> AppTest:
    """Pick a queue filter."""
    return at.segmented_control(key="queue-filter").set_value(status).run()


def _open_drafts(at: AppTest) -> list[str]:
    return [b.key for b in at.button if b.key and b.key.startswith("open-draft-")]


def _upload(at: AppTest, *names: str, submit: bool = False) -> AppTest:
    """Upload files with the form as it starts. Check them, or check and submit in one step."""
    files = [(name, FILES[name].read_bytes(), "application/octet-stream") for name in names]
    at.file_uploader(key="new-files").set_value(files).run()
    _button(at, "new-submit" if submit else "new-check").click().run()
    assert not at.exception, at.exception
    return at


def _reviewer_with(*names: str) -> AppTest:
    """A reviewer, looking at a queue a submitter has just filled."""
    _upload(_signed_in(), *names, submit=True)
    return _signed_in("Reviewer")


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
    assert any(e.label == "How to use it" for e in at.expander)
    assert any("AI checking isn't set up" in w.value for w in at.warning)  # the tests run with no key
    _button(at, "go-submitter").click().run()
    assert at.title[0].value == "Check an ad"


def test_the_app_starts_empty():
    """No examples are loaded: the queue and the audit log hold only what people submit."""
    at = _signed_in("Reviewer")
    assert at.title[0].value == "Review queue"
    assert any("No ads have been submitted yet" in i.value for i in at.info)
    at.switch_page("app/audit.py").run()
    assert len(at.dataframe[0].value) == 0


# -- submitter: checking before submitting --------------------------------------------------------


def test_one_upload_opens_with_its_results():
    at = _upload(_signed_in(), FLYER)
    assert "1 problem to fix" in at.error[0].value
    assert any("typed out from an image" in i.value for i in at.info)  # a scan: read by AI, and labeled


def test_a_suggested_fix_can_be_used_before_submitting():
    at = _upload(_signed_in(), SLIDE)
    assert "1 problem to fix" in at.error[0].value
    _button_ending(at, "-v1-draft").click().run()
    assert "Suggested fix" in _text(at)
    _button_ending(at, "-v1-use").click().run()
    assert "Nothing found" in at.success[0].value
    assert any(c.value.startswith("Compared with the previous version: 1 fixed") for c in at.caption)


def test_checking_an_edit_makes_a_new_version():
    """The edit here changes nothing, so it replays; the brief's example covers real edits (test_example_ad.py)."""
    at = _upload(_signed_in(), SLIDE)
    at.toggle(key=f"draft-{SLIDE_ID}-v1-editing").set_value(True).run()
    _button(at, f"draft-{SLIDE_ID}-v1-check").click().run()
    assert not at.exception, at.exception
    assert any(c.value.startswith("Compared with the previous version: 0 fixed, 1 still open, 0 new")
               for c in at.caption)
    assert any(b.key == f"draft-{SLIDE_ID}-v2-submit" for b in at.button)


def test_a_batch_is_checked_at_once_and_shows_where_each_ad_will_go():
    at = _upload(_signed_in(), TRACKER)
    assert len(_open_drafts(at)) == 12
    assert not any(b.key == "check-all" for b in at.button)  # no second click to check them
    assert _button(at, "submit-all").label == "Submit all 12"
    assert _button(at, "submit-clean").label == "Submit only the 4 with nothing found"
    captions = " ".join(c.value for c in at.caption)
    assert "Once submitted, 4 will arrive ready to approve and 8 will get a full review." in captions
    assert captions.count("Ready to approve") == 4 and captions.count("Needs a full review") == 8
    _button(at, "submit-clean").click().run()
    assert at.success[0].value.startswith("Submitted 4 ads: 4 ready to approve")
    assert len(_open_drafts(at)) == 8  # the ones with problems stay, to be fixed


def test_several_files_at_once_become_one_list():
    at = _upload(_signed_in(), BROCHURE, SLIDE, "02-card-email-with-attachment.eml")
    assert len(_open_drafts(at)) == 4  # the email and its attachment are two ads
    assert _button(at, "submit-all").label == "Submit all 4"


def test_check_and_submit_routes_a_whole_upload_in_one_step():
    """The twelve demo files, dropped in together: 24 ads checked, submitted, and routed."""
    at = _upload(_signed_in(), *PACK, submit=True)
    assert at.success[0].value.startswith("Submitted 24 ads: 8 ready to approve, 16 for a full review")
    assert not _open_drafts(at) and any(b.key == "new-check" for b in at.button)  # nothing left to do here
    reviewer = _signed_in("Reviewer")
    labels = reviewer.segmented_control(key="queue-filter").options
    assert labels[0].endswith("(8)") and labels[1].endswith("(16)")
    _show(reviewer, Status.FAST_LANE)
    assert len([b for b in reviewer.button if b.key and b.key.startswith("approve-")]) == 8
    # Loan and mortgage files name their offer, so one upload can mix products.
    _show(reviewer, Status.NEEDS_REVIEW)
    facts = " ".join(c.value for c in reviewer.caption).replace("\\", "")
    assert "LOAN-PERSONAL" in facts and "MORTGAGE-PREQUAL" in facts


def test_adding_a_second_ad_shows_its_results():
    """After "New ad" and Check, the page used to stay on the form and hide the result."""
    at = _upload(_signed_in(), BROCHURE)
    _button(at, "new-ad").click().run()
    _upload(at, SLIDE)
    assert not any(b.key == "new-check" for b in at.button)  # the form is gone
    assert "1 problem to fix" in at.error[0].value
    assert _button(at, "back-to-list").label == "All my ads (2)"


def test_a_refused_upload_says_why():
    """The message used to be drawn and then wiped by the page reloading."""
    at = _signed_in()
    at.file_uploader(key="new-files").upload("tracker.csv", b"headline,notes\n0% APR forever,x\n", "text/csv").run()
    _button(at, "new-check").click().run()
    assert not at.exception, at.exception
    assert any("no copy column" in w.value for w in at.warning)


def test_the_uploaded_file_is_shown_above_the_text_read_from_it():
    at = _upload(_signed_in(), PAGE)
    [original] = [e for e in at.expander if e.label.startswith("Original")]
    assert "landing" in original.label and original.proto.expanded  # open on the page where you upload
    [frame] = at.get("iframe")
    assert frame.proto.src.startswith("data:text/html;charset=utf-8;base64,")  # never the page as app HTML
    _button(at, "new-ad").click().run()
    _upload(at, BROCHURE)
    assert any(e.label.startswith("Original") and "pdf" in e.label for e in at.expander)


def test_a_file_the_browser_cannot_show_is_offered_as_a_download():
    at = _upload(_signed_in(), SLIDE)
    [button] = at.get("download_button")
    assert "Download the original" in button.proto.label and "pptx" in button.proto.label
    assert not any(e.label.startswith("Original") for e in at.expander)


def test_channel_is_marked_optional():
    at = _signed_in()
    assert at.selectbox(key="new-channel").label == "Channel (optional)"
    assert "Other / not specified" in at.selectbox(key="new-channel").options


def test_an_uncached_request_is_incomplete_not_clean():
    at = _signed_in()
    at.segmented_control(key="new-source").set_value("Paste copy").run()
    at.text_area(key="new-text").input("A brand-new ad nobody has recorded.").run()
    _button(at, "new-check").click().run()
    assert not at.exception
    assert any("failed" in e.value or "No ANTHROPIC_API_KEY" in e.value for e in at.error)


def test_checks_made_before_submitting_are_not_logged():
    _upload(_signed_in(), SLIDE)
    reviewer = _signed_in("Reviewer")
    reviewer.switch_page("app/audit.py").run()
    assert len(reviewer.dataframe[0].value) == 0


def test_start_over_empties_the_app_and_keeps_the_sign_in():
    at = _upload(_signed_in(), SLIDE, submit=True)
    assert at.success[0].value.startswith("Submitted")
    _button(at, "restart-Submitter").click().run()
    assert not at.exception, at.exception
    assert any("Everything was cleared" in s.value for s in at.success)
    assert not at.text_input  # still signed in: no password form
    _button(at, "go-reviewer").click().run()  # back on the home page, with no side chosen
    assert any("No ads have been submitted yet" in i.value for i in at.info)


# -- reviewer: the queue ----------------------------------------------------------------------------


def test_submissions_are_routed():
    at = _reviewer_with(TRACKER, BANNER)
    assert at.title[0].value == "Review queue"
    _show(at, Status.FAST_LANE)
    fast = [b.key for b in at.button if b.key and b.key.startswith("approve-")]
    assert len(fast) == 4 and not any("banner" in k for k in fast)  # text typed out by AI is never one-click


def test_fast_lane_one_click_approval():
    at = _reviewer_with(BROCHURE)
    _show(at, Status.FAST_LANE)
    _button_starting(at, "approve-").click().run()
    assert at.success[0].value.startswith("Approved")
    assert at.segmented_control(key="queue-filter").options[3].endswith("(1)")


def test_reviewer_dismisses_a_finding_with_a_reason():
    at = _reviewer_with(FLYER)
    _button_starting(at, "open-").click().run()
    assert at.text_area[0].value.count("Required change") == 1
    at.text_input(key=next(t.key for t in at.text_input if "-reason-t1|REG-ACTUAL-TERMS|scope" in (t.key or ""))) \
        .input("Approved exception for this partner").run()
    next(b for b in at.button if b.key and "-dismiss-t1|REG-ACTUAL-TERMS|scope" in b.key).click().run()
    assert any("Dismissed: Approved exception" in c.value for c in at.caption)
    assert at.text_area[0].value.count("Required change") == 0  # the message drops the dismissed item


def test_approving_with_open_items_needs_a_reason():
    at = _reviewer_with(SLIDE)
    _button(at, f"open-{SLIDE_ID}").click().run()
    _button(at, f"approve-{SLIDE_ID}").click().run()
    assert any("still has open items" in e.value for e in at.error)
    # The refusal used to hide the button the reviewer needs next.
    assert any(b.key == f"changes-{SLIDE_ID}" for b in at.button)


def test_the_filled_button_is_the_likely_decision():
    at = _reviewer_with(SLIDE)
    _button(at, f"open-{SLIDE_ID}").click().run()  # an open problem: sending it back is the likely decision
    assert _button(at, f"changes-{SLIDE_ID}").proto.type == "primary"
    assert _button(at, f"approve-{SLIDE_ID}").proto.type == "secondary"


# -- the whole loop, across two sessions --------------------------------------------------------------


def test_submit_request_changes_fix_resubmit_approve():
    marketer = _upload(_signed_in(), SLIDE, submit=True)
    assert "Needs a full review" in marketer.success[0].value

    reviewer = _signed_in("Reviewer")
    _button(reviewer, f"open-{SLIDE_ID}").click().run()
    _button(reviewer, f"changes-{SLIDE_ID}").click().run()
    assert "back to Marketing team" in reviewer.success[0].value

    marketer.switch_page("app/mine.py").run()
    assert "Compliance asked for changes" in marketer.warning[0].value
    _button(marketer, f"mine-{SLIDE_ID}-v1-draft").click().run()  # "Fix it for me"
    _button(marketer, f"mine-{SLIDE_ID}-v1-use").click().run()
    marketer.text_area(key=f"mine-{SLIDE_ID}-v2-reply").input("Removed the claim, as asked.").run()
    _button(marketer, f"mine-{SLIDE_ID}-v2-resubmit").click().run()
    assert "nothing flagged" in marketer.success[0].value

    reviewer.run()
    _show(reviewer, Status.FAST_LANE)
    _button(reviewer, f"open-{SLIDE_ID}").click().run()
    assert any("Reply from Marketing team" in i.value and "Removed the claim" in i.value for i in reviewer.info)
    _button(reviewer, f"approve-{SLIDE_ID}").click().run()

    reviewer.switch_page("app/audit.py").run()
    log = reviewer.dataframe[0].value
    steps = list(reversed(log["Action"]))
    assert steps == ["submitted", "routed", "changes requested", "resubmitted", "routed", "approved"]
    assert log["Status after"][0] == "Approved" and len(log["Text fingerprint"][0]) == 12


def test_the_demo_script_runs_entirely_from_the_cache():
    """docs/demo.md, step by step, with no API key: any uncached step would fail here."""
    marketer = _upload(_signed_in(), *PACK)  # 1. upload the twelve files and check them
    assert len(_open_drafts(marketer)) == 24
    assert any("8 will arrive ready to approve and 16 will get a full review" in c.value for c in marketer.caption)
    _button(marketer, f"open-draft-{SLIDE_ID}").click().run()  # 2. fix one before sending it
    _button(marketer, f"draft-{SLIDE_ID}-v1-draft").click().run()
    _button(marketer, f"draft-{SLIDE_ID}-v1-use").click().run()
    assert "Nothing found" in marketer.success[0].value
    _button(marketer, "back-to-list").click().run()
    _button(marketer, "submit-all").click().run()  # 3. submit: every ad is routed
    assert marketer.success[0].value.startswith("Submitted 24 ads: 9 ready to approve, 15 for a full review")

    reviewer = _signed_in("Reviewer")  # 4. approve a clean ad in one click
    _show(reviewer, Status.FAST_LANE)
    _button(reviewer, f"approve-{SLIDE_ID}").click().run()
    assert reviewer.success[0].value.startswith("Approved")
    _show(reviewer, Status.NEEDS_REVIEW)  # 5. send one back with wording the tool has checked
    flyer = "05-card-scanned-flyer-pdf"
    _button(reviewer, f"open-{flyer}").click().run()
    _button(reviewer, f"queue-{flyer}-v1-draft").click().run()
    assert "Suggested fix" in _text(reviewer)
    _button(reviewer, f"queue-{flyer}-v1-use").click().run()
    assert "Suggested wording (checked by the tool)" in reviewer.text_area[0].value
    _button(reviewer, f"changes-{flyer}").click().run()
    assert "back to Marketing team" in reviewer.success[0].value
    reviewer.switch_page("app/audit.py").run()  # 6. the audit log has all of it
    assert {"submitted", "routed", "approved", "changes requested"} <= set(reviewer.dataframe[0].value["Action"])
    assert not any("failed" in e.value for e in [*reviewer.error, *marketer.error])
