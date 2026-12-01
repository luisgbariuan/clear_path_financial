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
from clearpath.demo import SAMPLE_DEFAULTS
from clearpath.ingest import ingest
from clearpath.llm import LLM, Mode
from clearpath.models import Outcome
from clearpath.rewrite import rewrite
from clearpath.workflow import Status, route

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "demo-uploads"

# What each ad must show: the rule findings that must appear (by rule/aspect), or "ready" for an ad
# that arrives ready to approve. Tier 2 (verified AI) findings are listed by words in their quote.
EXPECT = {
    "01-landing-page.html": {"rules": {"REG-ACTUAL-TERMS/scope", "REG-PROMO-DISCLOSURE/follow_on_terms"},
                             "ai": ["2% cash back"]},
    "02-email-with-attachment.eml": {"rules": {"CP-APPROVAL-LANGUAGE/approval"}},
    "02-email-with-attachment.eml / key-terms.docx": "ready",
    "03-social-banner.png": {"rules": {"REG-PROMO-DISCLOSURE/intro_label"}},
    "04-brochure.pdf": "ready",
    "05-scanned-flyer.pdf": {"rules": {"REG-ACTUAL-TERMS/scope"}},
    "06-partner-slide.pptx": {"rules": {"REG-ACTUAL-TERMS/fees"}},
    "card-01 (07-campaign-variations.xlsx row 2)": "ready",
    "card-02 (07-campaign-variations.xlsx row 3)": {"rules": {"REG-PROMO-DISCLOSURE/follow_on_terms"}},
    "loan-01 (07-campaign-variations.xlsx row 4)": {"rules": {"REG-ACTUAL-TERMS/value"}},
    "loan-02 (07-campaign-variations.xlsx row 5)": {"rules": {"REG-ACTUAL-TERMS/fees"}},
    "loan-03 (07-campaign-variations.xlsx row 6)": {"questions": {"CP-SUBSTANTIATION/substantiation"}},
    # Passes every rule, but the AI disputes "No application fee" with the origination-fee facts,
    # so it gets a full review instead of one-click approval (D-040).
    "loan-04 (07-campaign-variations.xlsx row 7)": {"disputed": "No application fee"},
    "mort-01 (07-campaign-variations.xlsx row 8)": {"rules": {"REG-MORTGAGE-APPROVAL/approval"}},
    "mort-02 (07-campaign-variations.xlsx row 9)": "ready",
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
        new, problems = view.items_from_documents(intake.documents, SAMPLE_DEFAULTS)
        assert not problems
        items += new
    return items


def test_every_ad_in_the_pack_is_covered(llm):
    assert sorted(i.name for i in _items(llm)) == sorted(EXPECT)


@pytest.mark.parametrize("name", list(EXPECT))
def test_demo_upload(llm, name):
    ref = load_reference_data()
    item = next(i for i in _items(llm) if i.name == name)
    # a single upload is checked with the form's settings; a batch with each row's own
    defaults = SAMPLE_DEFAULTS if not item.doc.overrides else None
    run = view.first_review(item, llm, ref, defaults)
    assert run.complete, run.problems
    findings = {f"{r.rule_id}/{r.aspect}" for r in run.review.results if r.outcome is Outcome.FINDING and r.tier == 1}
    questions = {f"{r.rule_id}/{r.aspect}" for r in run.review.by_outcome(Outcome.NEEDS_EVIDENCE)}
    ai = [r.quote for r in run.review.results if r.tier == 2]
    expected = EXPECT[name]
    if expected == "ready":
        assert route(run)[0] is Status.FAST_LANE, (findings, questions, ai, route(run))
        return
    assert expected.get("rules", set()) <= findings, (findings, questions, ai)
    assert expected.get("questions", set()) <= questions, (findings, questions, ai)
    assert all(any(w in q for q in ai) for w in expected.get("ai", [])), ai
    if "disputed" in expected:
        assert route(run)[0] is Status.NEEDS_REVIEW and not run.review.by_outcome(Outcome.FINDING)
        assert any(f.demoted and expected["disputed"] in f.quote for f in run.review.advisory)
    if run.review.by_outcome(Outcome.FINDING):  # "Fix it for me" is recorded too
        assert rewrite(run, {}, llm, ref).status in ("passed", "fallback")


def test_the_zip_matches_the_files():
    """demo-uploads.zip is what reviewers download; it must hold exactly the current files."""
    import zipfile
    with zipfile.ZipFile(PACK / "demo-uploads.zip") as z:
        names = sorted(z.namelist())
        assert names == sorted(p.name for p in PACK.iterdir() if p.suffix not in (".py", ".zip"))
        for name in names:
            assert z.read(name) == (PACK / name).read_bytes(), f"{name} changed: rebuild the zip"
