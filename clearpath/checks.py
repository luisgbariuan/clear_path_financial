"""Deterministic checks and the review entry point.

    review(asset, claims, ref) -> Review

Input: an asset, the claims extracted from it (hand-written in tests, LLM-
extracted from Stage 3), and the reference data (offers, policies, field map).
Output: one CheckResult per applicable (claim, rule, check, aspect).

Three reusable checks, all plain code over typed data:
  A. value       - does a stated number or fact match the offer?
  B. scope       - does a promise apply to the transaction / stage the offer covers?
  C. disclosure  - does a triggering claim have its companion disclosure nearby?
What each check compares against comes from data (claim_fields.yaml and the
rule specs in policies.yaml), so new products and rules are mostly data edits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

from clearpath import suggestions as s
from clearpath.catalog import DATA_DIR, NeedsInfo, load_catalog, load_policies, resolve_offer
from clearpath.locate import figure_spans
from clearpath.models import (
    Asset,
    CheckResult,
    CheckType,
    Claim,
    ClaimFieldMap,
    ClaimType,
    Completeness,
    FeeKind,
    FieldMapping,
    Flag,
    Model,
    Offer,
    OfferCatalog,
    Outcome,
    PolicyList,
    PolicyRule,
    ProcessStage,
    Promo,
    Qualifier,
    Range,
    RequestType,
    RuleKind,
    SectionRole,
    TransactionType,
    Unit,
    Value,
)

FIELD_MAP_PATH = DATA_DIR / "claim_fields.yaml"
STAGE_ORDER = list(ProcessStage)  # prequalification < preapproval < approval < commitment
# Claim types that only promise something checkable when they state a number:
# "90% approval odds" needs proof; "see what you may qualify for" doesn't.
QUANTIFIED_ONLY = {ClaimType.APPROVAL_ODDS}


# --------------------------------------------------------------------------
# Reference data and the review result
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ReferenceData:
    catalog: OfferCatalog
    policies: PolicyList
    field_map: ClaimFieldMap


def load_field_map(path: Path = FIELD_MAP_PATH) -> ClaimFieldMap:
    with path.open(encoding="utf-8") as f:
        return ClaimFieldMap.model_validate(yaml.safe_load(f))


def load_reference_data() -> ReferenceData:
    return ReferenceData(load_catalog(), load_policies(), load_field_map())


class Review(Model):
    asset_id: str
    offer_label: str | None = None
    needs_info: NeedsInfo | None = None  # set when the offer version can't be pinned down
    results: list[CheckResult] = []  # tier 1 checks, plus tier 2 findings once combined
    advisory: list[Flag] = []  # tier 3: AI concerns whose evidence didn't fully verify
    superseded: list[CheckResult] = []  # tier 1 evidence requests a tier 2 finding answered
    duplicates: list[Flag] = []  # AI issues on words a tier 1 finding already covers

    def by_outcome(self, outcome: Outcome) -> list[CheckResult]:
        return [r for r in self.results if r.outcome is outcome]

    @property
    def revision_request(self) -> str:
        return s.revision_request(self.results)


@dataclass(frozen=True)
class Context:
    asset: Asset
    claims: list[Claim]
    offer: Offer
    ref: ReferenceData

    def section_index(self, section_id: str) -> int:
        ids = [sec.id for sec in self.asset.sections]
        return ids.index(section_id) if section_id in ids else len(ids)

    def position(self, claim: Claim) -> tuple[int, int]:
        """Reading order: section first, then where the quote starts."""
        sec = self.asset.section(claim.section_id)
        offset = sec.text.find(claim.quote) if sec else -1
        return (self.section_index(claim.section_id), max(offset, 0))


def _result(rule: PolicyRule, check: CheckType, aspect: str, outcome: Outcome, message: str,
            claim: Claim | None = None, *, quote: str | None = None, **extra) -> CheckResult:
    return CheckResult(
        rule_id=rule.rule_id, rule_kind=rule.kind, check=check, aspect=aspect, outcome=outcome,
        claim_id=claim.claim_id if claim else None,
        quote=quote if quote is not None else (claim.quote if claim else None),
        section_id=claim.section_id if claim else None,
        message=message, **extra,
    )


# --------------------------------------------------------------------------
# The generic comparator (check A)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Comparison:
    ok: bool | None  # None = the two can't be compared
    detail: str


def compare(stated: Value, offer: Range, single_value_ok: bool = False) -> Comparison:
    """Compare a stated number with an offer range, respecting units and qualifiers.

    range      -> both ends must match
    as_low_as  -> must not go below the offer's floor (understating is fine)
    up_to      -> must not exceed the offer's ceiling
    exact      -> the offer must be that single value (a single rate against a
                  range implies everyone gets it), unless `single_value_ok`:
                  then any value inside the range is fine ("borrow $25,000"
                  is an example amount, not a promise)
    """
    unit = stated.unit or offer.unit
    if unit != offer.unit:
        return Comparison(None, f"the ad states {unit.replace('_', ' ')}, the offer uses {offer.unit.replace('_', ' ')}")
    lo, hi = stated.min, stated.max
    if lo is None and hi is None:
        return Comparison(None, "the ad states no number")
    qualifier = stated.qualifier
    if qualifier is Qualifier.EXACT and lo is not None and hi is not None and lo != hi:
        qualifier = Qualifier.RANGE
    want = s.fmt_range(offer)

    if qualifier is Qualifier.RANGE:
        ok = (lo is None or lo == offer.min) and (hi is None or hi == offer.max)
        return Comparison(ok, f"offer range is {want}")
    if qualifier is Qualifier.AS_LOW_AS:
        floor = lo if lo is not None else hi
        return Comparison(floor >= offer.min, f"lowest available is {s.fmt_value(offer.min, offer.min, offer.unit)}")
    if qualifier is Qualifier.UP_TO:
        ceiling = hi if hi is not None else lo
        return Comparison(ceiling <= offer.max, f"highest available is {s.fmt_value(offer.max, offer.max, offer.unit)}")
    one = lo if lo is not None else hi
    if single_value_ok:
        return Comparison(offer.min <= one <= offer.max, f"offer range is {want}")
    if offer.min != offer.max:
        return Comparison(False, f"the offer is a range ({want}); a single value implies everyone gets it")
    return Comparison(one == offer.min, f"offer is {want}")


def _as_range(fact: object, unit: Unit | None) -> Range | None:
    if isinstance(fact, Range):
        return fact
    if isinstance(fact, (int, Decimal)) and not isinstance(fact, bool) and unit is not None:
        return Range(min=Decimal(fact), max=Decimal(fact), unit=unit)
    return None


def find_mapping(field_map: ClaimFieldMap, offer: Offer, claim: Claim) -> FieldMapping | None:
    rows = [m for m in field_map.mappings
            if m.product == offer.product and m.claim_type == claim.claim_type]
    if claim.claim_type is ClaimType.FEE:
        rows = [m for m in rows if m.fee_kind == claim.fee_kind]
    if claim.applies_to:
        rows = [m for m in rows if m.applies_to is None or m.applies_to in claim.applies_to]
    else:
        rows = [m for m in rows if m.applies_to is None or m.default_scope]
    return rows[0] if rows else None


# --------------------------------------------------------------------------
# Check A: value
# --------------------------------------------------------------------------


def check_value(ctx: Context, claim: Claim, rule: PolicyRule) -> list[CheckResult]:
    if claim.claim_type is ClaimType.PROMO_APR:
        return [_promo_rate(ctx, claim, rule)]
    if claim.claim_type is ClaimType.FEE and claim.fee_kind is FeeKind.ANY:
        return [_no_fees(ctx, claim, rule)]

    mapping = find_mapping(ctx.ref.field_map, ctx.offer, claim)
    fact = getattr(ctx.offer.terms, mapping.field) if mapping else None
    if fact is None and claim.claim_type in QUANTIFIED_ONLY and claim.value is None:
        return [_result(rule, CheckType.VALUE, "substantiation", Outcome.NO_ISSUE,
                        "No specific odds or figure is stated, so there's nothing to substantiate.", claim)]
    if fact is None:
        return [_result(
            rule, CheckType.VALUE, "substantiation", Outcome.NEEDS_EVIDENCE,
            f"No fact in {ctx.offer.label} supports this claim, so it can't be verified from the catalog.",
            claim, request_type=RequestType.SUBSTANTIATION,
            suggestion=f'Provide evidence that supports "{claim.quote}", or remove the claim.',
        )]
    ref = f"{ctx.offer.label} · {mapping.field}"
    compared = [mapping.field]

    if mapping.expect is not None:  # a non-numeric fact, e.g. balance_transfers_allowed
        # `expect` makes the claim true as stated without "no"; a negated claim
        # ("no credit check") is true only when the fact is NOT that value. A fee
        # stated as zero ("no prepayment penalty" arrives as a $0 fee) denies it too.
        ok = (fact == mapping.expect) != (claim.negated or _says_zero(claim))
        return [_result(
            rule, CheckType.VALUE, "fact", Outcome.NO_ISSUE if ok else Outcome.FINDING,
            "The offer supports this claim." if ok else f"The offer does not support this claim ({mapping.field} is {fact}).",
            claim, offer_ref=ref, expected=f"{mapping.field} = {fact}", compared=compared,
            suggestion=None if ok else f'Remove or correct "{claim.quote}": the offer has {mapping.field} = {fact}.',
        )]

    offer_range = _as_range(fact, mapping.unit)
    if claim.value is None or offer_range is None:
        return [_result(rule, CheckType.VALUE, "value", Outcome.NO_ISSUE,
                        "The ad states no specific value to compare.", claim, offer_ref=ref, compared=compared)]
    cmp = compare(claim.value, offer_range, single_value_ok=mapping.single_value_ok)
    expected = s.fmt_range(offer_range)
    if cmp.ok is None:
        return [_result(
            rule, CheckType.VALUE, "value", Outcome.NEEDS_EVIDENCE, f"Can't compare: {cmp.detail}.",
            claim, request_type=RequestType.CLARIFICATION, offer_ref=ref, expected=expected, compared=compared,
            suggestion=f'Clarify what "{claim.quote}" refers to; the offer states {expected}.',
        )]
    if cmp.ok:
        return [_result(rule, CheckType.VALUE, "value", Outcome.NO_ISSUE, f"Matches the offer ({cmp.detail}).",
                        claim, offer_ref=ref, expected=expected, compared=compared)]
    finding = _result(
        rule, CheckType.VALUE, "value", Outcome.FINDING,
        f"The stated value doesn't match the offer: {cmp.detail}.", claim, offer_ref=ref, expected=expected,
        compared=compared, suggestion=f'Change "{claim.quote}" to match the offer: {expected}.',
    )
    return [finding, *_stated_again(ctx, claim, offer_range, finding)]


def _wrong_numbers(stated: Value, offer: Range) -> list[Decimal]:
    """The numbers in a failed claim that are themselves wrong ("6.49%–29.99%" against 7.99%–29.99%: only 6.49)."""
    lo, hi = stated.min, stated.max
    if stated.qualifier is Qualifier.RANGE or (lo is not None and hi is not None and lo != hi):
        return [n for n, right in ((lo, offer.min), (hi, offer.max)) if n is not None and n != right]
    return [n for n in (lo if lo is not None else hi,) if n is not None]


_UNIT_WORDS = {Unit.PERCENT: ("%", "percent"), Unit.USD: ("$",), Unit.MONTHS: ("month", "mo"),
               Unit.HOURS: ("hour", "hr"), Unit.DAYS: ("day",), Unit.BUSINESS_DAYS: ("business day",)}


def _stated_again(ctx: Context, claim: Claim, offer: Range, finding: CheckResult) -> list[CheckResult]:
    """The same wrong figure, wherever else the ad states it.

    The model returns "one claim per distinct promise", so a wrong rate in the subject line
    and again in the body can come back as one claim. Code finds the other places: a figure
    with the same wrong number and unit that no claim quotes gets the same finding.
    """
    wrong = set(_wrong_numbers(claim.value, offer))
    unit_words = _UNIT_WORDS.get(claim.value.unit or offer.unit, ())
    quoted: dict[str, list[tuple[int, int]]] = {}
    for c in ctx.claims:
        section = ctx.asset.section(c.section_id)
        start = section.text.find(c.quote) if section else -1
        if start >= 0:
            quoted.setdefault(c.section_id, []).append((start, start + len(c.quote)))
    repeats = []
    for section in ctx.asset.sections:
        for start, end, words, values in figure_spans(section.text):
            if any(a < end and start < b for a, b in quoted.get(section.id, [])):
                continue  # a claim already quotes these words
            if not any(w in words.lower() for w in unit_words) or not wrong & {Decimal(v) for v in values}:
                continue
            phrase = _phrase_around(section.text, words)
            repeats.append(finding.model_copy(update={
                "quote": phrase, "section_id": section.id,
                "message": f"{finding.message} The same figure is stated again here.",
                "suggestion": f'Change "{phrase}" to match the offer: {finding.expected}.'}))
    return repeats


def _says_zero(claim: Claim) -> bool:
    v = claim.value
    return v is not None and 0 in (v.min, v.max) and all(n in (None, 0) for n in (v.min, v.max))


def _promos(offer: Offer) -> list[Promo]:
    return list(getattr(offer.terms, "promos", []))


def _promos_covering(offer: Offer, txs: list[TransactionType]) -> list[Promo]:
    return [p for p in _promos(offer) if set(p.applies_to) & set(txs)]


def _describe_promo(p: Promo) -> str:
    return f"{s.num(p.apr)}% for {p.duration_months} months on {s.fmt_txs(p.applies_to)}"


def _promo_rate(ctx: Context, claim: Claim, rule: PolicyRule) -> CheckResult:
    promos = _promos(ctx.offer)
    if not promos:
        return _result(
            rule, CheckType.VALUE, "rate", Outcome.FINDING,
            f"{ctx.offer.label} has no promotional APR.", claim, offer_ref=f"{ctx.offer.label} · promos",
            expected="no promotional APR", suggestion=f'Remove "{claim.quote}": this offer has no promotional rate.',
        )
    expected = "; ".join(_describe_promo(p) for p in promos)
    candidates = _promos_covering(ctx.offer, claim.applies_to) or promos  # scope is check B's job
    if claim.value is None:
        return _result(rule, CheckType.VALUE, "rate", Outcome.NO_ISSUE, "No rate stated.", claim, expected=expected)
    matching = [p for p in candidates
                if compare(claim.value, Range(min=p.apr, max=p.apr, unit=Unit.PERCENT)).ok]
    if not matching:
        return _result(
            rule, CheckType.VALUE, "rate", Outcome.FINDING,
            "No ClearPath promotion offers the stated rate.", claim,
            offer_ref=f"{ctx.offer.label} · promos[].apr", expected=expected,
            suggestion=f'Change "{claim.quote}" to the approved promotion: {expected}.',
        )
    promo = matching[0]
    ref = f"{ctx.offer.label} · promos[{promo.promo_id}]"
    compared = [f"promos[{promo.promo_id}].apr", f"promos[{promo.promo_id}].duration_months"]
    if claim.duration is not None:
        months = Range(min=promo.duration_months, max=promo.duration_months, unit=Unit.MONTHS)
        if compare(claim.duration, months).ok is False:
            return _result(
                rule, CheckType.VALUE, "rate", Outcome.FINDING,
                f"The promotion lasts {promo.duration_months} months, not what the ad states.", claim,
                offer_ref=f"{ref}.duration_months", expected=_describe_promo(promo), compared=compared,
                suggestion=f'Change the promotional period in "{claim.quote}" to {promo.duration_months} months.',
            )
    return _result(rule, CheckType.VALUE, "rate", Outcome.NO_ISSUE,
                   "The rate and period match an approved promotion.", claim, offer_ref=ref,
                   expected=_describe_promo(promo), compared=compared)


def _positive(fact: object) -> bool:
    if isinstance(fact, Range):
        return fact.max > 0
    return isinstance(fact, (int, Decimal)) and not isinstance(fact, bool) and fact > 0


def _no_fees(ctx: Context, claim: Claim, rule: PolicyRule) -> CheckResult:
    fields = ctx.ref.field_map.all_fees.get(ctx.offer.product, [])
    if not fields:
        return _result(
            rule, CheckType.VALUE, "substantiation", Outcome.NEEDS_EVIDENCE,
            f"The catalog lists no fees for {ctx.offer.label}, so a no-fees claim can't be verified.",
            claim, request_type=RequestType.SUBSTANTIATION,
            suggestion=f'Provide the fee schedule supporting "{claim.quote}", or remove the claim.',
        )
    terms = ctx.offer.terms
    charged = [f for f in fields if _positive(getattr(terms, f))]
    if not charged:
        return _result(rule, CheckType.VALUE, "fees", Outcome.NO_ISSUE,
                       "The offer charges none of the listed fees.", claim, compared=list(fields),
                       offer_ref=f"{ctx.offer.label} · {', '.join(fields)}")
    charged_text = "; ".join(_fee_text(terms, f) for f in charged)
    free = [f for f in fields if f not in charged]
    alternative = f" You could say: {'; '.join(_fee_text(terms, f) for f in free)}." if free else ""
    return _result(
        rule, CheckType.VALUE, "fees", Outcome.FINDING,
        f"The ad says there are no fees, but the offer charges: {charged_text}.", claim,
        offer_ref=f"{ctx.offer.label} · {', '.join(charged)}", expected=charged_text,
        suggestion=f'Remove "{claim.quote}" — this offer has {charged_text}.{alternative}',
    )


def _fee_text(terms, field: str) -> str:
    fact = getattr(terms, field)
    name = field.removesuffix("_usd").removesuffix("_pct").replace("_", " ")
    if isinstance(fact, Range):
        amount = s.fmt_range(fact)
    else:
        amount = s.fmt_value(Decimal(fact), Decimal(fact), Unit.USD if field.endswith("_usd") else Unit.PERCENT)
    if Decimal(str(fact.max if isinstance(fact, Range) else fact)) == 0:
        return f"no {name}"
    deducted = " (deducted from loan proceeds)" if field == "origination_fee_pct" and getattr(
        terms, "origination_fee_deducted_from_proceeds", False) else ""
    return f"a {amount} {name}{deducted}"


# --------------------------------------------------------------------------
# Check B: scope
# --------------------------------------------------------------------------


def check_scope(ctx: Context, claim: Claim, rule: PolicyRule) -> list[CheckResult]:
    if claim.claim_type is ClaimType.PROMO_APR:
        return [_promo_scope(ctx, claim, rule)]
    if claim.claim_type in (ClaimType.APPROVAL_STATUS, ClaimType.APPROVAL_ODDS) and rule.scope:
        return [_approval_scope(ctx, claim, rule).model_copy(update={"compared": ["firm_offer", "stage_reached"]})]
    return []  # nothing scope-related to check for this claim type


def _promo_scope(ctx: Context, claim: Claim, rule: PolicyRule) -> CheckResult:
    promos = _promos(ctx.offer)
    if not promos:
        return _result(rule, CheckType.SCOPE, "scope", Outcome.NO_ISSUE,
                       "No promotion to compare scope against (see the rate check).", claim)
    rate_matches = [p for p in promos if claim.value is None
                    or compare(claim.value, Range(min=p.apr, max=p.apr, unit=Unit.PERCENT)).ok]
    covered = sorted({t for p in (rate_matches or promos) for t in p.applies_to}, key=list(TransactionType).index)
    ref = f"{ctx.offer.label} · promos[{', '.join(p.promo_id for p in (rate_matches or promos))}].applies_to"
    compared = [f"promos[{p.promo_id}].applies_to" for p in (rate_matches or promos)]
    expected = f"the promotional APR applies to {s.fmt_txs(covered)} only"
    if claim.negated:
        # "The intro APR does not apply to balance transfers" rules transactions OUT. Read as a
        # promise it would be a false finding on the most honest sentence an ad can carry. Saying
        # a promotion covers less than it does misleads no one (as with an understated rate).
        return _result(rule, CheckType.SCOPE, "scope", Outcome.NO_ISSUE,
                       f"The ad says the promotional APR does not apply to {s.fmt_txs(claim.applies_to)}.",
                       claim, offer_ref=ref, expected=expected, compared=compared)
    if not claim.applies_to:
        return _result(
            rule, CheckType.SCOPE, "scope", Outcome.NEEDS_EVIDENCE,
            "The ad doesn't say which transactions the promotional APR applies to.", claim,
            request_type=RequestType.CLARIFICATION, offer_ref=ref, expected=expected,
            suggestion=f"State which transactions the promotional APR applies to: {s.fmt_txs(covered)}.",
        )
    uncovered = [t for t in claim.applies_to if t not in covered]
    if not uncovered:
        return _result(rule, CheckType.SCOPE, "scope", Outcome.NO_ISSUE,
                       f"The promotion covers {s.fmt_txs(claim.applies_to)}.", claim, offer_ref=ref,
                       expected=expected, compared=compared)
    evidence = claim.scope_quote or claim.quote
    return _result(
        rule, CheckType.SCOPE, "scope", Outcome.FINDING,
        f"The ad ties the promotional APR to {s.fmt_txs(uncovered)}, but {ctx.offer.label} applies it to "
        f"{s.fmt_txs(covered)} only.", claim, quote=evidence, offer_ref=ref, expected=expected,
        suggestion=f'Reword "{evidence}": the promotional APR applies to {s.fmt_txs(covered)} only, '
                   f"not {s.fmt_txs(uncovered)}.",
    )


def _approval_scope(ctx: Context, claim: Claim, rule: PolicyRule) -> CheckResult:
    spec = rule.scope
    terms = ctx.offer.terms
    if claim.negated:
        return _result(rule, CheckType.SCOPE, "approval", Outcome.NO_ISSUE,
                       "The ad denies approval rather than promising it.", claim)
    if claim.claim_type is ClaimType.APPROVAL_ODDS:
        guaranteed = claim.value is not None and any(
            v is not None and v >= 100 for v in (claim.value.min, claim.value.max))
        if spec.forbid_guarantee and guaranteed and not (spec.unless_firm_offer and terms.firm_offer):
            return _result(
                rule, CheckType.SCOPE, "approval", Outcome.FINDING,
                "The ad promises guaranteed approval, which this offer cannot support.", claim,
                offer_ref=f"{ctx.offer.label} · firm_offer", expected="approval is not guaranteed",
                suggestion=f'Remove "{claim.quote}": approval is subject to credit review and is not guaranteed.',
            )
        return _result(rule, CheckType.SCOPE, "approval", Outcome.NO_ISSUE,
                       "No guaranteed approval is promised.", claim)

    if claim.stage is None:
        return _result(
            rule, CheckType.SCOPE, "approval", Outcome.NEEDS_EVIDENCE,
            "The ad describes an approval status, but which stage it claims is unclear.", claim,
            request_type=RequestType.CLARIFICATION,
            suggestion=f'Clarify what "{claim.quote}" says the consumer has been approved for.',
        )
    if spec.stage_limit == "offer":
        limit = getattr(terms, "stage_reached", None)
        if limit is None:
            return _result(rule, CheckType.SCOPE, "approval", Outcome.NO_ISSUE,
                           "This offer has no stage limit to compare against.", claim)
        ref = f"{ctx.offer.label} · stage_reached"
        why = f"this product only reaches {limit.value}"
    else:
        limit = ProcessStage(spec.stage_limit)
        ref = f"{rule.rule_id} · stage_limit"
        why = (f"ClearPath policy allows status language only up to {limit.value}"
               + (" unless the offer is a firm offer of credit" if spec.unless_firm_offer else ""))
    if spec.unless_firm_offer and terms.firm_offer:
        return _result(rule, CheckType.SCOPE, "approval", Outcome.NO_ISSUE,
                       "The offer is a firm offer of credit.", claim, offer_ref=f"{ctx.offer.label} · firm_offer")
    if STAGE_ORDER.index(claim.stage) <= STAGE_ORDER.index(limit):
        return _result(rule, CheckType.SCOPE, "approval", Outcome.NO_ISSUE,
                       f"Claims {claim.stage.value}, within {limit.value}.", claim, offer_ref=ref)
    return _result(
        rule, CheckType.SCOPE, "approval", Outcome.FINDING,
        f"The ad says the consumer has reached {claim.stage.value}, but {why}.",
        claim, offer_ref=ref, expected=f"no further than {limit.value}",
        suggestion=f'Replace "{claim.quote}" with {limit.value} language, e.g. "See what you may qualify for." '
                   f"It is not an approval or a commitment to lend.",
    )


# --------------------------------------------------------------------------
# Check C: companion disclosure
# --------------------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _phrase_around(text: str, quote: str) -> str:
    """The sentence containing the quote (falls back to the quote itself)."""
    start = text.find(quote)
    if start < 0:
        return quote
    pos = 0
    for sentence in _SENTENCE_END.split(text):
        end = pos + len(sentence)
        if pos <= start <= end:
            return sentence
        pos = end + 1
    return quote


def check_disclosure(ctx: Context, claim: Claim, rule: PolicyRule) -> list[CheckResult]:
    spec = rule.disclosure
    # The disclosures belong beside a LISTING of the rate. A sentence that only says where the
    # promotion applies, or doesn't ("the intro APR does not apply to balance transfers"), lists no rate.
    if not _lists_a_rate(claim):
        return []
    results: list[CheckResult] = []
    if spec.label_words and _is_introductory(ctx, claim):
        results.append(_label(ctx, claim, rule))
    triggers = [c for c in ctx.claims if c.claim_type in rule.trigger_claim_types and _lists_a_rate(c)]
    first = min(triggers, key=ctx.position)
    if claim.claim_id == first.claim_id:
        results.append(_companions(ctx, claim, rule))
    return results


_RATE_WORDS = re.compile(r"\d|\bzero\b|\bno interest\b|interest[- ]free", re.IGNORECASE)


def _lists_a_rate(claim: Claim) -> bool:
    """True if the claim's own words state a promotional rate.

    A headline that only implies a promotion ("Move your existing card debt to
    ClearPath") can carry an implied 0% claim, and its scope is still checked.
    But it lists no rate, so the "intro" label and the follow-on APR belong
    beside the sentence that does.
    """
    return claim.value is not None and not claim.negated and bool(_RATE_WORDS.search(claim.quote))


def _is_introductory(ctx: Context, claim: Claim) -> bool:
    candidates = _promos_covering(ctx.offer, claim.applies_to) or _promos(ctx.offer)
    return any(p.introductory for p in candidates)


def _label(ctx: Context, claim: Claim, rule: PolicyRule) -> CheckResult:
    words = rule.disclosure.label_words
    section = ctx.asset.section(claim.section_id)
    phrase = _phrase_around(section.text, claim.quote) if section else claim.quote
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b", re.IGNORECASE)
    if pattern.search(phrase):
        return _result(rule, CheckType.DISCLOSURE, "intro_label", Outcome.NO_ISSUE,
                       "The introductory rate is labeled in the same phrase.", claim)
    return _result(
        rule, CheckType.DISCLOSURE, "intro_label", Outcome.FINDING,
        f'Each listing of an introductory rate needs "{words[0]}" in the same phrase.', claim,
        expected=f'"{words[0]}" next to the rate',
        suggestion=f'Label the rate in "{claim.quote}" as an intro rate, e.g. "0% intro APR".',
    )


def _follow_on_text(ctx: Context, claim: Claim) -> tuple[str, TransactionType]:
    """What the follow-on disclosure should say, from offer facts."""
    covering = _promos_covering(ctx.offer, claim.applies_to)
    txs = [t for p in (covering or _promos(ctx.offer)) for t in p.applies_to]
    tx = txs[0] if txs else TransactionType.PURCHASES
    mapping = find_mapping(ctx.ref.field_map, ctx.offer, claim.model_copy(
        update={"claim_type": ClaimType.ONGOING_APR, "applies_to": [tx]}))
    apr = getattr(ctx.offer.terms, mapping.field) if mapping else None
    variable = getattr(ctx.offer.terms, "apr_is_variable", False)
    if apr is None:
        return "the APR that applies after the promotion ends", tx
    return s.follow_on_sentence(apr, tx, variable), tx


def _companions(ctx: Context, claim: Claim, rule: PolicyRule) -> CheckResult:
    spec = rule.disclosure
    sections_checked = [sec.id for sec in ctx.asset.sections]
    follow_on, _ = _follow_on_text(ctx, claim)
    excerpt = ctx.asset.completeness is Completeness.EXCERPT

    def companion_matches(c: Claim) -> bool:
        # A disclosure for a different transaction type doesn't count: a purchase
        # APR can't disclose what happens after a balance-transfer promotion.
        return not c.applies_to or not claim.applies_to or bool(set(c.applies_to) & set(claim.applies_to))

    companions = [c for c in ctx.claims if c.claim_type in spec.companion_claim_types
                  and not c.negated and companion_matches(c)]
    same = [c for c in companions if c.section_id == claim.section_id]
    elsewhere = [c for c in companions if c.section_id != claim.section_id]
    in_footnotes = [c for c in elsewhere if (sec := ctx.asset.section(c.section_id)) and sec.role is SectionRole.FOOTNOTE]
    in_body = [c for c in elsewhere if c not in in_footnotes]
    missing_duration = spec.require_duration and claim.duration is None

    common = dict(sections_checked=sections_checked, expected=follow_on,
                  offer_ref=f"{ctx.offer.label} · post-promotional APR")
    where = f'the paragraph with the first listing ("{claim.quote}")'

    if same and not missing_duration:
        return _result(rule, CheckType.DISCLOSURE, "follow_on_terms", Outcome.NO_ISSUE,
                       "The promotional period and the follow-on APR are in the same paragraph as the first listing.",
                       claim, **common)
    if same and missing_duration:
        outcome, req = (Outcome.NEEDS_EVIDENCE, RequestType.MISSING_MATERIAL) if excerpt else (Outcome.FINDING, None)
        return _result(rule, CheckType.DISCLOSURE, "follow_on_terms", outcome,
                       "The ad doesn't say when the promotional rate ends.", claim, request_type=req, **common,
                       suggestion=f"State how long the promotional rate lasts in {where}.")
    if in_body:
        return _result(
            rule, CheckType.DISCLOSURE, "follow_on_terms", Outcome.NEEDS_EVIDENCE,
            f"The follow-on APR appears in section {in_body[0].section_id}, not in {where}. The safe harbor "
            "is the same paragraph; whether this placement is close and prominent enough needs reviewer judgment.",
            claim, request_type=RequestType.PLACEMENT, **common,
            suggestion=f'Move the follow-on APR into {where}: "{follow_on}"',
        )
    if in_footnotes:
        return _result(
            rule, CheckType.DISCLOSURE, "follow_on_terms", Outcome.FINDING,
            f"The follow-on APR appears only in a footnote ({in_footnotes[0].section_id}). A footnote is never "
            "close enough to the promotional rate.", claim, **common,
            suggestion=f'Move the follow-on APR out of the footnote and into {where}: "{follow_on}"',
        )
    if excerpt:
        return _result(
            rule, CheckType.DISCLOSURE, "follow_on_terms", Outcome.NEEDS_EVIDENCE,
            f"This excerpt doesn't show the follow-on APR (checked: {', '.join(sections_checked)}). "
            "It may appear in parts of the asset that weren't submitted.", claim,
            request_type=RequestType.MISSING_MATERIAL, **common,
            suggestion="Submit the complete asset so the promotional-rate disclosures can be checked.",
        )
    return _result(
        rule, CheckType.DISCLOSURE, "follow_on_terms", Outcome.FINDING,
        f"The ad never states the APR that applies after the promotion (checked: {', '.join(sections_checked)}).",
        claim, **common,
        suggestion=f'Add to {where}: "{follow_on}"',
    )


# --------------------------------------------------------------------------
# Review: run every applicable check, dedupe, and prioritize
# --------------------------------------------------------------------------

CHECKS = {CheckType.VALUE: check_value, CheckType.SCOPE: check_scope, CheckType.DISCLOSURE: check_disclosure}
_OUTCOME_RANK = {Outcome.FINDING: 0, Outcome.NEEDS_EVIDENCE: 1, Outcome.NO_ISSUE: 2}
_KIND_RANK = {RuleKind.REGULATORY: 0, RuleKind.INTERNAL: 1}


def review(asset: Asset, claims: list[Claim], ref: ReferenceData) -> Review:
    resolved = resolve_offer(ref.catalog, asset.offer_id, asset.campaign_date)
    if isinstance(resolved, NeedsInfo):
        return Review(asset_id=asset.asset_id, needs_info=resolved)

    ctx = Context(asset, claims, resolved, ref)
    results: list[CheckResult] = []
    for claim in claims:
        claim_results: list[CheckResult] = []
        for rule in ref.policies.rules_for(resolved.product, claim.claim_type, asset.channel):  # never judgment-only
            for check in rule.checks:
                claim_results += CHECKS[check](ctx, claim, rule)
        if not claim_results:  # a claim must never leave review without an outcome
            claim_results.append(_result(
                ref.policies.fallback, CheckType.VALUE, "substantiation", Outcome.NEEDS_EVIDENCE,
                "No check applies to this claim, so it needs a reviewer's look.", claim,
                request_type=RequestType.SUBSTANTIATION,
                suggestion=f'Provide evidence that supports "{claim.quote}", or remove the claim.',
            ))
        results += claim_results

    return Review(asset_id=asset.asset_id, offer_label=resolved.label,
                  results=_prioritize(_dedupe(results), ctx))


def _dedupe(results: list[CheckResult]) -> list[CheckResult]:
    """Two claims on the same words can trigger the same rule twice; keep the worst."""
    best: dict[tuple, CheckResult] = {}
    for r in results:
        key = (r.rule_id, r.check, r.aspect, r.section_id, r.quote)
        if key not in best or _OUTCOME_RANK[r.outcome] < _OUTCOME_RANK[best[key].outcome]:
            best[key] = r
    return list(best.values())


def _prioritize(results: list[CheckResult], ctx: Context) -> list[CheckResult]:
    claims = {c.claim_id: c for c in ctx.claims}

    def key(r: CheckResult):
        pos = ctx.position(claims[r.claim_id]) if r.claim_id in claims else (999, 0)
        return (_OUTCOME_RANK[r.outcome], _KIND_RANK[r.rule_kind], pos, r.rule_id, r.aspect)

    return sorted(results, key=key)
