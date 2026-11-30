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

from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    DAYS = "days"
    BUSINESS_DAYS = "business_days"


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


# --------------------------------------------------------------------------
# 1. Assets
# --------------------------------------------------------------------------

SectionId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")]


class Section(Model):
    id: SectionId
    role: SectionRole
    text: str = Field(min_length=1)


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
    purchase_apr: Range
    apr_is_variable: bool
    promos: list[Promo] = []
    balance_transfers_allowed: bool
    balance_transfer_apr: Range | None = None
    balance_transfer_fee_pct: Decimal | None = Field(default=None, ge=0)
    cash_advance_apr: Range | None = None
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
    apr: Range
    origination_fee_pct: Range
    application_fee_usd: Decimal = Field(ge=0)
    prepayment_penalty: bool
    amount_usd: Range
    term_months: Range
    funding_time: Range | None = None  # None = no substantiated funding-time claim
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
    FUNDING_TIME = "funding_time"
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

    def rule(self, rule_id: str) -> PolicyRule:
        return next(r for r in self.rules if r.rule_id == rule_id)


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

    min: Decimal | None = Field(default=None, ge=0)
    max: Decimal | None = Field(default=None, ge=0)
    unit: Unit | None = None
    qualifier: Qualifier = Qualifier.EXACT

    @model_validator(mode="after")
    def _ordered(self) -> Value:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"min ({self.min}) is greater than max ({self.max})")
        return self


class Claim(Model):
    """One promise the ad makes, as a relation: what applies to what, when.

    Example: "Move your existing card debt to ClearPath and pay 0% intro APR
    for 12 months" ->
        claim_type=promo_apr, value=0 percent, duration=12 months,
        applies_to=[balance_transfers], scope_quote="Move your existing card debt"
    """

    claim_id: str
    claim_type: ClaimType
    description: str  # plain-English summary; the only content for "other"
    value: Value | None = None
    duration: Value | None = None
    fee_kind: FeeKind | None = None
    applies_to: list[TransactionType] = []  # empty = the ad doesn't say
    stage: ProcessStage | None = None  # for approval-status claims
    conditions: list[str] = []  # qualifiers like "for qualified applicants"
    negated: bool = False  # "not a commitment to lend"
    implied: bool = False  # communicated by net impression, not stated literally
    quote: str = Field(min_length=1)  # exact words from the ad
    section_id: str
    scope_quote: str | None = None  # the words that establish applies_to/stage
