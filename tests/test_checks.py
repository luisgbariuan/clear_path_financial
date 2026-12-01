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
