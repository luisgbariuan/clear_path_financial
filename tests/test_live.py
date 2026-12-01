"""Stage 3a: the acceptance scenarios end to end, with model extraction.

By default these REPLAY recorded model responses (tests/recordings), so they
run offline, free, and deterministically. To re-record against the live API:

    CLEARPATH_RECORD=1 pytest tests/test_live.py

Recording only calls the API for requests that have no recording yet; delete
a step's folder (e.g. tests/recordings/judge) to re-record it from scratch.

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
