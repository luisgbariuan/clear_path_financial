"""Stage 2: deterministic checks on hand-written claims (no LLM)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from clearpath.checks import compare, load_reference_data, review
from clearpath.models import Asset, Claim, Outcome, Range, Value

SCENARIOS = yaml.safe_load((Path(__file__).parent / "scenarios.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ref():
    return load_reference_data()


def build(scenario: dict) -> tuple[Asset, list[Claim]]:
    meta = SCENARIOS["defaults"] | {k: scenario[k] for k in SCENARIOS["defaults"] if k in scenario}
    asset = Asset(
        asset_id=scenario["name"], title=scenario["name"],
        sections=[{"id": i, "role": role, "text": text} for i, role, text in scenario["sections"]],
        **meta,
    )
    claims = [Claim(claim_id=f"c{n}", **c) for n, c in enumerate(scenario["claims"], 1)]
    return asset, claims


@pytest.mark.parametrize("scenario", SCENARIOS["scenarios"], ids=lambda s: s["name"])
def test_scenario(ref, scenario):
    asset, claims = build(scenario)
    result = review(asset, claims, ref)
    assert result.needs_info is None

    actual = {
        (r.rule_id, r.aspect, r.claim_id, r.outcome.value, r.request_type.value if r.request_type else None)
        for r in result.results if r.outcome is not Outcome.NO_ISSUE
    }
    expected = {tuple(e) for e in scenario["expect"]}
    assert actual == expected, "\n" + "\n".join(f"{r.outcome}: {r.rule_id}/{r.aspect} — {r.message}" for r in result.results)

    no_issue = {(r.rule_id, r.aspect, r.claim_id) for r in result.results if r.outcome is Outcome.NO_ISSUE}
    for e in scenario.get("expect_no_issue", []):
        assert tuple(e) in no_issue, f"expected no_issue for {e}"


@pytest.mark.parametrize("scenario", SCENARIOS["scenarios"], ids=lambda s: s["name"])
def test_fixture_quotes_are_verbatim(scenario):
    """Keep the hand-written claims honest: every quote must be in its section."""
    asset, claims = build(scenario)
    for c in claims:
        assert c.quote in asset.section(c.section_id).text, f"{c.claim_id}: {c.quote!r}"
        if c.scope_quote:
            assert any(c.scope_quote in s.text for s in asset.sections), c.scope_quote


# -- every claim gets an outcome; findings come first -----------------------


@pytest.mark.parametrize("scenario", SCENARIOS["scenarios"], ids=lambda s: s["name"])
def test_every_claim_has_a_result_and_findings_come_first(ref, scenario):
    asset, claims = build(scenario)
    results = review(asset, claims, ref).results
    assert {c.claim_id for c in claims} <= {r.claim_id for r in results}
    ranks = [{"finding": 0, "needs_evidence": 1, "no_issue": 2}[r.outcome.value] for r in results]
    assert ranks == sorted(ranks)


def test_findings_cite_offer_facts_and_suggest_a_fix(ref):
    asset, claims = build(SCENARIOS["scenarios"][0])
    findings = review(asset, claims, ref).by_outcome(Outcome.FINDING)
    scope = next(f for f in findings if f.aspect == "scope")
    assert scope.quote == "Move your existing card debt"
    assert scope.offer_ref == "CARD-MAIN v1 · promos[intro-purchases].applies_to"
    assert "purchases only" in scope.expected
    follow_on = next(f for f in findings if f.aspect == "follow_on_terms")
    assert follow_on.sections_checked == ["headline"]
    assert "19.99%–27.99% variable purchase APR" in follow_on.suggestion
    assert all(f.suggestion for f in findings)


def test_revision_request_combines_findings(ref):
    asset, claims = build(SCENARIOS["scenarios"][0])
    text = review(asset, claims, ref).revision_request
    assert text.startswith("Please revise this asset")
    assert text.count("Required change") == 2


def test_unresolvable_offer_returns_needs_info(ref):
    asset, claims = build(SCENARIOS["scenarios"][0])
    old = asset.model_copy(update={"campaign_date": date(2025, 6, 1)})
    result = review(old, claims, ref)
    assert result.needs_info is not None and result.results == []


def test_duplicate_claims_on_same_words_are_merged(ref):
    asset, claims = build(next(s for s in SCENARIOS["scenarios"] if s["name"] == "already approved misstates the stage"))
    doubled = claims + [claims[0].model_copy(update={"claim_id": "c2"})]
    results = review(asset, doubled, ref).results
    keys = [(r.rule_id, r.aspect, r.quote) for r in results]
    assert len(keys) == len(set(keys))


# -- the generic comparator -------------------------------------------------

APR = Range(min=19.99, max=27.99, unit="percent")


@pytest.mark.parametrize(
    ("stated", "ok"),
    [
        ({"min": 19.99, "max": 27.99, "qualifier": "range"}, True),
        ({"min": 17.99, "max": 27.99, "qualifier": "range"}, False),
        ({"min": 17.99, "qualifier": "as_low_as"}, False),  # floor not available
        ({"min": 19.99, "qualifier": "as_low_as"}, True),
        ({"min": 21.99, "qualifier": "as_low_as"}, True),  # understating is true
        ({"min": 19.99, "max": 19.99}, False),  # one rate implies everyone gets it
        ({"max": 27.99, "qualifier": "up_to"}, True),
        ({"max": 29.99, "qualifier": "up_to"}, False),
    ],
)
def test_compare_against_a_range(stated, ok):
    assert compare(Value(unit="percent", **stated), APR).ok is ok


def test_compare_single_value_offer():
    zero = Range(min=0, max=0, unit="usd")
    assert compare(Value(min=0, max=0, unit="usd"), zero).ok is True
    assert compare(Value(min=25, max=25, unit="usd"), zero).ok is False


def test_compare_refuses_mismatched_units():
    result = compare(Value(min=500, max=500, unit="usd"), APR)
    assert result.ok is None and "usd" in result.detail


def test_compare_assumes_offer_unit_when_ad_gives_none():
    assert compare(Value(min=Decimal("19.99"), qualifier="as_low_as"), APR).ok is True


# -- check configuration lives in data and is validated ----------------------


def test_field_map_rejects_unknown_offer_fields():
    from pydantic import ValidationError

    from clearpath.checks import load_field_map
    from clearpath.models import ClaimFieldMap

    data = load_field_map().model_dump(mode="json")
    data["mappings"][0]["field"] = "purchase_aprr"
    with pytest.raises(ValidationError, match="no field 'purchase_aprr'"):
        ClaimFieldMap.model_validate(data)


def test_disclosure_rules_need_a_disclosure_spec():
    from pydantic import ValidationError

    from clearpath.catalog import load_policies
    from clearpath.models import PolicyRule

    rule = load_policies().rule("REG-PROMO-DISCLOSURE").model_dump(mode="json")
    rule["disclosure"] = None
    with pytest.raises(ValidationError, match="disclosure spec is required"):
        PolicyRule.model_validate(rule)


def test_approval_scope_rules_need_a_scope_spec():
    from pydantic import ValidationError

    from clearpath.catalog import load_policies
    from clearpath.models import PolicyRule

    rule = load_policies().rule("CP-APPROVAL-LANGUAGE").model_dump(mode="json")
    rule["scope"] = None
    with pytest.raises(ValidationError, match="need a scope spec"):
        PolicyRule.model_validate(rule)


def test_a_single_amount_inside_the_range_is_an_example_not_a_promise():
    from clearpath.models import Value, UsdRange
    offer = UsdRange(min=2000, max=40000, unit="usd")
    assert compare(Value(min=25000, max=25000, unit="usd"), offer, single_value_ok=True).ok
    assert not compare(Value(min=50000, max=50000, unit="usd"), offer, single_value_ok=True).ok
    assert not compare(Value(min=25000, max=25000, unit="usd"), offer).ok  # rates keep the strict reading


@pytest.mark.parametrize(("offer_id", "claim", "outcome"), [
    # found on the holdout: "Prequalify with no credit check." passed because the "no" was ignored
    ("MORTGAGE-PREQUAL", {"claim_type": "credit_check", "negated": True, "quote": "no credit check"}, "finding"),
    ("MORTGAGE-PREQUAL", {"claim_type": "credit_check", "quote": "a soft credit check"}, "no_issue"),
    ("LOAN-PERSONAL", {"claim_type": "fee", "fee_kind": "prepayment", "negated": True,
                       "quote": "no prepayment penalty"}, "no_issue"),
    ("LOAN-PERSONAL", {"claim_type": "fee", "fee_kind": "prepayment", "quote": "a prepayment penalty"}, "finding"),
    ("CARD-MAIN", {"claim_type": "benefit", "applies_to": ["balance_transfers"], "negated": True,
                   "quote": "no balance transfers"}, "finding"),
])
def test_negated_claims_against_non_numeric_facts(offer_id, claim, outcome):
    from datetime import date
    from clearpath.models import Asset, Claim
    asset = Asset(asset_id="a", title="t", channel="landing_page", completeness="complete", offer_id=offer_id,
                  campaign_date=date(2026, 12, 1), sections=[{"id": "p1", "role": "body", "text": claim["quote"]}])
    c = Claim(claim_id="c1", description="d", section_id="p1", **claim)
    results = [r for r in review(asset, [c], load_reference_data()).results if r.aspect == "fact"]
    assert [r.outcome.value for r in results] == [outcome]


# -- a sentence that says where a promotion does NOT apply ------------------------------------

HONEST = ("0% intro APR on purchases for 12 months. After that, a 19.99%–27.99% variable purchase APR applies. "
          "The intro APR does not apply to balance transfers.")
PROMO = dict(claim_type="promo_apr", description="d", section_id="s1")


def _honest(order: str = "promise first") -> list[Claim]:
    promise = Claim(claim_id="c1", quote="0% intro APR on purchases for 12 months", applies_to=["purchases"],
                    value={"min": 0, "max": 0, "unit": "percent"},
                    duration={"min": 12, "max": 12, "unit": "months"}, **PROMO)
    follow_on = Claim(claim_id="c2", claim_type="ongoing_apr", description="d", section_id="s1",
                      quote="a 19.99%–27.99% variable purchase APR applies", applies_to=["purchases"],
                      value={"min": 19.99, "max": 27.99, "unit": "percent", "qualifier": "range"})
    ruled_out = Claim(claim_id="c3", quote="The intro APR does not apply to balance transfers",
                      applies_to=["balance_transfers"], negated=True, **PROMO)
    return [promise, follow_on, ruled_out] if order == "promise first" else [ruled_out, promise, follow_on]


def test_saying_a_promotion_does_not_cover_transfers_is_not_a_promise_that_it_does(ref):
    """This sentence used to be a finding ("ties the promotional APR to balance transfers"): the "not" was
    ignored, so the most honest disclosure an ad can carry was flagged, and honest rewrites failed re-review."""
    asset = Asset(asset_id="a", title="t", channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                  campaign_date=date(2026, 12, 1), sections=[{"id": "s1", "role": "body", "text": HONEST}])
    result = review(asset, _honest(), ref)
    assert not result.by_outcome(Outcome.FINDING) and not result.by_outcome(Outcome.NEEDS_EVIDENCE)
    scope = next(r for r in result.results if r.claim_id == "c3" and r.aspect == "scope")
    assert scope.outcome is Outcome.NO_ISSUE and "does not apply to balance transfers" in scope.message


def test_a_ruled_out_sentence_is_never_the_first_listing_of_the_rate(ref):
    """The follow-on APR belongs beside the first place the rate is OFFERED, not beside a sentence that
    says where it doesn't apply, even when that sentence comes first."""
    text = "The intro APR does not apply to balance transfers.\n" + HONEST.rsplit(" The intro", 1)[0]
    asset = Asset(asset_id="a", title="t", channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                  campaign_date=date(2026, 12, 1), sections=[{"id": "s1", "role": "body", "text": text}])
    result = review(asset, _honest("ruled out first"), ref)
    assert not result.by_outcome(Outcome.FINDING)
    assert [r.claim_id for r in result.results if r.aspect == "follow_on_terms"] == ["c1"]


def test_a_sentence_that_only_says_what_the_promotion_covers_lists_no_rate(ref):
    """"The intro APR applies to purchases." states no rate, so it needs no follow-on APR beside it."""
    text = "The intro APR applies to purchases.\n" + HONEST.rsplit(" The intro", 1)[0]
    covers = Claim(claim_id="c0", quote="The intro APR applies to purchases", applies_to=["purchases"], **PROMO)
    asset = Asset(asset_id="a", title="t", channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                  campaign_date=date(2026, 12, 1), sections=[{"id": "s1", "role": "body", "text": text}])
    result = review(asset, [covers, *_honest()[:2]], ref)
    assert not result.by_outcome(Outcome.FINDING) and not result.by_outcome(Outcome.NEEDS_EVIDENCE)
    assert [r.claim_id for r in result.results if r.aspect == "follow_on_terms"] == ["c1"]


def test_a_headline_that_only_implies_the_promotion_is_not_a_listing_of_the_rate(ref):
    """An implied 0% claim on "Move your existing card debt to ClearPath" gets its scope checked, but the
    "intro" label and the follow-on APR are checked beside the sentence that states the rate."""
    asset = Asset(asset_id="a", title="t", channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                  campaign_date=date(2026, 12, 1), sections=[
                      {"id": "s1", "role": "headline", "text": "Move your existing card debt to ClearPath"},
                      {"id": "s2", "role": "body", "text": HONEST.rsplit(" The intro", 1)[0]}])
    implied = Claim(claim_id="c0", claim_type="promo_apr", description="d", section_id="s1", implied=True,
                    quote="Move your existing card debt to ClearPath", applies_to=["balance_transfers"],
                    value={"min": 0, "max": 0, "unit": "percent"})
    listing, follow_on = (c.model_copy(update={"section_id": "s2"}) for c in _honest()[:2])
    result = review(asset, [implied, listing, follow_on], ref)
    findings = {(r.aspect, r.claim_id) for r in result.by_outcome(Outcome.FINDING)}
    assert findings == {("scope", "c0")}  # the implied promise is wrong; nothing else is
    assert {r.claim_id for r in result.results if r.check.value == "disclosure"} == {"c1"}


# -- the same wrong figure, stated twice ---------------------------------------------------------


def test_a_wrong_rate_is_flagged_everywhere_the_ad_states_it(ref):
    """The model returns one claim per distinct promise, so a wrong rate in the subject line and again in
    the body can come back as one claim. Code finds the second place."""
    asset = Asset(asset_id="a", title="t", channel="email", completeness="complete", offer_id="LOAN-PERSONAL",
                  campaign_date=date(2026, 12, 1), sections=[
                      {"id": "s1", "role": "subject", "text": "Subject: Personal loans from 6.49% APR"},
                      {"id": "s2", "role": "body", "text": "Pay off debt with a ClearPath loan. Rates from 6.49% APR. "
                                                           "Borrow for up to 60 months."}])
    once = Claim(claim_id="c1", claim_type="ongoing_apr", description="d", section_id="s1",
                 quote="Personal loans from 6.49% APR",
                 value={"min": 6.49, "max": 6.49, "unit": "percent", "qualifier": "as_low_as"})
    findings = review(asset, [once], ref).by_outcome(Outcome.FINDING)
    assert [(r.section_id, r.quote) for r in findings] == [("s1", "Personal loans from 6.49% APR"),
                                                         ("s2", "Rates from 6.49% APR.")]
    assert "stated again here" in findings[1].message and "7.99%–29.99%" in findings[1].suggestion


def test_only_the_wrong_end_of_a_range_is_chased(ref):
    """"6.49% to 29.99%" is wrong at the low end only; a correct 29.99% elsewhere is left alone."""
    asset = Asset(asset_id="a", title="t", channel="email", completeness="complete", offer_id="LOAN-PERSONAL",
                  campaign_date=date(2026, 12, 1), sections=[
                      {"id": "s1", "role": "headline", "text": "APRs from 6.49% to 29.99%."},
                      {"id": "s2", "role": "body", "text": "The highest APR is 29.99%."}])
    claim = Claim(claim_id="c1", claim_type="ongoing_apr", description="d", section_id="s1",
                  quote="APRs from 6.49% to 29.99%",
                  value={"min": 6.49, "max": 29.99, "unit": "percent", "qualifier": "range"})
    assert [r.section_id for r in review(asset, [claim], ref).by_outcome(Outcome.FINDING)] == ["s1"]


@pytest.mark.parametrize("how", [{"value": {"min": 0, "max": 0, "unit": "usd"}}, {"negated": True}])
def test_no_prepayment_penalty_is_true_however_the_model_encodes_it(ref, how):
    """The loan has no prepayment penalty. The claim schema tells the model to write "no X fee" as a $0 fee,
    and that form used to be a finding ("the offer does not support this claim")."""
    asset = Asset(asset_id="a", title="t", channel="email", completeness="complete", offer_id="LOAN-PERSONAL",
                  campaign_date=date(2026, 12, 1), sections=[{"id": "s1", "role": "body", "text": "No prepayment penalty."}])
    claim = Claim(claim_id="c1", claim_type="fee", fee_kind="prepayment", description="d", section_id="s1",
                  quote="No prepayment penalty", **how)
    [result] = review(asset, [claim], ref).results
    assert result.outcome is Outcome.NO_ISSUE and result.compared == ["prepayment_penalty"]
