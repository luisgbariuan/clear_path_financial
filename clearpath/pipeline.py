"""End-to-end review: text or asset in, review out.

The three steps stay independently callable (the brief asks for this so the
UI and the evaluation share one path):
    segment(text)          -> sections        (clearpath.segment)
    extract(asset)         -> verified claims (clearpath.extract)
    review(asset, claims)  -> results         (clearpath.checks)
"""

from __future__ import annotations

import time
from datetime import date

from clearpath.checks import ReferenceData, Review, review
from clearpath.extract import ExtractionResult, extract
from clearpath.llm import LLM
from clearpath.models import Asset, Channel, Completeness, Model
from clearpath.segment import segment


class ReviewRun(Model):
    asset: Asset | None = None
    extraction: ExtractionResult | None = None
    review: Review | None = None
    complete: bool  # False: some evidence couldn't be verified or a step failed
    problems: list[str] = []
    segmentation_fallback: bool = False
    cached: bool = False  # any step was served from a recording instead of a live call
    seconds: float = 0.0


def review_asset(asset: Asset, llm: LLM, ref: ReferenceData) -> ReviewRun:
    started = time.perf_counter()
    extraction = extract(asset, llm)
    result = review(asset, extraction.claims, ref) if extraction.claims or extraction.complete else None
    return ReviewRun(
        asset=asset, extraction=extraction, review=result, complete=extraction.complete,
        problems=list(extraction.problems), cached=any(c.cached for c in extraction.calls),
        seconds=round(time.perf_counter() - started, 2),
    )


def review_text(text: str, *, asset_id: str, title: str, channel: Channel, completeness: Completeness,
                offer_id: str, campaign_date: date, llm: LLM, ref: ReferenceData) -> ReviewRun:
    """Review pasted copy: segment it into sections first, then review the asset."""
    started = time.perf_counter()
    seg = segment(text, llm)
    if not seg.sections:
        return ReviewRun(complete=False, problems=seg.problems)
    asset = Asset(asset_id=asset_id, title=title, channel=channel, completeness=completeness,
                  offer_id=offer_id, campaign_date=campaign_date, sections=seg.sections)
    run = review_asset(asset, llm, ref)
    return run.model_copy(update={
        "problems": seg.problems + run.problems,
        "segmentation_fallback": seg.fallback,
        "cached": run.cached or bool(seg.meta and seg.meta.cached),
        "seconds": round(time.perf_counter() - started, 2),
    })
