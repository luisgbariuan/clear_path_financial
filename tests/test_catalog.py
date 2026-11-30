"""Stage 1: fixtures validate, offers resolve by date, bad data is rejected."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from clearpath.catalog import (
    NeedsInfo,
    NeedsInfoReason,
    load_catalog,
    load_policies,
    resolve_offer,
)
from clearpath.models import (
    Asset,
    CardTerms,
    Claim,
    ClaimType,
    Offer,
    OfferCatalog,
    Promo,
    Range,
    RuleKind,
    TransactionType,
    Value,
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def catalog():
    return load_catalog()


@pytest.fixture(scope="module")
def policies():
    return load_policies()


# -- fixtures load and say what we decided ---------------------------------


def test_catalog_has_expected_offers(catalog):
    labels = {o.label for o in catalog.offers}
    assert labels == {"CARD-MAIN v1", "CARD-MAIN v2", "LOAN-PERSONAL v1", "MORTGAGE-PREQUAL v1"}


def test_rates_are_exact_decimals(catalog):
    card = resolve_offer(catalog, "CARD-MAIN", date(2026, 12, 1))
    assert card.terms.purchase_apr.min == Decimal("19.99")
    assert card.terms.purchase_apr.max == Decimal("27.99")


def test_card_v1_promo_covers_purchases_only(catalog):
    v1 = resolve_offer(catalog, "CARD-MAIN", date(2026, 12, 1))
    covered = {t for p in v1.terms.promos for t in p.applies_to}
    assert covered == {TransactionType.PURCHASES}
    assert v1.terms.balance_transfers_allowed  # ordinary transfers are still allowed


def test_card_v2_promo_also_covers_balance_transfers(catalog):
    v2 = resolve_offer(catalog, "CARD-MAIN", date(2027, 1, 15))
    covered = {t for p in v2.terms.promos for t in p.applies_to}
    assert covered == {TransactionType.PURCHASES, TransactionType.BALANCE_TRANSFERS}


def test_loan_has_origination_fee_but_no_application_fee_or_funding_time(catalog):
    loan = resolve_offer(catalog, "LOAN-PERSONAL", date(2026, 12, 1))
    assert loan.terms.application_fee_usd == 0
    assert loan.terms.origination_fee_pct.min > 0
    assert loan.terms.funding_time is None


def test_policy_list_has_three_regulatory_and_two_internal_rules(policies):
    kinds = [r.kind for r in policies.rules]
    assert kinds.count(RuleKind.REGULATORY) == 3
    assert kinds.count(RuleKind.INTERNAL) == 2


def test_sources_doc_covers_every_rule(policies):
    doc = (ROOT / "docs" / "sources.md").read_text(encoding="utf-8")
    for rule in policies.rules:
        assert f"### {rule.rule_id}" in doc, f"{rule.rule_id} missing from docs/sources.md"
    assert "Accessed" in doc and "2026-11-30" in doc


# -- choosing the offer in effect on the campaign date ---------------------


@pytest.mark.parametrize(
    ("campaign_date", "expected_version"),
    [
        (date(2026, 1, 1), 1),  # first day of v1
        (date(2026, 12, 31), 1),  # last day of v1
        (date(2027, 1, 1), 2),  # first day of v2
        (date(2027, 6, 1), 2),
    ],
)
def test_resolves_version_in_effect(catalog, campaign_date, expected_version):
    offer = resolve_offer(catalog, "CARD-MAIN", campaign_date)
    assert isinstance(offer, Offer)
    assert offer.version == expected_version


def test_needs_info_when_no_version_in_effect(catalog):
    result = resolve_offer(catalog, "CARD-MAIN", date(2025, 6, 1))
    assert isinstance(result, NeedsInfo)
    assert result.reason is NeedsInfoReason.NO_VERSION_IN_EFFECT
    assert result.candidate_versions == [1, 2]


def test_needs_info_for_unknown_offer(catalog):
    result = resolve_offer(catalog, "CARD-PLATINUM", date(2026, 12, 1))
    assert isinstance(result, NeedsInfo)
    assert result.reason is NeedsInfoReason.UNKNOWN_OFFER


def test_needs_info_when_versions_overlap(catalog):
    v1 = resolve_offer(catalog, "CARD-MAIN", date(2026, 12, 1))
    overlapping = v1.model_copy(update={"version": 9, "valid_to": None})
    ambiguous = OfferCatalog(catalog_version="test", offers=[v1, overlapping])
    result = resolve_offer(ambiguous, "CARD-MAIN", date(2026, 12, 1))
    assert isinstance(result, NeedsInfo)
    assert result.reason is NeedsInfoReason.AMBIGUOUS_VERSION
    assert result.candidate_versions == [1, 9]


# -- bad data is rejected --------------------------------------------------


def test_range_rejects_min_above_max():
    with pytest.raises(ValidationError, match="greater than max"):
        Range(min=27.99, max=19.99, unit="percent")


def test_range_rejects_negative_rate():
    with pytest.raises(ValidationError):
        Range(min=-1, max=5, unit="percent")


def test_promo_must_cover_at_least_one_transaction_type():
    with pytest.raises(ValidationError):
        Promo(promo_id="p", apr=0, duration_months=12, applies_to=[], introductory=True)


def test_card_rejects_transfer_promo_when_transfers_not_allowed():
    promo = Promo(
        promo_id="bt", apr=0, duration_months=12,
        applies_to=["balance_transfers"], introductory=True,
    )
    with pytest.raises(ValidationError, match="balance transfers are not allowed"):
        CardTerms(
            purchase_apr=Range(min=19.99, max=27.99, unit="percent"),
            apr_is_variable=True,
            promos=[promo],
            balance_transfers_allowed=False,
            annual_fee_usd=0,
        )


def test_offer_rejects_end_date_before_start(catalog):
    v1 = resolve_offer(catalog, "CARD-MAIN", date(2026, 12, 1))
    with pytest.raises(ValidationError, match="valid_to is before valid_from"):
        Offer.model_validate(
            v1.model_dump() | {"valid_from": date(2026, 6, 1), "valid_to": date(2026, 1, 1)}
        )


def test_catalog_rejects_duplicate_versions(catalog):
    v1 = resolve_offer(catalog, "CARD-MAIN", date(2026, 12, 1))
    with pytest.raises(ValidationError, match="duplicate offer versions"):
        OfferCatalog(catalog_version="test", offers=[v1, v1])


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError, match="Extra inputs"):
        Range(min=1, max=2, unit="percent", typo_field=True)


def test_asset_rejects_duplicate_section_ids():
    with pytest.raises(ValidationError, match="duplicate section ids"):
        Asset(
            asset_id="a1", title="t", channel="landing_page", completeness="complete",
            offer_id="CARD-MAIN", campaign_date=date(2026, 12, 1),
            sections=[
                {"id": "p1", "role": "body", "text": "One."},
                {"id": "p1", "role": "body", "text": "Two."},
            ],
        )


# -- the claim contract ----------------------------------------------------


def test_brief_example_claim_round_trips():
    claim = Claim(
        claim_id="c1",
        claim_type="promo_apr",
        description="0% intro APR for 12 months on balance transfers",
        value={"min": 0, "max": 0, "unit": "percent"},
        duration={"min": 12, "max": 12, "unit": "months"},
        applies_to=["balance_transfers"],
        quote="pay 0% intro APR for 12 months",
        section_id="headline",
        scope_quote="Move your existing card debt",
    )
    assert claim.claim_type is ClaimType.PROMO_APR
    assert Claim.model_validate_json(claim.model_dump_json()) == claim


def test_claim_keeps_missing_values_unknown():
    claim = Claim(
        claim_id="c2", claim_type="other", description="Fast decisions",
        quote="Fast decisions", section_id="p1",
    )
    assert claim.value is None and claim.applies_to == [] and claim.stage is None


def test_claim_value_rejects_inverted_range():
    with pytest.raises(ValidationError, match="greater than max"):
        Value(min=10, max=5, unit="percent")
