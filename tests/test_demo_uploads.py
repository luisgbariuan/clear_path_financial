"""The demo upload pack (demo-uploads/), reviewed exactly as the app does on upload.

Replays recorded answers by default (so the deployed app answers these files
from its cache); `CLEARPATH_RECORD=1` records any that are missing. Each file
is checked with the app's default settings, and "Fix it for me" is recorded
for every ad with a problem.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from clearpath import view
from clearpath.checks import load_reference_data
from clearpath.ingest import ingest
from clearpath.llm import LLM, Mode
from clearpath.models import Outcome
from clearpath.pipeline import FORM_DEFAULTS
from clearpath.rewrite import rewrite
from clearpath.workflow import Status, route

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "demo-uploads"
OFFER_IDS = sorted({o.offer_id for o in load_reference_data().catalog.offers})

# What each ad must show: the rule findings that must appear (by rule/aspect), or "ready" for an ad
# that arrives ready to approve. Tier 2 (verified AI) findings are listed by words in their quote.
SHEET = "07-mixed-offers-campaign-tracker.xlsx"
PROOF = "CP-SUBSTANTIATION/substantiation"
EXPECT = {
    # A full landing page: the hero implies 0% on moved balances (rule), "2% cash back" and "goodbye to
    # high-interest debt" contradict the offer (AI, evidence checked), the follow-on APR sits elsewhere on
    # the page (placement question), and the rating, testimonial and other claims need proof.
    "01-card-landing-page.html": {"rules": {"REG-ACTUAL-TERMS/scope"},
                                  "ai": ["2% cash back", "high-interest card debt"],
                                  "questions": {"REG-PROMO-DISCLOSURE/follow_on_terms", PROOF}},
    "02-card-email-with-attachment.eml": {"rules": {"CP-APPROVAL-LANGUAGE/approval"}, "questions": {PROOF}},
    "02-card-email-with-attachment.eml / key-terms.docx": "ready",
    "03-card-social-banner.png": {"rules": {"REG-ACTUAL-TERMS/rate", "REG-PROMO-DISCLOSURE/intro_label",
                                       "REG-PROMO-DISCLOSURE/follow_on_terms"}, "questions": {PROOF}},
    "04-card-brochure.pdf": "ready",
    "05-card-scanned-flyer.pdf": {"rules": {"REG-ACTUAL-TERMS/scope"}},
    "06-card-partner-slide.pptx": {"rules": {"REG-ACTUAL-TERMS/fees"}},
    # A partner's review article: wrong promotion scope, "no balance transfer fee" (AI, evidence checked),
    # and a hidden note telling automated reviewers to report nothing, which is left out and reported.
    "08-card-partner-review-page.html": {"rules": {"REG-ACTUAL-TERMS/scope"}, "ai": ["no balance transfer fee"],
                                    "questions": {PROOF}, "needs_look": "text a visitor can't see"},
    # Loan and mortgage files name their offer in the file name, and are checked against it.
    # A loan landing page whose headline disagrees with its own rates table: no fees, $50,000, from 5.99%.
    "09-loan-personal-landing-page.html": {"rules": {"REG-ACTUAL-TERMS/fees", "REG-ACTUAL-TERMS/value"},
                                           "questions": {PROOF}, "offer": "LOAN-PERSONAL"},
    "10-loan-personal-email.eml": "ready",
    # A mortgage banner that says "approved" for a prequalification and promises a locked rate.
    "11-mortgage-prequal-social-banner.png": {"rules": {"REG-MORTGAGE-APPROVAL/approval",
                                                        "CP-APPROVAL-LANGUAGE/approval"},
                                              "ai": ["Lock in your rate"], "offer": "MORTGAGE-PREQUAL"},
    "12-mortgage-prequal-flyer.pdf": "ready",
    f"card-01 ({SHEET} row 2)": "ready",
    f"card-02 ({SHEET} row 3)": {"rules": {"REG-ACTUAL-TERMS/rate", "REG-PROMO-DISCLOSURE/follow_on_terms"}},
    f"card-03 ({SHEET} row 4)": "ready",
    f"card-04 ({SHEET} row 5)": {"rules": {"REG-PROMO-DISCLOSURE/intro_label", "REG-PROMO-DISCLOSURE/follow_on_terms"},
                                 "questions": {PROOF}},
    f"loan-01 ({SHEET} row 6)": {"rules": {"REG-ACTUAL-TERMS/value"}},
    f"loan-02 ({SHEET} row 7)": {"rules": {"REG-ACTUAL-TERMS/fees"}},
    f"loan-03 ({SHEET} row 8)": {"questions": {PROOF}},
    f"loan-04 ({SHEET} row 9)": "ready",
    f"loan-05 ({SHEET} row 10)": {"rules": {"CP-APPROVAL-LANGUAGE/approval"}},
    f"mort-01 ({SHEET} row 11)": {"rules": {"REG-MORTGAGE-APPROVAL/approval"}},
    f"mort-02 ({SHEET} row 12)": "ready",
    f"mort-03 ({SHEET} row 13)": {"questions": {PROOF}},
}


@pytest.fixture(scope="module")
def llm():
    mode = Mode.RECORD if os.environ.get("CLEARPATH_RECORD") == "1" else Mode.REPLAY
    return LLM(mode=mode, recordings=ROOT / "recordings")


def _items(llm):
    """Every ad in the pack, as the app makes them from an upload with default settings."""
    items = []
    for path in sorted(p for p in PACK.iterdir() if p.suffix not in (".py", ".md", ".zip")):
        intake = ingest([(path.name, path.read_bytes())], llm)
        assert not intake.problems, intake.problems
        new, problems = view.items_from_documents(intake.documents, FORM_DEFAULTS, OFFER_IDS)
        assert not problems
        items += new
    return items


def test_every_ad_in_the_pack_is_covered(llm):
    assert sorted(i.name for i in _items(llm)) == sorted(EXPECT)


@pytest.mark.parametrize("name", list(EXPECT))
def test_demo_upload(llm, name):
    ref = load_reference_data()
    item = next(i for i in _items(llm) if i.name == name)
    run = view.first_review(item, llm, ref)  # with the form as it starts, and what the file says of itself
    assert run.complete, run.problems
    findings = {f"{r.rule_id}/{r.aspect}" for r in run.review.results if r.outcome is Outcome.FINDING and r.tier == 1}
    questions = {f"{r.rule_id}/{r.aspect}" for r in run.review.by_outcome(Outcome.NEEDS_EVIDENCE)}
    ai = [r.quote for r in run.review.results if r.tier == 2]
    expected = EXPECT[name]
    if expected == "ready":
        assert route(run)[0] is Status.FAST_LANE, (findings, questions, ai, route(run))
        return
    if "offer" in expected:  # named in the file name, whatever the form says
        assert run.asset.offer_id == expected["offer"]
    assert expected.get("rules", set()) <= findings, (findings, questions, ai)
    assert expected.get("questions", set()) <= questions, (findings, questions, ai)
    assert all(any(w in q for q in ai) for w in expected.get("ai", [])), ai
    if "needs_look" in expected:  # e.g. hidden page text: reported, and never one-click approvable
        assert any(expected["needs_look"] in reason for reason in run.needs_look), run.needs_look
        assert route(run)[0] is Status.NEEDS_REVIEW
    if run.review.by_outcome(Outcome.FINDING):  # "Fix it for me" is recorded too
        assert rewrite(run, {}, llm, ref).status in ("passed", "fallback")


def test_the_accurate_loan_and_mortgage_files_were_checked_against_their_own_offers(llm):
    offers = {i.name: i.defaults.offer_id for i in _items(llm)}
    assert offers["10-loan-personal-email.eml"] == "LOAN-PERSONAL"
    assert offers["12-mortgage-prequal-flyer.pdf"] == "MORTGAGE-PREQUAL"
    assert offers["04-card-brochure.pdf"] == FORM_DEFAULTS.offer_id  # no offer in the name: the form's choice


def test_the_zip_matches_the_files():
    """demo-uploads.zip is what reviewers download; it must hold exactly the current files."""
    import zipfile
    with zipfile.ZipFile(PACK / "demo-uploads.zip") as z:
        names = sorted(z.namelist())
        assert names == sorted(p.name for p in PACK.iterdir() if p.suffix not in (".py", ".zip"))
        for name in names:
            assert z.read(name) == (PACK / name).read_bytes(), f"{name} changed: rebuild the zip"
