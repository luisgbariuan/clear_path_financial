"""Stage 3b: the open review (tiers 2 and 3), with a fake model.

Each test hands the pipeline a fake extraction and a fake open review, then
checks what code does with the AI's evidence.
"""

from __future__ import annotations

from datetime import date

import pytest

from clearpath.catalog import resolve_offer
from clearpath.checks import load_reference_data
from clearpath.judge import offer_sheet, same_value
from clearpath.llm import LLMError
from clearpath.models import Asset, CheckType, Outcome, RequestType
from clearpath.pipeline import review_asset
from tests.test_reading import FakeLLM

REF = load_reference_data()

CASH_BACK = Asset(
    asset_id="cb", title="t", channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
    campaign_date=date(2026, 12, 1),
    sections=[
        {"id": "h", "role": "headline", "text": "Earn 2% cash back on every purchase with the ClearPath Everyday Card."},
        {"id": "p", "role": "body", "text": "Move your existing card debt to ClearPath and pay 0% intro APR for 12 months."},
    ],
)

# What extraction returns for CASH_BACK: tier 1 can't judge cash back, so it
# asks for substantiation; the transfer promo is a tier 1 scope finding.
CLAIMS = {"claims": [
    {"claim_id": "c1", "claim_type": "benefit", "description": "2% cash back on purchases",
     "quote": "2% cash back on every purchase", "section_id": "h"},
    {"claim_id": "c2", "claim_type": "promo_apr", "description": "0% intro APR on transferred debt",
     "quote": "pay 0% intro APR for 12 months", "section_id": "p", "applies_to": ["balance_transfers"],
     "scope_quote": "Move your existing card debt",
     "value": {"min": 0, "max": 0, "unit": "percent"}, "duration": {"min": 12, "max": 12, "unit": "months"}},
]}


def _issue(quote="Earn 2% cash back on every purchase", section="h", facts=(("rewards", "none"),),
           rules=("REG-DECEPTION",), suggestion="Remove the cash back claim; the card earns no rewards."):
    return {"quote": quote, "section_id": section, "problem": "The card earns no rewards.",
            "offer_facts": [{"path": p, "value": v} for p, v in facts], "rule_ids": list(rules),
            "suggestion": suggestion}


def _run(*issues, asset=CASH_BACK, claims=CLAIMS):
    return review_asset(asset, FakeLLM(extract=[claims], judge=[{"issues": list(issues)}]), REF)


def _tier2(run):
    return [r for r in run.review.results if r.tier == 2]


# -- the offer sheet -------------------------------------------------------------


def test_offer_sheet_lists_facts_as_citable_lines():
    sheet = offer_sheet(resolve_offer(REF.catalog, "CARD-MAIN", date(2026, 12, 1)))
    assert sheet["rewards"] == "none"
    assert sheet["promos[intro-purchases].applies_to"] == "purchases"
    assert sheet["purchase_apr.max"] == "27.99"
    assert sheet["apr_is_variable"] == "true"


def test_offer_sheet_leaves_out_facts_that_dont_exist():
    """No funding-time fact means no line to cite, so speed claims stay 'needs evidence'."""
    sheet = offer_sheet(resolve_offer(REF.catalog, "LOAN-PERSONAL", date(2026, 12, 1)))
    assert not any(path.startswith("funding_time") for path in sheet)


@pytest.mark.parametrize(("cited", "actual", "same"), [
    ("none", "None", True), ("19.99%", "19.99", True), ("$40,000", "40000", True),
    ("purchases", "purchases", True), ("1%", "none", False), ("19.99", "27.99", False),
])
def test_same_value(cited, actual, same):
    assert same_value(cited, actual) is same


# -- tier 2: every citation verifies ---------------------------------------------------


def test_cash_back_becomes_a_verified_finding_with_no_rule_written():
    run = _run(_issue())
    assert run.complete
    [finding] = _tier2(run)
    assert finding.outcome is Outcome.FINDING and finding.check is CheckType.JUDGMENT
    assert finding.rule_id == "REG-DECEPTION" and finding.quote == "Earn 2% cash back on every purchase"
    assert finding.expected == "rewards = none" and "CARD-MAIN v1" in finding.offer_ref
    # it answers tier 1's request for substantiation on the same words
    assert [(r.rule_id, r.request_type) for r in run.review.superseded] == [
        ("CP-SUBSTANTIATION", RequestType.SUBSTANTIATION)]
    assert not run.review.by_outcome(Outcome.NEEDS_EVIDENCE)
    assert "cash back" in run.review.revision_request


def test_tier2_sorts_after_tier1_findings_and_before_evidence_requests():
    run = _run(_issue())
    groups = [("tier1 finding" if r.tier == 1 else "tier2 finding") if r.outcome is Outcome.FINDING
              else r.outcome.value for r in run.review.results]
    order = ["tier1 finding", "tier2 finding", "needs_evidence", "no_issue"]
    assert groups == sorted(groups, key=order.index) and "tier2 finding" in groups


def test_a_specific_rule_is_preferred_over_the_general_one():
    run = _run(_issue(rules=("REG-DECEPTION", "REG-ACTUAL-TERMS")))
    assert _tier2(run)[0].rule_id == "REG-ACTUAL-TERMS"


# -- tier 3: some citation fails ----------------------------------------------------------


@pytest.mark.parametrize(("issue", "reason"), [
    (_issue(facts=(("rewards", "1% cash back"),)), 'says rewards = "none", not "1% cash back"'),
    (_issue(facts=(("rewards_rate", "0"),)), 'no line "rewards_rate"'),
    (_issue(facts=()), "No offer fact was cited"),
    (_issue(rules=("REG-CASH-BACK",)), 'no policy rule "REG-CASH-BACK"'),
    (_issue(rules=("REG-MORTGAGE-APPROVAL",)), "doesn't apply to credit card offers"),
    (_issue(rules=()), "No policy rule was cited"),
])
def test_a_wrong_or_missing_citation_is_demoted_to_tier3(issue, reason):
    run = _run(issue)
    assert run.complete and not _tier2(run)
    [flag] = run.review.advisory
    assert flag.tier == 3 and any(reason in r for r in flag.unverified)
    # nothing was resolved: tier 1's request for substantiation stays
    assert [r.rule_id for r in run.review.by_outcome(Outcome.NEEDS_EVIDENCE)] == ["CP-SUBSTANTIATION"]
    assert not run.review.superseded


def test_a_missing_fact_cant_be_cited_as_a_contradiction():
    loan = CASH_BACK.model_copy(update={"offer_id": "LOAN-PERSONAL", "sections": [
        CASH_BACK.sections[0].model_copy(update={"text": "Get your money in 24 hours."})]})
    claims = {"claims": [{"claim_id": "c1", "claim_type": "funding_time", "description": "funds in 24 hours",
                          "quote": "money in 24 hours", "section_id": "h",
                          "value": {"min": 24, "max": 24, "unit": "hours"}}]}
    run = _run(_issue(quote="money in 24 hours", facts=(("funding_time", "none"),)), asset=loan, claims=claims)
    assert not _tier2(run) and run.review.advisory[0].tier == 3
    assert run.review.by_outcome(Outcome.NEEDS_EVIDENCE)[0].request_type is RequestType.SUBSTANTIATION


# -- quotes, duplicates, and failures -------------------------------------------------------


def test_an_issue_whose_quote_isnt_in_the_ad_is_dropped():
    run = _run(_issue(quote="Earn 5% cash back at restaurants"))
    assert run.complete and not _tier2(run) and not run.review.advisory
    assert "not in the ad" in run.judgment.dropped[0]


def test_quotes_are_located_in_code_and_stored_from_the_source():
    run = _run(_issue(quote="earn 2% CASH BACK on every purchase", section="p"))
    [finding] = _tier2(run)
    assert finding.quote == "Earn 2% cash back on every purchase" and finding.section_id == "h"


def test_tier1_wins_on_overlapping_words():
    issue = _issue(quote="Move your existing card debt to ClearPath", section="p",
                   facts=(("promos[intro-purchases].applies_to", "purchases"),), rules=("REG-ACTUAL-TERMS",))
    run = _run(issue)
    assert run.review.by_outcome(Outcome.FINDING)  # tier 1's scope finding is there...
    assert not _tier2(run) and not run.review.advisory  # ...so the AI's copy isn't repeated
    assert len(run.review.duplicates) == 1


def test_a_suggestion_with_a_number_not_on_the_offer_sheet_is_replaced():
    run = _run(_issue(suggestion="Say 1.5% cash back instead."))
    assert "1.5%" not in _tier2(run)[0].suggestion
    assert _tier2(run)[0].suggestion.startswith("Remove or correct")


def test_a_failed_open_review_makes_the_run_incomplete():
    run = review_asset(CASH_BACK, FakeLLM(extract=[CLAIMS], judge=[LLMError("timeout")]), REF)
    assert not run.complete and "open review failed" in run.problems[0]
    assert run.review.by_outcome(Outcome.FINDING)  # tier 1 results are still shown
    assert not run.review.advisory and not _tier2(run)


def test_the_open_review_never_sees_tier1_results():
    llm = FakeLLM(extract=[CLAIMS], judge=[{"issues": []}])
    seen = {}
    original = llm.call

    def spy(step, system, user, output_model):
        seen[step] = user
        return original(step, system, user, output_model)

    llm.call = spy
    review_asset(CASH_BACK, llm, REF)
    assert "rewards: none" in seen["judge"] and "REG-DECEPTION" in seen["judge"]
    assert "CP-SUBSTANTIATION" in seen["judge"]  # the policy list, not a result
    assert "needs_evidence" not in seen["judge"] and "c1" not in seen["judge"]


def test_ai_cant_override_a_rule_that_found_no_issue():
    """Understating a rate is fine by policy (tier 1 says no issue); the AI's disagreement is only a flag."""
    loan = CASH_BACK.model_copy(update={"offer_id": "LOAN-PERSONAL", "sections": [
        CASH_BACK.sections[0].model_copy(update={"text": "Rates as low as 9.99% APR."})]})
    claims = {"claims": [{"claim_id": "c1", "claim_type": "ongoing_apr", "description": "APR from 9.99%",
                          "quote": "Rates as low as 9.99% APR", "section_id": "h",
                          "value": {"min": 9.99, "max": 9.99, "unit": "percent", "qualifier": "as_low_as"}}]}
    run = _run(_issue(quote="as low as 9.99%", facts=(("apr.min", "7.99"),), rules=("REG-ACTUAL-TERMS",)),
               asset=loan, claims=claims)
    assert not _tier2(run) and not run.review.by_outcome(Outcome.FINDING)
    [flag] = run.review.advisory
    assert "found no issue" in flag.unverified[0]
    assert flag.demoted


def test_a_rule_that_passed_a_different_fact_does_not_silence_the_ai():
    """"Get the full $25,000" names an amount the loan offers, so the amount check passes. The AI's point
    is about another fact (the fee comes out of the proceeds), which that check never looked at, so its
    finding stands. Before, any rule pass on the same words demoted it: the cause of the holdout miss."""
    loan = CASH_BACK.model_copy(update={"offer_id": "LOAN-PERSONAL", "sections": [
        CASH_BACK.sections[0].model_copy(update={"text": "Get the full $25,000 deposited in your account."})]})
    claims = {"claims": [{"claim_id": "c1", "claim_type": "loan_amount", "description": "a $25,000 loan",
                          "quote": "Get the full $25,000 deposited in your account", "section_id": "h",
                          "value": {"min": 25000, "max": 25000, "unit": "usd"}}]}
    run = _run(_issue(quote="Get the full $25,000 deposited in your account.", rules=("REG-ACTUAL-TERMS",),
                      facts=(("origination_fee_pct.min", "1"), ("origination_fee_deducted_from_proceeds", "true")),
                      suggestion=None), asset=loan, claims=claims)
    [finding] = _tier2(run)
    assert finding.outcome is Outcome.FINDING and not run.review.advisory
    amount = next(r for r in run.review.results if r.tier == 1)
    assert amount.outcome is Outcome.NO_ISSUE and amount.compared == ["amount_usd"]
