"""Stage 3a: the acceptance scenarios end to end, with model extraction.

By default these REPLAY recorded model responses (tests/recordings), so they
run offline, free, and deterministically. To re-record against the live API:

    CLEARPATH_RECORD=1 pytest tests/test_live.py

Expected results ignore claim ids (they vary run to run). A scenario passes
when every expected finding / needs-evidence result appears and no
unexpected FINDING does. Extra needs-evidence results are allowed but listed.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from clearpath.checks import load_reference_data
from clearpath.llm import LLM, Mode
from clearpath.models import Asset, Outcome
from clearpath.pipeline import review_asset, review_text

HERE = Path(__file__).parent
RECORDINGS = HERE / "recordings"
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


def _check(run, expected_rows):
    assert run.complete, f"incomplete review: {run.problems}"
    got = {(r.rule_id, r.aspect, r.outcome.value, r.request_type.value if r.request_type else None)
           for r in run.review.results if r.outcome is not Outcome.NO_ISSUE}
    expected = {tuple(e) for e in expected_rows}
    detail = "\n".join(f"  {r.outcome.value}: {r.rule_id}/{r.aspect} on {r.quote!r}: {r.message}"
                       for r in run.review.results)
    claims = "\n".join(f"  {c.claim_type.value} {c.applies_to} {c.quote!r}" for c in run.extraction.claims)
    missing = expected - got
    unexpected_findings = {g for g in got - expected if g[2] == "finding"}
    assert not missing and not unexpected_findings, (
        f"\nmissing: {missing}\nunexpected findings: {unexpected_findings}\nclaims:\n{claims}\nresults:\n{detail}")


@pytest.mark.parametrize("scenario", SCENARIOS["scenarios"], ids=lambda s: s["name"])
def test_acceptance_scenarios_with_live_extraction(llm, ref, scenario):
    optional = {tuple(o) for o in scenario.get("live_optional", [])}
    expected = [[rule, aspect, outcome, req] for rule, aspect, _cid, outcome, req in scenario["expect"]
                if (rule, aspect, outcome, req) not in optional]
    _check(review_asset(_asset(scenario), llm, ref), expected)


@pytest.mark.parametrize("scenario", LIVE["scenarios"], ids=lambda s: s["name"])
def test_unseen_wording(llm, ref, scenario):
    _check(review_asset(_asset(scenario), llm, ref), scenario["expect"])


@pytest.mark.parametrize("scenario", LIVE["pasted"], ids=lambda s: s["name"])
def test_pasted_copy_is_segmented_then_reviewed(llm, ref, scenario):
    run = review_text(scenario["text"], asset_id=scenario["name"], title=scenario["name"],
                      channel="landing_page", completeness="complete", offer_id="CARD-MAIN",
                      campaign_date=DEFAULTS["campaign_date"], llm=llm, ref=ref)
    assert not run.segmentation_fallback, run.problems
    _check(run, scenario["expect"])
