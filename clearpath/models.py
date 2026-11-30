"""Typed data contract for the reviewer.

Four groups of models:
  1. Assets      - what a reviewer reviews (sections with roles + metadata)
  2. Offers      - ClearPath's approved terms, versioned by date (offer facts)
  3. Policies    - internal and regulatory rules the checks apply
  4. Claims      - what the LLM extracts from an ad (produced in Stage 3,
                   defined here so the deterministic checks have a fixed input)

Every model forbids unknown fields, so a typo in a YAML fixture fails loudly
instead of being silently ignored. Rates and money use Decimal so comparisons
like "19.99 == 19.99" are exact.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------
# Shared vocabulary
# --------------------------------------------------------------------------


class Product(StrEnum):
    CREDIT_CARD = "credit_card"
    PERSONAL_LOAN = "personal_loan"
    MORTGAGE_PREQUAL = "mortgage_prequal"


class Channel(StrEnum):
    LANDING_PAGE = "landing_page"
    EMAIL = "email"
    AFFILIATE = "affiliate"
    SOCIAL = "social"
    DISPLAY = "display"
    OTHER = "other"


class Completeness(StrEnum):
    COMPLETE = "complete"  # the whole asset was supplied
    EXCERPT = "excerpt"  # only part of it; can't prove something is missing


class SectionRole(StrEnum):
    HEADLINE = "headline"
    SUBHEAD = "subhead"
    BODY = "body"
    CTA = "cta"
    FOOTNOTE = "footnote"
    DISCLOSURE_BLOCK = "disclosure_block"
    SUBJECT = "subject"
    PREHEADER = "preheader"
    FOOTER = "footer"
    TABLE_ROW = "table_row"
    SOCIAL_POST = "social_post"
    OTHER = "other"


class TransactionType(StrEnum):
    PURCHASES = "purchases"
    BALANCE_TRANSFERS = "balance_transfers"
    CASH_ADVANCES = "cash_advances"


class ProcessStage(StrEnum):
    """Where a consumer is in the credit process, from least to most certain."""

    PREQUALIFICATION = "prequalification"
    PREAPPROVAL = "preapproval"
    APPROVAL = "approval"
    COMMITMENT = "commitment"


class Unit(StrEnum):
    PERCENT = "percent"
    USD = "usd"
    MONTHS = "months"
    HOURS = "hours"
    DAYS = "days"
    BUSINESS_DAYS = "business_days"


TIME_UNITS = (Unit.HOURS, Unit.DAYS, Unit.BUSINESS_DAYS)


class Qualifier(StrEnum):
    """How a stated number should be read."""

    EXACT = "exact"  # "0% intro APR"
    AS_LOW_AS = "as_low_as"  # "APRs as low as 7.99%", "from 7.99%"
    UP_TO = "up_to"  # "borrow up to $40,000"
    RANGE = "range"  # "19.99%-27.99%"


class Range(Model):
    """A closed numeric range in one unit. A single value has min == max."""

    min: Decimal = Field(ge=0)
    max: Decimal = Field(ge=0)
    unit: Unit

    @model_validator(mode="after")
    def _ordered(self) -> Range:
        if self.min > self.max:
            raise ValueError(f"min ({self.min}) is greater than max ({self.max})")
        return self


# Offer fields use unit-specific ranges, so an APR can't be entered in dollars
# or a loan term in days. The unit is still written explicitly in the YAML.
class PercentRange(Range):
    unit: Literal[Unit.PERCENT]


class UsdRange(Range):
    unit: Literal[Unit.USD]


class MonthsRange(Range):
    unit: Literal[Unit.MONTHS]


class TimeRange(Range):
    unit: Literal[Unit.HOURS, Unit.DAYS, Unit.BUSINESS_DAYS]


# --------------------------------------------------------------------------
# 1. Assets
# --------------------------------------------------------------------------

SectionId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")]

PARAGRAPH_SEPARATOR = " "  # Unicode's explicit paragraph separator


def has_paragraph_break(text: str) -> bool:
    """True if `text` contains more than one paragraph.

    A paragraph break is a blank (or whitespace-only) line between content, or
    U+2029. str.splitlines() recognizes every line-ending convention (\\n,
    \\r\\n, \\r, U+2028, NEL, ...), so Windows and old-Mac text can't hide a break.
    The text itself is only inspected, never rewritten: quote matching later
    needs the original characters.
    """
    if PARAGRAPH_SEPARATOR in text.strip():
        return True
    lines = text.strip().splitlines()
    return any(not line.strip() for line in lines)


class Section(Model):
    """One paragraph of an asset, with its role.

    A section is never more than one paragraph. Reg Z's promotional-rate safe
    harbor (comment 16(g)-3) is "the same paragraph", so the disclosure check
    must be able to tell paragraphs apart. Multi-paragraph blocks are split
    into consecutive sections that share a role.
    """

    id: SectionId
    role: SectionRole
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def _single_paragraph(self) -> Section:
        if has_paragraph_break(self.text):
            raise ValueError(
                f"section {self.id!r} contains more than one paragraph; "
                "split it into one section per paragraph"
            )
        return self


class Asset(Model):
    asset_id: str = Field(min_length=1)
    title: str
    channel: Channel
    completeness: Completeness
    offer_id: str
    campaign_date: date
    sections: list[Section] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_section_ids(self) -> Asset:
        ids = [s.id for s in self.sections]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate section ids: {dupes}")
        return self

    def section(self, section_id: str) -> Section | None:
        return next((s for s in self.sections if s.id == section_id), None)


# --------------------------------------------------------------------------
# 2. Offers (ClearPath offer facts)
# --------------------------------------------------------------------------


class Promo(Model):
    """A promotional APR that applies to specific transaction types."""

    promo_id: str
    apr: Decimal = Field(ge=0)  # percent
    duration_months: int = Field(gt=0)
    applies_to: list[TransactionType] = Field(min_length=1)
    introductory: bool  # tied to account opening -> must be labeled "intro"
    eligibility: str | None = None  # e.g. "transfers made within 60 days of opening"


class CardTerms(Model):
    product: Literal[Product.CREDIT_CARD] = Product.CREDIT_CARD
    purchase_apr: PercentRange
    apr_is_variable: bool
    promos: list[Promo] = []
    balance_transfers_allowed: bool
    balance_transfer_apr: PercentRange | None = None
    balance_transfer_fee_pct: Decimal | None = Field(default=None, ge=0)
    cash_advance_apr: PercentRange | None = None
    annual_fee_usd: Decimal = Field(ge=0)
    firm_offer: bool = False  # a prescreened "firm offer of credit" (FCRA)

    @model_validator(mode="after")
    def _promos_consistent(self) -> CardTerms:
        for promo in self.promos:
            if (
                TransactionType.BALANCE_TRANSFERS in promo.applies_to
                and not self.balance_transfers_allowed
            ):
                raise ValueError(
                    f"promo {promo.promo_id!r} covers balance transfers, "
                    "but balance transfers are not allowed"
                )
        return self


class LoanTerms(Model):
    product: Literal[Product.PERSONAL_LOAN] = Product.PERSONAL_LOAN
    apr: PercentRange
    origination_fee_pct: PercentRange
    # True: the fee comes out of the loan, so the borrower receives less than
    # the amount borrowed (e.g. $10,000 loan, 5% fee -> $9,500 deposited).
    origination_fee_deducted_from_proceeds: bool
    application_fee_usd: Decimal = Field(ge=0)
    prepayment_penalty: bool
    amount_usd: UsdRange
    term_months: MonthsRange
    funding_time: TimeRange | None = None  # None = no substantiated funding-time claim
    firm_offer: bool = False


class PrequalTerms(Model):
    product: Literal[Product.MORTGAGE_PREQUAL] = Product.MORTGAGE_PREQUAL
    stage_reached: ProcessStage  # the furthest stage this product gets a consumer to
    estimate_basis: str
    credit_check: Literal["soft", "hard"]
    establishes: list[str] = Field(min_length=1)
    does_not_establish: list[str] = Field(min_length=1)
    requires_underwriting: list[str] = Field(min_length=1)
    firm_offer: bool = False


OfferTerms = Annotated[
    CardTerms | LoanTerms | PrequalTerms, Field(discriminator="product")
]


class Offer(Model):
    offer_id: str = Field(pattern=r"^[A-Z0-9-]+$")
    version: int = Field(ge=1)
    name: str
    valid_from: date
    valid_to: date | None = None  # None = still in effect
    terms: OfferTerms

    @property
    def product(self) -> Product:
        return self.terms.product

    @property
    def label(self) -> str:
        return f"{self.offer_id} v{self.version}"

    def in_effect_on(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)

    @model_validator(mode="after")
    def _valid_dates(self) -> Offer:
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("valid_to is before valid_from")
        return self


class OfferCatalog(Model):
    catalog_version: str
    offers: list[Offer] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_versions(self) -> OfferCatalog:
        keys = [(o.offer_id, o.version) for o in self.offers]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        if dupes:
            raise ValueError(f"duplicate offer versions: {dupes}")
        return self


# --------------------------------------------------------------------------
# 3. Policies (internal and regulatory rules)
# --------------------------------------------------------------------------


class RuleKind(StrEnum):
    REGULATORY = "regulatory"  # derived from real law, simplified and scoped
    INTERNAL = "internal"  # fictional ClearPath policy


class CheckType(StrEnum):
    VALUE = "value"  # A: does a stated number/range match the offer?
    SCOPE = "scope"  # B: does the promise apply to the right transaction/stage?
    DISCLOSURE = "disclosure"  # C: is the required companion disclosure present?


class ClaimType(StrEnum):
    PROMO_APR = "promo_apr"
    ONGOING_APR = "ongoing_apr"
    FEE = "fee"
    APPROVAL_STATUS = "approval_status"
    APPROVAL_ODDS = "approval_odds"
    DECISION_TIME = "decision_time"  # how fast a rate check / decision happens
    FUNDING_TIME = "funding_time"  # how fast money arrives
    CREDIT_CHECK = "credit_check"
    LOAN_AMOUNT = "loan_amount"
    LOAN_TERM = "loan_term"
    BENEFIT = "benefit"
    OTHER = "other"


class Source(Model):
    citation: str  # e.g. "12 CFR 1026.16(g)(4)"
    url: str | None = None
    accessed: date | None = None


class PolicyRule(Model):
    rule_id: str = Field(pattern=r"^(REG|CP)-[A-Z0-9-]+$")
    kind: RuleKind
    title: str
    checks: list[CheckType] = Field(min_length=1)
    applies_to_products: list[Product] = Field(min_length=1)
    applies_to_channels: list[Channel] | None = None  # None = every channel
    trigger_claim_types: list[ClaimType] = Field(min_length=1)
    trigger: str  # plain-English description of what triggers the rule
    required_evidence: str
    scope_note: str  # limits: what this rule does not or cannot decide
    sources: list[Source] = Field(min_length=1)
    # The catch-all: any claim no other rule covers is routed here and comes
    # back as "needs evidence", so an unrecognized promise can't skip review.
    fallback: bool = False

    def applies(self, product: Product, claim_type: ClaimType, channel: Channel | None) -> bool:
        return (
            product in self.applies_to_products
            and claim_type in self.trigger_claim_types
            and (
                self.applies_to_channels is None
                or channel is None
                or channel in self.applies_to_channels
            )
        )

    @model_validator(mode="after")
    def _prefix_matches_kind(self) -> PolicyRule:
        expected = "REG-" if self.kind is RuleKind.REGULATORY else "CP-"
        if not self.rule_id.startswith(expected):
            raise ValueError(f"{self.kind} rule ids must start with {expected!r}")
        if self.kind is RuleKind.REGULATORY and not all(
            s.url and s.accessed for s in self.sources
        ):
            raise ValueError("regulatory rules need a source url and access date")
        return self


class PolicyList(Model):
    policy_version: str
    rules: list[PolicyRule] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> PolicyList:
        ids = [r.rule_id for r in self.rules]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate rule ids: {dupes}")
        return self

    @model_validator(mode="after")
    def _one_universal_fallback(self) -> PolicyList:
        fallbacks = [r for r in self.rules if r.fallback]
        if len(fallbacks) != 1:
            raise ValueError(f"expected exactly one fallback rule, found {len(fallbacks)}")
        fb = fallbacks[0]
        if set(fb.applies_to_products) != set(Product) or fb.applies_to_channels is not None:
            raise ValueError(f"fallback rule {fb.rule_id} must apply to every product and channel")
        if ClaimType.OTHER not in fb.trigger_claim_types:
            raise ValueError(f"fallback rule {fb.rule_id} must trigger on 'other' claims")
        return self

    def rule(self, rule_id: str) -> PolicyRule:
        return next(r for r in self.rules if r.rule_id == rule_id)

    @property
    def fallback(self) -> PolicyRule:
        return next(r for r in self.rules if r.fallback)

    def rules_for(
        self, product: Product, claim_type: ClaimType, channel: Channel | None = None
    ) -> list[PolicyRule]:
        """Rules that apply to a claim. Never empty: uncovered claims get the fallback."""
        matched = [r for r in self.rules if r.applies(product, claim_type, channel)]
        return matched or [self.fallback]


# --------------------------------------------------------------------------
# 4. Claims (what an ad communicates; extracted before comparing to offers)
# --------------------------------------------------------------------------


class FeeKind(StrEnum):
    ANY = "any"  # "no fees"
    APPLICATION = "application"
    ORIGINATION = "origination"
    ANNUAL = "annual"
    BALANCE_TRANSFER = "balance_transfer"
    PREPAYMENT = "prepayment"
    LATE = "late"
    OTHER = "other"


class Value(Model):
    """A stated number. Missing parts stay None: unknown is never guessed."""

    min: Decimal | None = Field(default=None, ge=0, description="Lower bound, or the single value. Null if the ad gives none.")
    max: Decimal | None = Field(default=None, ge=0, description="Upper bound, or the single value. Null if the ad gives none.")
    unit: Unit | None = Field(default=None, description="Unit of the number as stated in the ad.")
    qualifier: Qualifier = Field(
        default=Qualifier.EXACT,
        description='How to read the number: "as low as"/"from" -> as_low_as; "up to"/"by" -> up_to; '
        "a stated range -> range; otherwise exact.",
    )

    @model_validator(mode="after")
    def _ordered(self) -> Value:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"min ({self.min}) is greater than max ({self.max})")
        return self

    @property
    def is_empty(self) -> bool:
        return self.min is None and self.max is None and self.unit is None


def _empty_value_to_none(v: object) -> object:
    """An empty value object ({} or all-null) means "unknown": store it as None."""
    if isinstance(v, dict) and all(v.get(k) is None for k in ("min", "max", "unit")):
        return None
    if isinstance(v, Value) and v.is_empty:
        return None
    return v


# Field descriptions below are part of the contract: they are emitted into the
# JSON schema that the extraction model receives, so they define how the model
# must fill each field. Keep them precise.
class Claim(Model):
    """One promise the ad makes, as a relation: what applies to what, when.

    Example: "Move your existing card debt to ClearPath and pay 0% intro APR
    for 12 months" ->
        claim_type=promo_apr, value=0 percent, duration=12 months,
        applies_to=[balance_transfers], scope_quote="Move your existing card debt"
    """

    claim_id: str = Field(description="c1, c2, ... in reading order.")
    claim_type: ClaimType = Field(
        description="What kind of promise this is. decision_time = how fast a rate check or "
        "decision happens; funding_time = how fast money arrives. Use other when nothing fits."
    )
    description: str = Field(
        description="One plain-English sentence summarizing the promise. For other, this is "
        "the only content, so make it specific."
    )
    value: Value | None = Field(
        default=None,
        description="The number the promise states (rate, fee, amount, time). Null if none. "
        '"No X fee" is value 0 usd (do NOT also set negated).',
    )
    duration: Value | None = Field(
        default=None, description="How long the promise lasts, e.g. a promo period of 12 months. Null if not stated."
    )
    fee_kind: FeeKind | None = Field(
        default=None, description='For fee claims: which fee. "No fees" (all fees) -> any.'
    )
    applies_to: list[TransactionType] = Field(
        default=[],
        description="Transaction types the ad ties to THIS claim. Empty if the ad doesn't say. "
        "Never attach a rate to a transaction type just because both are mentioned.",
    )
    stage: ProcessStage | None = Field(
        default=None,
        description='For approval claims: the stage the ad says the consumer has reached or '
        'will reach ("may qualify" -> prequalification, "approved" -> approval).',
    )
    conditions: list[str] = Field(
        default=[], description='Qualifiers attached to the promise, e.g. "for qualified applicants".'
    )
    negated: bool = Field(
        default=False,
        description='True only when the ad DENIES the promise, e.g. "not a commitment to lend", '
        '"won\'t affect your credit score". Not for "no X fee" (use value 0).',
    )
    implied: bool = Field(
        default=False, description="True if communicated by net impression rather than stated literally."
    )
    quote: str = Field(
        min_length=1,
        description="The exact words from the ad, character for character: the shortest span that carries the claim.",
    )
    section_id: str = Field(description="The id of the section the quote comes from.")
    scope_quote: str | None = Field(
        default=None,
        description="The exact words that establish applies_to or stage, possibly in another "
        "section. Null if the ad doesn't say.",
    )

    @field_validator("value", "duration", mode="before")
    @classmethod
    def _empty_is_unknown(cls, v: object) -> object:
        return _empty_value_to_none(v)
