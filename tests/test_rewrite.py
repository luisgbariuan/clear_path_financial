"""Stage 5b: verified rewrites, with a fake model."""

from __future__ import annotations

from datetime import date

from clearpath import view
from clearpath.checks import load_reference_data
from clearpath.llm import LLMError
from clearpath.models import Asset, Flag, Outcome
from clearpath.pipeline import review_asset
from clearpath.rewrite import rewrite, targets
from tests.test_reading import FakeLLM

REF = load_reference_data()
ORIGINAL = "Move your existing card debt to ClearPath and pay 0% intro APR for 12 months."
FIXED = ("Pay 0% intro APR on new purchases for 12 months with ClearPath. "
         "After that, a 19.99%–27.99% variable purchase APR applies.")
ASSET = Asset(asset_id="demo", title="t", channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
              campaign_date=date(2026, 12, 1), sections=[
                  {"id": "headline", "role": "headline", "text": ORIGINAL},
                  {"id": "cta", "role": "cta", "text": "Apply now"}])

PROMO_BT = {"claim_id": "c1", "claim_type": "promo_apr", "description": "0% on moved debt",
            "quote": "pay 0% intro APR for 12 months", "section_id": "headline", "applies_to": ["balance_transfers"],
            "scope_quote": "Move your existing card debt", "value": {"min": 0, "max": 0, "unit": "percent"},
            "duration": {"min": 12, "max": 12, "unit": "months"}}
PROMO_PURCHASES = PROMO_BT | {"quote": "Pay 0% intro APR on new purchases for 12 months", "applies_to": ["purchases"],
                              "scope_quote": "on new purchases"}
FOLLOW_ON = {"claim_id": "c2", "claim_type": "ongoing_apr", "description": "APR after the promo",
             "quote": "After that, a 19.99%–27.99% variable purchase APR applies.", "section_id": "headline",
             "applies_to": ["purchases"], "value": {"min": 19.99, "max": 27.99, "unit": "percent", "qualifier": "range"}}
CLEAN = {"claims": [PROMO_PURCHASES, FOLLOW_ON]}
NO_ISSUES = {"issues": []}


def _original_run():
    return review_asset(ASSET, FakeLLM(extract=[{"claims": [PROMO_BT]}], judge=[NO_ISSUES]), REF)


def _draft(text, section="headline"):
    return {"paragraphs": [{"section_id": section, "text": text}], "summary": "Scoped the promo to purchases."}


def test_a_draft_that_passes_re_review_is_offered():
    llm = FakeLLM(rewrite=[_draft(FIXED)], extract=[CLEAN], judge=[NO_ISSUES])
    result = rewrite(_original_run(), {}, llm, REF)
    assert result.status == "passed" and len(result.attempts) == 1
    draft = result.passed.draft
    assert draft.section("headline").text == FIXED and draft.section("cta").text == "Apply now"
    assert not result.passed.run.review.by_outcome(Outcome.FINDING)
    assert llm.calls.count("rewrite") == 1


def test_a_made_up_number_is_rejected_before_re_review_then_retried():
    wrong = FIXED.replace("19.99%", "17.99%")
    llm = FakeLLM(rewrite=[_draft(wrong), _draft(FIXED)], extract=[CLEAN], judge=[NO_ISSUES])
    result = rewrite(_original_run(), {}, llm, REF)
    assert result.status == "passed" and len(result.attempts) == 2
    assert "17.99" in result.attempts[0].failures[0] and result.attempts[0].run is None  # never re-reviewed
    assert llm.calls.count("extract") == 1


def test_a_draft_that_keeps_a_problem_twice_falls_back_to_the_template():
    still_bt = "Move your existing card debt to ClearPath and pay 0% intro APR for 12 months. After that, " \
               "a 19.99%–27.99% variable purchase APR applies."
    claims = {"claims": [PROMO_BT, FOLLOW_ON]}
    llm = FakeLLM(rewrite=[_draft(still_bt), _draft(still_bt)], extract=[claims, claims], judge=[NO_ISSUES, NO_ISSUES])
    result = rewrite(_original_run(), {}, llm, REF)
    assert result.status == "fallback" and len(result.attempts) == 2
    assert all(any("Still a finding (REG-ACTUAL-TERMS)" in f for f in a.failures) for a in result.attempts)
    assert result.template.startswith("Template fixes (the automatic rewrite didn't pass re-review)")
    assert "purchases" in result.template  # the tier 1 template, grounded in the offer


def test_the_retry_is_told_why_the_first_draft_failed():
    seen = []
    llm = FakeLLM(rewrite=[_draft(FIXED.replace("19.99%", "17.99%")), _draft(FIXED)], extract=[CLEAN], judge=[NO_ISSUES])
    original = llm.call

    def spy(step, system, user, output_model):
        if step == "rewrite":
            seen.append(user)
        return original(step, system, user, output_model)

    llm.call = spy
    rewrite(_original_run(), {}, llm, REF)
    assert "<why_it_failed>" not in seen[0] and "17.99" in seen[1] and "<why_it_failed>" in seen[1]


def test_a_new_evidence_request_fails_the_draft():
    """A draft must not create work: here it adds an unsupported speed claim."""
    speedy = FIXED + " Approval in minutes."
    claims = {"claims": [PROMO_PURCHASES, FOLLOW_ON, {"claim_id": "c3", "claim_type": "decision_time",
              "description": "fast approval", "quote": "Approval in minutes.", "section_id": "headline"}]}
    llm = FakeLLM(rewrite=[_draft(speedy), _draft(FIXED)], extract=[claims, CLEAN], judge=[NO_ISSUES, NO_ISSUES])
    result = rewrite(_original_run(), {}, llm, REF)
    assert any("New evidence request (CP-SUBSTANTIATION)" in f for f in result.attempts[0].failures)
    assert result.status == "passed" and len(result.attempts) == 2


def test_new_ai_flags_dont_block_a_draft():
    flag = {"quote": "with ClearPath", "section_id": "headline", "problem": "Tone.", "offer_facts": [],
            "rule_ids": [], "suggestion": None}
    llm = FakeLLM(rewrite=[_draft(FIXED)], extract=[CLEAN], judge=[{"issues": [flag]}])
    result = rewrite(_original_run(), {}, llm, REF)
    assert result.status == "passed" and len(result.passed.run.review.advisory) == 1


def test_only_paragraphs_with_problems_may_change_and_each_stays_one_paragraph():
    bad = {"paragraphs": [{"section_id": "cta", "text": "Apply in minutes"},
                          {"section_id": "headline", "text": "Pay 0% intro APR.\n\nAfter that, 19.99%."}],
           "summary": "x"}
    llm = FakeLLM(rewrite=[bad, _draft(FIXED)], extract=[CLEAN], judge=[NO_ISSUES])
    result = rewrite(_original_run(), {}, llm, REF)
    failures = " ".join(result.attempts[0].failures)
    assert "Changed paragraph cta" in failures and "split into several paragraphs" in failures


def test_dismissed_findings_are_not_targets_and_may_remain():
    run = _original_run()
    scope = next(r for r in run.review.results if r.aspect == "scope")
    decisions = {view.result_key(scope): view.Decision(status="dismissed", reason="approved exception")}
    assert [t.problem for t in targets(run, decisions)] == [
        r.message for r in run.review.by_outcome(Outcome.FINDING) if r.aspect != "scope"]
    # keeps the transfer wording, so the follow-on APR must be the transfer APR
    keeps_scope = "Move your existing card debt to ClearPath and pay 0% intro APR for 12 months. After that, " \
                  "a 19.99%–27.99% variable APR applies to balance transfers."
    bt_follow_on = FOLLOW_ON | {"quote": "After that, a 19.99%–27.99% variable APR applies to balance transfers.",
                                "applies_to": ["balance_transfers"]}
    llm = FakeLLM(rewrite=[_draft(keeps_scope)], extract=[{"claims": [PROMO_BT, bt_follow_on]}], judge=[NO_ISSUES])
    assert rewrite(run, decisions, llm, REF).status == "passed"  # the remaining scope finding was dismissed


def test_confirmed_ai_points_become_targets_and_unconfirmed_ones_dont():
    run = _original_run()
    flag = Flag(tier=3, quote="Move your existing card debt", section_id="headline", match="exact", problem="P")
    review = run.review.model_copy(update={"advisory": [flag]})
    run = run.model_copy(update={"review": review})
    assert "P" not in [t.problem for t in targets(run, {})]
    confirmed = {view.flag_key(flag): view.Decision(status="confirmed")}
    assert "P" in [t.problem for t in targets(run, confirmed)]


def test_nothing_to_fix_makes_no_calls():
    fixed = ASSET.model_copy(update={"sections": [ASSET.sections[0].model_copy(update={"text": FIXED}), ASSET.sections[1]]})
    clean_run = review_asset(fixed, FakeLLM(extract=[CLEAN], judge=[NO_ISSUES]), REF)
    assert clean_run.complete
    llm = FakeLLM()
    assert rewrite(clean_run, {}, llm, REF).status == "nothing_to_fix" and llm.calls == []


def test_a_failed_rewrite_call_falls_back():
    llm = FakeLLM(rewrite=[LLMError("timeout"), LLMError("timeout")])
    result = rewrite(_original_run(), {}, llm, REF)
    assert result.status == "fallback" and "rewrite call failed" in result.attempts[0].failures[0]


def test_a_paragraph_whose_claim_cant_be_true_can_be_deleted():
    run = _original_run()
    cash_back = Asset.model_validate(ASSET.model_dump() | {"sections": [
        *ASSET.model_dump()["sections"], {"id": "perk", "role": "body", "text": "Earn 2% cash back."}]})
    flag = Flag(tier=2, quote="Earn 2% cash back.", section_id="perk", match="exact", problem="No rewards.")
    run = run.model_copy(update={"asset": cash_back, "review": run.review.model_copy(update={"duplicates": [flag]})})
    added = {view.also_noted_key(flag): view.Decision(status="confirmed")}
    draft = {"paragraphs": [{"section_id": "headline", "text": FIXED}, {"section_id": "perk", "text": ""}],
             "summary": "Removed the cash back line."}
    result = rewrite(run, added, FakeLLM(rewrite=[draft], extract=[CLEAN], judge=[NO_ISSUES]), REF)
    assert result.status == "passed" and [s.id for s in result.passed.draft.sections] == ["headline", "cta"]


def test_deleting_the_whole_ad_is_not_a_fix():
    llm = FakeLLM(rewrite=[_draft(""), _draft("")])
    single = ASSET.model_copy(update={"sections": ASSET.sections[:1]})
    run = _original_run().model_copy(update={"asset": single})
    result = rewrite(run, {}, llm, REF)
    assert result.status == "fallback" and "deleted the whole ad" in result.attempts[0].failures[0]
