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
    LoanTerms,
    Offer,
    OfferCatalog,
    PolicyList,
    PolicyRule,
    Product,
    Promo,
    Range,
    RuleKind,
    Section,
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


def test_policy_list_has_four_regulatory_and_two_internal_rules(policies):
    kinds = [r.kind for r in policies.rules]
    assert kinds.count(RuleKind.REGULATORY) == 4
    assert kinds.count(RuleKind.INTERNAL) == 2


def test_never_checked_list_matches_the_sources_doc(policies):
    doc = (ROOT / "docs" / "sources.md").read_text(encoding="utf-8")
    out_of_scope = doc[doc.index("## Deliberately out of scope"):]
    for item in policies.not_checked:
        assert f"- {item.area}" in out_of_scope, f"{item.area!r} missing from docs/sources.md"
    assert out_of_scope.count("\n- ") == len(policies.not_checked)


def test_judgment_only_rule_never_receives_claims(policies):
    deception = policies.rule("REG-DECEPTION")
    assert deception.judgment_only and deception.trigger_claim_types == []
    for product in Product:
        for claim_type in ClaimType:
            assert deception not in policies.rules_for(product, claim_type)


@pytest.mark.parametrize("change", [
    {"checks": ["judgment"], "trigger_claim_types": ["fee"]},  # judgment-only with triggers
    {"checks": ["value"], "trigger_claim_types": []},  # tier 1 rule without triggers
    {"checks": ["value", "judgment"]},  # mixed
])
def test_rule_triggers_must_match_its_checks(policies, change):
    data = policies.rule("REG-ACTUAL-TERMS").model_dump() | change
    with pytest.raises(ValidationError):
        PolicyRule.model_validate(data)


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
            purchase_apr={"min": 19.99, "max": 27.99, "unit": "percent"},
            apr_is_variable=True,
            promos=[promo],
            balance_transfers_allowed=False,
            annual_fee_usd=0,
            rewards="none",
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


# -- review fix 1: paragraph boundaries are preserved ----------------------

PROMO_PARAGRAPH = "Pay 0% intro APR on new purchases for 12 months."
FOLLOW_ON_PARAGRAPH = "After that, a 19.99%-27.99% variable purchase APR applies."


@pytest.mark.parametrize("separator", ["\n\n", "\n   \n", "\n\t\n\n"])
def test_section_rejects_multiple_paragraphs(separator):
    with pytest.raises(ValidationError, match="more than one paragraph"):
        Section(id="p1", role="body", text=PROMO_PARAGRAPH + separator + FOLLOW_ON_PARAGRAPH)


def test_section_allows_line_breaks_within_a_paragraph():
    section = Section(id="p1", role="body", text="Pay 0% intro APR\non new purchases.")
    assert "\n" in section.text


def test_multi_paragraph_block_keeps_promo_and_disclosure_in_separate_paragraphs():
    """Regression: a two-paragraph block must not count as 'same paragraph'.

    The promo and its follow-on APR sit in consecutive paragraphs of one body
    block. They have to arrive as two sections, so the disclosure check sees
    that the follow-on APR is NOT in the promo's paragraph (reviewer judgment,
    not the safe harbor).
    """
    asset = Asset(
        asset_id="regression-multi-paragraph", title="Two-paragraph body block",
        channel="landing_page", completeness="complete", offer_id="CARD-MAIN",
        campaign_date=date(2026, 12, 1),
        sections=[
            {"id": "p1", "role": "body", "text": PROMO_PARAGRAPH},
            {"id": "p2", "role": "body", "text": FOLLOW_ON_PARAGRAPH},
        ],
    )
    promo_section = next(s for s in asset.sections if "intro APR" in s.text)
    assert "variable purchase APR" not in promo_section.text
    assert asset.section("p2").role == promo_section.role  # same block, different paragraph


def test_promo_rule_uses_same_paragraph_safe_harbor(policies):
    rule = policies.rule("REG-PROMO-DISCLOSURE")
    assert "same paragraph" in rule.required_evidence
    assert "reviewer judgment" in rule.scope_note
    assert "same section" not in (rule.required_evidence + rule.scope_note)


# -- review fix 2: unknown claims cannot bypass review ---------------------


def test_other_claims_route_to_substantiation(policies):
    for product in Product:
        rules = policies.rules_for(product, ClaimType.OTHER)
        assert [r.rule_id for r in rules] == ["CP-SUBSTANTIATION"]


@pytest.mark.parametrize("product", list(Product))
@pytest.mark.parametrize("claim_type", list(ClaimType))
def test_every_claim_has_at_least_one_rule(policies, product, claim_type):
    assert policies.rules_for(product, claim_type), f"{product}/{claim_type} has no rule"


def test_uncovered_claim_falls_back_instead_of_passing(policies):
    # No specific rule covers a fee claim in a mortgage-prequal ad
    # (e.g. "no closing costs"), so it must reach the fallback.
    rules = policies.rules_for(Product.MORTGAGE_PREQUAL, ClaimType.FEE)
    assert [r.rule_id for r in rules] == [policies.fallback.rule_id]


def _policy_data(**changes):
    data = load_policies().model_dump(mode="json")
    for rule in data["rules"]:
        rule.update(changes.get(rule["rule_id"], {}))
    return data


def test_policy_list_requires_a_fallback():
    with pytest.raises(ValidationError, match="exactly one fallback rule, found 0"):
        PolicyList.model_validate(_policy_data(**{"CP-SUBSTANTIATION": {"fallback": False}}))


def test_policy_list_rejects_two_fallbacks():
    with pytest.raises(ValidationError, match="exactly one fallback rule, found 2"):
        PolicyList.model_validate(_policy_data(**{"CP-APPROVAL-LANGUAGE": {"fallback": True}}))


def test_fallback_must_cover_every_product_and_other_claims():
    narrowed = {"CP-SUBSTANTIATION": {"applies_to_products": ["credit_card"]}}
    with pytest.raises(ValidationError, match="must apply to every product"):
        PolicyList.model_validate(_policy_data(**narrowed))
    no_other = {"CP-SUBSTANTIATION": {"trigger_claim_types": ["funding_time"]}}
    with pytest.raises(ValidationError, match="must trigger on 'other' claims"):
        PolicyList.model_validate(_policy_data(**no_other))


# -- review fix 3: offer fields only accept compatible units ---------------


def _loan_terms(**overrides):
    loan = resolve_offer(load_catalog(), "LOAN-PERSONAL", date(2026, 12, 1))
    return loan.terms.model_dump(mode="json") | overrides


@pytest.mark.parametrize(
    ("field", "bad_unit"),
    [
        ("apr", "usd"),
        ("origination_fee_pct", "months"),
        ("amount_usd", "percent"),
        ("term_months", "days"),
        ("funding_time", "percent"),
        ("funding_time", "months"),
    ],
)
def test_loan_fields_reject_incompatible_units(field, bad_unit):
    with pytest.raises(ValidationError):
        LoanTerms.model_validate(_loan_terms(**{field: {"min": 1, "max": 2, "unit": bad_unit}}))


@pytest.mark.parametrize("unit", ["hours", "days", "business_days"])
def test_funding_time_accepts_time_units(unit):
    terms = LoanTerms.model_validate(_loan_terms(funding_time={"min": 1, "max": 2, "unit": unit}))
    assert terms.funding_time.unit == unit


@pytest.mark.parametrize("field", ["purchase_apr", "balance_transfer_apr", "cash_advance_apr"])
def test_card_aprs_must_be_percent(field):
    card = resolve_offer(load_catalog(), "CARD-MAIN", date(2026, 12, 1))
    data = card.terms.model_dump(mode="json") | {field: {"min": 1, "max": 2, "unit": "usd"}}
    with pytest.raises(ValidationError):
        CardTerms.model_validate(data)


# -- review fix 4: origination fee is deducted from proceeds ---------------


def test_loan_origination_fee_is_deducted_from_proceeds(catalog):
    loan = resolve_offer(catalog, "LOAN-PERSONAL", date(2026, 12, 1))
    assert loan.terms.origination_fee_deducted_from_proceeds is True


def test_loan_must_state_whether_fee_is_deducted():
    data = _loan_terms()
    del data["origination_fee_deducted_from_proceeds"]
    with pytest.raises(ValidationError, match="origination_fee_deducted_from_proceeds"):
        LoanTerms.model_validate(data)


# -- review fix 5: paragraph breaks in every line-ending convention --------

TWO = (PROMO_PARAGRAPH, FOLLOW_ON_PARAGRAPH)


@pytest.mark.parametrize(
    "separator",
    [
        "\r\n\r\n",  # Windows
        "\r\n  \r\n",  # Windows, whitespace-only blank line
        "\r\r",  # classic Mac
        "\n\r\n",  # mixed endings
        "  ",  # Unicode line separators
        "\x85\x85",  # NEL (next line)
        " ",  # Unicode paragraph separator on its own
    ],
)
def test_paragraph_break_detected_in_any_line_ending(separator):
    with pytest.raises(ValidationError, match="more than one paragraph"):
        Section(id="p1", role="body", text=separator.join(TWO))


@pytest.mark.parametrize("line_break", ["\r\n", "\r", "\n", " "])
def test_single_line_break_is_still_one_paragraph(line_break):
    Section(id="p1", role="body", text=line_break.join(TWO))


def test_original_text_is_preserved_for_quote_matching():
    text = "Pay 0% intro APR\r\non new purchases.\r\n"
    assert Section(id="p1", role="body", text=text).text == text


def test_leading_and_trailing_blank_lines_are_not_a_paragraph_break():
    Section(id="p1", role="body", text="\r\n\r\n" + PROMO_PARAGRAPH + "\r\n\r\n")


# -- extraction-spike fixes ------------------------------------------------


@pytest.mark.parametrize("empty", [{}, {"min": None, "max": None, "unit": None}, {"qualifier": "exact"}])
def test_empty_value_object_means_unknown(empty):
    claim = Claim(
        claim_id="c1", claim_type="other", description="Decisions in minutes",
        value=empty, duration=empty, quote="in minutes", section_id="p1",
    )
    assert claim.value is None and claim.duration is None


def test_partial_value_is_kept():
    claim = Claim(
        claim_id="c1", claim_type="ongoing_apr", description="APRs as low as 7.99%",
        value={"min": 7.99, "unit": "percent", "qualifier": "as_low_as"},
        quote="APRs as low as 7.99%", section_id="p1",
    )
    assert claim.value.min == Decimal("7.99") and claim.value.max is None


def test_decision_time_routes_to_substantiation(policies):
    for product in Product:
        rules = policies.rules_for(product, ClaimType.DECISION_TIME)
        assert [r.rule_id for r in rules] == ["CP-SUBSTANTIATION"]


def test_claim_schema_tells_the_model_the_negation_convention():
    """Field descriptions are sent to the extraction model as part of the schema."""
    props = Claim.model_json_schema()["properties"]
    assert "Not for \"no X fee\"" in props["negated"]["description"]
    assert "value 0 usd" in props["value"]["description"]
    assert "decision_time" in props["claim_type"]["description"]
    undocumented = [name for name, spec in props.items() if not spec.get("description")]
    assert undocumented == []
