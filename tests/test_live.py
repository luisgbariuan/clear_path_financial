"""Stage 3a: the acceptance scenarios end to end, with model extraction.

By default these REPLAY recorded model responses (recordings/), so they
run offline, free, and deterministically. To re-record against the live API:

    CLEARPATH_RECORD=1 pytest tests/test_live.py

Recording only calls the API for requests that have no recording yet; delete
a step's folder (e.g. recordings/judge) to re-record it from scratch.

Expected results ignore claim ids (they vary run to run). A scenario passes
when every expected tier 1 finding / needs-evidence result appears and no
unexpected tier 1 FINDING does. Extra needs-evidence results are allowed.
Tier 1 results a tier 2 finding superseded still count as produced.

Tier 2 (the open review): `tier2` lists words each expected tier 2 finding's
quote must contain. Any other tier 2 finding fails the scenario, so every
scenario also guards against false verified findings.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from clearpath.checks import load_reference_data
from clearpath.llm import LLM, Mode
from clearpath.models import Asset, Outcome
from clearpath.rewrite import rewrite
from clearpath import view
from clearpath.ingest import ingest
from clearpath.pipeline import AssetDefaults, document_defaults, review_asset, review_document, review_text

HERE = Path(__file__).parent
RECORDINGS = HERE.parent / "recordings"
SCENARIOS = yaml.safe_load((HERE / "scenarios.yaml").read_text(encoding="utf-8"))
LIVE = yaml.safe_load((HERE / "live_scenarios.yaml").read_text(encoding="utf-8"))
DEFAULTS = SCENARIOS["defaults"]


@pytest.fixture(scope="module")
def llm():
    mode = Mode.RECORD if os.environ.get("CLEARPATH_RECORD") == "1" else Mode.REPLAY
    return LLM(mode=mode, recordings=RECORDINGS)


@pytest.fixture(scope="module")
def ref():
    return load_reference_data()


def _asset(s: dict) -> Asset:
    meta = DEFAULTS | {k: s[k] for k in DEFAULTS if k in s}
    return Asset(asset_id=s["name"], title=s["name"],
                 sections=[{"id": i, "role": r, "text": t} for i, r, t in s["sections"]], **meta)


def _check(run, expected_rows, tier2=()):
    assert run.complete, f"incomplete review: {run.problems}"
    tier1 = [r for r in run.review.results if r.tier == 1] + run.review.superseded
    got = {(r.rule_id, r.aspect, r.outcome.value, r.request_type.value if r.request_type else None)
           for r in tier1 if r.outcome is not Outcome.NO_ISSUE}
    expected = {tuple(e) for e in expected_rows}
    detail = "\n".join(f"  t{r.tier} {r.outcome.value}: {r.rule_id}/{r.aspect} on {r.quote!r}: {r.message}"
                       for r in run.review.results)
    detail += "".join(f"\n  t3 advisory on {f.quote!r}: {f.problem} | {f.unverified}" for f in run.review.advisory)
    claims = "\n".join(f"  {c.claim_type.value} {c.applies_to} {c.quote!r}" for c in run.extraction.claims)
    missing = expected - got
    unexpected_findings = {g for g in got - expected if g[2] == "finding"}
    found2 = [r.quote for r in run.review.results if r.tier == 2]
    missing2 = [w for w in tier2 if not any(w in q for q in found2)]
    unexpected2 = [q for q in found2 if not any(w in q for w in tier2)]
    assert not missing and not unexpected_findings and not missing2 and not unexpected2, (
        f"\nmissing: {missing}\nunexpected findings: {unexpected_findings}"
        f"\nmissing tier 2: {missing2}\nunexpected tier 2: {unexpected2}"
        f"\nclaims:\n{claims}\nresults:\n{detail}")


@pytest.mark.parametrize("scenario", SCENARIOS["scenarios"], ids=lambda s: s["name"])
def test_acceptance_scenarios_with_live_extraction(llm, ref, scenario):
    optional = {tuple(o) for o in scenario.get("live_optional", [])}
    expected = [[rule, aspect, outcome, req] for rule, aspect, _cid, outcome, req in scenario["expect"]
                if (rule, aspect, outcome, req) not in optional]
    _check(review_asset(_asset(scenario), llm, ref), expected, scenario.get("tier2", []))


@pytest.mark.parametrize("scenario", LIVE["scenarios"], ids=lambda s: s["name"])
def test_unseen_wording(llm, ref, scenario):
    _check(review_asset(_asset(scenario), llm, ref), scenario["expect"], scenario.get("tier2", []))


@pytest.mark.parametrize("scenario", LIVE["pasted"], ids=lambda s: s["name"])
def test_pasted_copy_is_segmented_then_reviewed(llm, ref, scenario):
    run = review_text(scenario["text"], asset_id=scenario["name"], title=scenario["name"],
                      channel="landing_page", completeness="complete", offer_id="CARD-MAIN",
                      campaign_date=DEFAULTS["campaign_date"], llm=llm, ref=ref)
    assert not run.segmentation_fallback, run.problems
    _check(run, scenario["expect"], scenario.get("tier2", []))


# -- Stage 4: sample files, from upload to review ---------------------------------------
# The same card ad in every format: the follow-on APR is only in a footnote
# (tier 1 finding), and the headline implies transfers get 0% (tier 2).

SAMPLES = HERE.parent / "samples"
SAMPLE_DEFAULTS = AssetDefaults(channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                                campaign_date=DEFAULTS["campaign_date"])
FOOTNOTE_FINDING = [["REG-PROMO-DISCLOSURE", "follow_on_terms", "finding", None]]
SCOPE_FINDING = ["REG-ACTUAL-TERMS", "scope", "finding", None]
SAMPLE_CASES = [
    # file, document within it, fidelity, expected tier 1, expected tier 2 quote words
    ("ad.txt", 0, "exact", FOOTNOTE_FINDING, ["Move your existing card debt"]),
    ("ad.md", 0, "exact", FOOTNOTE_FINDING, ["Move your existing card debt"]),
    ("ad.html", 0, "exact", FOOTNOTE_FINDING, ["Move your existing card debt"]),
    ("ad.docx", 0, "exact", FOOTNOTE_FINDING, ["Move your existing card debt"]),
    ("ad.pptx", 0, "exact", FOOTNOTE_FINDING, ["Move your existing card debt"]),
    ("ad.pdf", 0, "exact", FOOTNOTE_FINDING, ["Move your existing card debt"]),
    # On the two transcribed copies, extraction itself records the headline's implied promise (0% on
    # moved debt), so the same problem arrives as a rule finding (scope) instead of a verified AI one.
    ("ad-scanned.pdf", 0, "transcribed", [SCOPE_FINDING, *FOOTNOTE_FINDING], []),
    ("ad.png", 0, "transcribed", [SCOPE_FINDING, *FOOTNOTE_FINDING], []),
    # The subject "Your 0% intro APR is waiting": the rate check passes, and the AI adds that "your ... is
    # waiting" implies pre-approval, citing that this is not a firm offer. The rule looked at the rate,
    # not at approval, so the AI's finding stands (before the override rule was narrowed, it was demoted).
    ("campaign.eml", 0, "exact", [], ["2% cash back", "Your 0% intro APR is waiting"]),
    ("campaign.eml", 1, "exact", FOOTNOTE_FINDING, ["Move your existing card debt"]),
]


@pytest.mark.parametrize(("file", "index", "fidelity", "expect", "tier2"), SAMPLE_CASES,
                         ids=[f"{c[0]}[{c[1]}]" for c in SAMPLE_CASES])
def test_sample_files_from_upload_to_review(llm, ref, file, index, fidelity, expect, tier2):
    intake = ingest([(file, (SAMPLES / file).read_bytes())], llm)
    assert not intake.problems, intake.problems
    doc = intake.documents[index]
    run = review_document(doc, SAMPLE_DEFAULTS, llm, ref)
    assert run.asset.fidelity.value == fidelity and run.asset.source == doc.name
    assert not run.segmentation_fallback, run.problems
    _check(run, expect, tier2)


# The 10-row spreadsheet sample, each row reviewed as the review screen sends it
# (row metadata merged into the defaults). Expected tier 1 results per row; no
# tier 2 findings on any row.
SHEET_EXPECT = {
    "aff-01": [],
    "aff-02": [["REG-ACTUAL-TERMS", "scope", "finding", None], FOOTNOTE_FINDING[0]],
    "soc-01": [FOOTNOTE_FINDING[0], ["REG-ACTUAL-TERMS", "scope", "needs_evidence", "clarification"]],
    "em-01": [],
    "em-02": [["REG-ACTUAL-TERMS", "value", "finding", None], ["REG-ACTUAL-TERMS", "fees", "finding", None]],
    # "Get funded by tomorrow.": a funding-speed claim that needs proof. (An earlier recording also read
    # it as implying approval; this one doesn't. Model variance.)
    "dis-01": [["CP-SUBSTANTIATION", "substantiation", "needs_evidence", "substantiation"]],
    "lp-01": [["CP-SUBSTANTIATION", "substantiation", "needs_evidence", "substantiation"]],
    "lp-02": [["REG-MORTGAGE-APPROVAL", "approval", "finding", None], ["CP-APPROVAL-LANGUAGE", "approval", "finding", None]],
    "aff-03": [],
    "soc-02": [],  # offer v2 (2027): transfers covered, follow-on APR in the same paragraph
}


def test_spreadsheet_rows_from_upload_to_review(llm, ref):
    intake = ingest([("variations.xlsx", (SAMPLES / "variations.xlsx").read_bytes())], llm)
    assert [d.overrides["asset_id"] for d in intake.documents] == list(SHEET_EXPECT)
    for doc in intake.documents:
        merged = document_defaults(doc, SAMPLE_DEFAULTS)
        doc = doc.model_copy(update={"overrides": {k: v for k, v in doc.overrides.items() if k in ("asset_id", "title")}})
        _check(review_document(doc, merged, llm, ref), SHEET_EXPECT[doc.overrides["asset_id"]])


# -- Stage 5b: verified rewrites ------------------------------------------------------------
# Every ad with findings among the samples. The card demo must pass; for the
# rest the test pins the invariants (a passing draft re-reviews clean; a failed
# one falls back to the template) and the recorded outcome, which feeds the eval.

def _sheet_row(llm, asset_id):
    intake = ingest([("variations.xlsx", (SAMPLES / "variations.xlsx").read_bytes())], llm)
    doc = next(d for d in intake.documents if d.overrides["asset_id"] == asset_id)
    merged = document_defaults(doc, SAMPLE_DEFAULTS)
    doc = doc.model_copy(update={"overrides": {k: v for k, v in doc.overrides.items() if k in ("asset_id", "title")}})
    return lambda llm, ref: review_document(doc, merged, llm, ref)


def _sample_doc(file, index=0):
    def run(llm, ref):
        doc = ingest([(file, (SAMPLES / file).read_bytes())], llm).documents[index]
        return review_document(doc, SAMPLE_DEFAULTS, llm, ref)
    return run


REWRITE_CASES = {
    "card demo": lambda llm, ref: review_asset(view.load_preset(SAMPLES / "card-demo.yaml").asset, llm, ref),
    "ad.txt (footnoted follow-on APR)": _sample_doc("ad.txt"),
    "campaign.eml (approval subject, cash back)": _sample_doc("campaign.eml"),
    "row aff-02 (transfer promo)": "aff-02",
    "row soc-01 (no follow-on APR)": "soc-01",
    "row em-02 (5.99%, no fees)": "em-02",
    "row lp-02 (already approved)": "lp-02",
}
REWRITE_EXPECT = {"card demo": "passed"}


@pytest.mark.parametrize("case", list(REWRITE_CASES))
def test_rewrites_pass_re_review_or_fall_back(llm, ref, case):
    make = REWRITE_CASES[case]
    make = _sheet_row(llm, make) if isinstance(make, str) else make
    run = make(llm, ref)
    assert run.complete and run.review.by_outcome(Outcome.FINDING)
    result = rewrite(run, {}, llm, ref)
    if case in REWRITE_EXPECT:
        assert result.status == REWRITE_EXPECT[case], [a.failures for a in result.attempts]
    if result.status == "passed":
        rerun = result.passed.run
        assert rerun.complete and not rerun.review.by_outcome(Outcome.FINDING)
    else:
        assert result.status == "fallback" and result.template and all(a.failures for a in result.attempts)
