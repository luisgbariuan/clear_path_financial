"""End-to-end review: text or asset in, review out.

The steps stay independently callable, so the UI and the evaluation share one
path:
    ingest(files)          -> documents       (clearpath.ingest)
    segment(text)          -> sections        (clearpath.segment)
    extract(asset)         -> verified claims (clearpath.extract)
    review(asset, claims)  -> tier 1 results  (clearpath.checks)
    judge(asset, offer)    -> tier 2/3 flags  (clearpath.judge)
    combine(review, flags) -> one review      (clearpath.judge)

Extraction and the open review are independent model calls, so they run at
the same time.
"""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from clearpath.catalog import resolve_offer
from clearpath.checks import ReferenceData, Review, review
from clearpath.extract import ExtractionResult, extract
from clearpath.ingest import Document
from clearpath.judge import JudgmentResult, combine, judge
from clearpath.llm import LLM, CallMeta
from clearpath.locate import figures, numbers
from clearpath.models import Asset, Channel, Completeness, Fidelity, Model, Offer, Product
from clearpath.segment import segment


class ReviewRun(Model):
    asset: Asset | None = None
    extraction: ExtractionResult | None = None
    judgment: JudgmentResult | None = None
    review: Review | None = None
    complete: bool  # False: some evidence couldn't be verified or a step failed
    problems: list[str] = []
    notes: list[str] = []  # from the file converter: what it couldn't read, unverified layout hints
    # Reasons a person must read this ad in full even if nothing was found: a figure no
    # check picked up, hidden text left out of a page, an ad that names another product.
    needs_look: list[str] = []
    segmentation_fallback: bool = False
    cached: bool = False  # any step was served from a recording instead of a live call
    seconds: float = 0.0
    calls: list[CallMeta] = []  # every model call, for timing and cost


def review_asset(asset: Asset, llm: LLM, ref: ReferenceData) -> ReviewRun:
    started = time.perf_counter()
    offer = resolve_offer(ref.catalog, asset.offer_id, asset.campaign_date)
    offer = offer if isinstance(offer, Offer) else None  # unresolved: the open review sees no facts
    with ThreadPoolExecutor(max_workers=2) as pool:
        extracting = pool.submit(extract, asset, llm)
        judging = pool.submit(judge, asset, offer, ref.policies, llm)
        extraction, judgment = extracting.result(), judging.result()

    result = review(asset, extraction.claims, ref) if extraction.claims or extraction.complete else None
    if result is not None and judgment.complete:
        result = combine(result, judgment, asset, ref.policies)
    needs_look = list(asset.source_warnings)
    if offer is not None and (warning := wrong_offer_warning(asset, offer)):
        needs_look.append(warning)
    if result is not None and (unread := unread_figures(asset, extraction, result)):
        needs_look.append("No check picked up these figures, so read them yourself: " + ", ".join(unread) + ".")
    calls = extraction.calls + judgment.calls
    return ReviewRun(calls=calls, needs_look=needs_look,
        asset=asset, extraction=extraction, judgment=judgment, review=result,
        complete=extraction.complete and judgment.complete,
        problems=extraction.problems + judgment.problems, cached=any(c.cached for c in calls),
        seconds=round(time.perf_counter() - started, 2),
    )


# -- reasons a person must look, found in code ---------------------------------------------------

# Words that name each product. Used only to warn when an ad looks like it was filed
# under the wrong offer: a wrong offer would silently change every check.
_PRODUCT_WORDS = {
    Product.CREDIT_CARD: (r"\bcards?\b", "a card"),
    Product.PERSONAL_LOAN: (r"\bloans?\b", "a loan"),
    Product.MORTGAGE_PREQUAL: (r"\bmortgages?\b|\bhome loans?\b|\bpre-?qualif|\bhome ?buy", "a mortgage"),
}


def wrong_offer_warning(asset: Asset, offer: Offer) -> str | None:
    """A warning if the ad names another product and never its own. Quiet when unsure."""
    text = " ".join(s.text for s in asset.sections).lower()
    own_words, own = _PRODUCT_WORDS[offer.product]
    if re.search(own_words, text):
        return None
    for product, (words, other) in _PRODUCT_WORDS.items():
        if product is not offer.product and re.search(words, text):
            return (f"This ad mentions {other} and never {own}, but it was checked against {offer.name} "
                    f"({offer.offer_id}). Make sure the offer is right.")
    return None


def unread_figures(asset: Asset, extraction: ExtractionResult, result: Review) -> list[str]:
    """Rates, amounts, and periods in the ad that no claim, result, or AI flag quotes.

    A quote can be verified; a claim the model never returned can't. This is the
    check on that gap: every figure the ad states must show up in something the
    review produced. It also catches an ad that tells the model to report nothing.
    """
    read = [f"{c.quote} {c.scope_quote or ''}" for c in extraction.claims]
    read += [r.quote or "" for r in result.results + result.superseded]
    read += [f.quote for f in result.advisory + result.duplicates]
    seen = {_number(n) for n in numbers(" ".join(read))}
    unread: list[str] = []
    for section in asset.sections:
        for words, values in figures(section.text):
            if any(_number(v) not in seen for v in values) and words not in unread:
                unread.append(words)
    return unread


def _number(text: str) -> Decimal | str:
    try:
        return Decimal(text)
    except InvalidOperation:
        return text


def review_text(text: str, *, asset_id: str, title: str, channel: Channel, completeness: Completeness,
                offer_id: str, campaign_date: date, llm: LLM, ref: ReferenceData,
                fidelity: Fidelity = Fidelity.EXACT, source: str | None = None,
                source_warnings: list[str] | None = None) -> ReviewRun:
    """Review pasted copy: segment it into sections first, then review the asset."""
    started = time.perf_counter()
    seg = segment(text, llm)
    if not seg.sections:
        return ReviewRun(complete=False, problems=seg.problems)
    asset = Asset(asset_id=asset_id, title=title, channel=channel, completeness=completeness,
                  offer_id=offer_id, campaign_date=campaign_date, sections=seg.sections,
                  fidelity=fidelity, source=source, source_warnings=source_warnings or [])
    run = review_asset(asset, llm, ref)
    return run.model_copy(update={
        "problems": seg.problems + run.problems,
        "segmentation_fallback": seg.fallback,
        "cached": run.cached or bool(seg.meta and seg.meta.cached),
        "calls": ([seg.meta] if seg.meta else []) + run.calls,
        "seconds": round(time.perf_counter() - started, 2),
    })


class AssetDefaults(Model):
    """What the reviewer sets once per upload. Spreadsheet columns can override it per row."""

    channel: Channel
    completeness: Completeness
    offer_id: str
    campaign_date: date


# What the upload form starts with. The files in demo-uploads/ were recorded with these,
# so uploading them with the form untouched answers from the cache.
FORM_DEFAULTS = AssetDefaults(channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                              campaign_date=date(2026, 12, 1))


def document_defaults(doc: Document, defaults: AssetDefaults) -> AssetDefaults:
    """The upload's defaults with the document's own metadata (spreadsheet columns) applied.

    Raises ValueError with a readable message if a column holds an invalid value.
    """
    meta = {k: v for k, v in doc.overrides.items() if k in AssetDefaults.model_fields}
    for key in ("channel", "completeness"):  # "Landing page" -> "landing_page"
        if key in meta:
            meta[key] = re.sub(r"[\s\-]+", "_", meta[key].strip().lower())
    if "offer_id" in meta:
        meta["offer_id"] = meta["offer_id"].strip().upper()
    try:
        return AssetDefaults.model_validate(defaults.model_dump() | meta)
    except ValidationError as e:
        bad = ", ".join(f"{err['loc'][0]} = {meta.get(err['loc'][0])!r}" for err in e.errors())
        raise ValueError(f"{doc.name}: invalid metadata ({bad}).") from None


def review_document(doc: Document, defaults: AssetDefaults, llm: LLM, ref: ReferenceData) -> ReviewRun:
    """Review one ingested document (a file, an attachment, or a spreadsheet row)."""
    try:
        merged = document_defaults(doc, defaults)
    except ValueError as e:
        return ReviewRun(complete=False, problems=[str(e)])
    run = review_text(
        doc.text, asset_id=doc.overrides.get("asset_id") or _slug(doc.name),
        title=doc.overrides.get("title") or doc.name, **merged.model_dump(), llm=llm, ref=ref,
        fidelity=doc.fidelity, source=doc.name, source_warnings=doc.warnings)
    return run.model_copy(update={"notes": document_notes(doc)})


def document_notes(doc: Document) -> list[str]:
    """What the converter couldn't read, plus the transcriber's layout hints (unverified)."""
    return list(doc.notes) + [f"Layout hint (model-observed, unverified): {n}" for n in doc.visual_notes]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "asset"
