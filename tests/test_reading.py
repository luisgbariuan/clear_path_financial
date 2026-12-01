"""Stage 3a: quote locator, segmentation, extraction validation (fake model)."""

from __future__ import annotations

from datetime import date

import pytest

from clearpath.checks import load_reference_data
from clearpath.extract import extract
from clearpath.llm import LLM, CallMeta, LLMError, Mode
from clearpath.locate import MatchTier, locate
from clearpath.models import Asset, Outcome, SectionRole
from clearpath.pipeline import review_asset, review_text
from clearpath.segment import segment, split_lines


class FakeLLM:
    """Stands in for LLM.call(): returns queued answers per step, or raises."""

    def __init__(self, **answers):
        self.answers = {step: list(items) for step, items in answers.items()}
        self.calls: list[str] = []

    def call(self, step, system, user, output_model):
        self.calls.append(step)
        queue = self.answers.get(step) or []
        if not queue:
            raise LLMError(f"no fake answer for {step}")
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return output_model.model_validate(answer), CallMeta(step=step, model="fake", seconds=0.0)


# -- locate ------------------------------------------------------------------

TEXT = "Pay 0% intro APR on new purchases for 12 months.\r\nAfter that, a 19.99%–27.99% variable purchase APR applies."


@pytest.mark.parametrize(
    ("quote", "tier", "source"),
    [
        ("Pay 0% intro APR on new purchases", MatchTier.EXACT, "Pay 0% intro APR on new purchases"),
        ("after that, a 19.99%-27.99% variable", MatchTier.NORMALIZED, "After that, a 19.99%–27.99% variable"),
        ("for 12 months. After that", MatchTier.NORMALIZED, "for 12 months.\r\nAfter that"),
        ("Pay 0% intro APR on new purchse for 12 months", MatchTier.FUZZY, "Pay 0% intro APR on new purchases for 12 months"),
    ],
)
def test_locate_returns_the_source_span(quote, tier, source):
    match = locate(quote, TEXT)
    assert match.tier is tier
    assert match.text == source == TEXT[match.start:match.end]


@pytest.mark.parametrize("quote", [
    "a 17.99%-27.99% variable purchase APR",  # fuzzy-close, but a number changed
    "Pay 0% intro APR on new purchases for 18 months",
    "transfer a balance",  # simply not there
    "",
])
def test_locate_rejects(quote):
    assert locate(quote, TEXT) is None


# -- segmentation ---------------------------------------------------------------

AD = "Move your debt to ClearPath\r\nPay 0% intro APR for 12 months.\r\nNo annual fee.\r\n\r\n*Terms apply."


def _groups(*items):
    return {"paragraphs": [{"first_line": a, "last_line": b, "role": r} for a, b, r in items]}


def test_split_lines_marks_blank_line_boundaries():
    lines = split_lines(AD)
    assert [ln.number for ln in lines] == [1, 2, 3, 4]
    assert [ln.blank_before for ln in lines] == [False, False, False, True]


def test_segment_cuts_original_text_at_model_line_ranges():
    llm = FakeLLM(segment=[_groups((1, 1, "headline"), (2, 3, "body"), (4, 4, "footnote"))])
    result = segment(AD, llm)
    assert not result.fallback
    assert [(s.id, s.role, s.text) for s in result.sections] == [
        ("s1", SectionRole.HEADLINE, "Move your debt to ClearPath"),
        ("s2", SectionRole.BODY, "Pay 0% intro APR for 12 months.\r\nNo annual fee."),  # original CRLF kept
        ("s3", SectionRole.FOOTNOTE, "*Terms apply."),
    ]


@pytest.mark.parametrize("bad", [
    _groups((1, 1, "headline"), (3, 4, "body")),  # gap: line 2 missing
    _groups((1, 2, "headline"), (2, 4, "body")),  # overlap
    _groups((1, 1, "headline"), (2, 4, "body")),  # spans the blank line
    _groups((1, 1, "headline")),  # lines left over
])
def test_invalid_model_grouping_falls_back_to_blank_lines(bad):
    result = segment(AD, FakeLLM(segment=[bad]))
    assert result.fallback and result.problems
    assert [s.text for s in result.sections] == [
        "Move your debt to ClearPath\r\nPay 0% intro APR for 12 months.\r\nNo annual fee.", "*Terms apply."]


def test_segment_falls_back_when_the_model_call_fails():
    result = segment("Low rates for everyone", FakeLLM())
    assert result.fallback
    assert result.sections[0].role is SectionRole.HEADLINE  # short first paragraph


def test_unicode_paragraph_separator_is_a_hard_boundary():
    text = "Pay 0% intro APR. After that, 19.99%."
    lines = split_lines(text)
    assert lines[1].blank_before
    # grouping across it is rejected, so the fallback keeps two sections
    result = segment(text, FakeLLM(segment=[_groups((1, 2, "body"))]))
    assert result.fallback and len(result.sections) == 2


# -- extraction validation ----------------------------------------------------------

ASSET = Asset(
    asset_id="a1", title="t", channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
    campaign_date=date(2026, 12, 1),
    sections=[
        {"id": "headline", "role": "headline", "text": "Move your existing card debt to ClearPath and pay 0% intro APR for 12 months."},
        {"id": "fn1", "role": "footnote", "text": "*After that, a 19.99%–27.99% variable purchase APR applies."},
    ],
)


def _claim(cid, quote, section="headline", **kw):
    return {"claim_id": cid, "claim_type": kw.pop("claim_type", "promo_apr"), "description": "d",
            "quote": quote, "section_id": section, **kw}


def test_verified_claims_carry_source_text_and_corrected_sections():
    llm = FakeLLM(extract=[{"claims": [
        _claim("c1", "pay 0% intro apr for 12 months", applies_to=["balance_transfers"],
               scope_quote="Move your existing card debt"),
        _claim("c2", "After that, a 19.99%-27.99% variable purchase APR applies.", section="headline",
               claim_type="ongoing_apr"),  # wrong section, normalized dash
    ]}])
    result = extract(ASSET, llm)
    assert result.complete and not result.dropped
    c1, c2 = result.claims
    assert c1.quote == "pay 0% intro APR for 12 months"
    assert c2.section_id == "fn1"
    assert c2.quote == "*After that, a 19.99%–27.99% variable purchase APR applies."[1:]
    assert {q.tier for q in result.quote_checks} == {MatchTier.EXACT, MatchTier.NORMALIZED}


def test_unfound_quote_is_repaired_once_then_verified():
    llm = FakeLLM(
        extract=[{"claims": [_claim("c1", "shift your balances to ClearPath")]}],
        repair=[{"quote": "Move your existing card debt to ClearPath"}],
    )
    result = extract(ASSET, llm)
    assert result.complete and result.claims[0].quote == "Move your existing card debt to ClearPath"
    assert result.quote_checks[0].repaired and llm.calls == ["extract", "repair"]


def test_unverifiable_quote_drops_the_claim_and_marks_review_incomplete():
    llm = FakeLLM(
        extract=[{"claims": [_claim("c1", "Guaranteed approval for everyone")]}],
        repair=[{"quote": "Guaranteed approval for everyone"}],  # repair can't find it either
    )
    result = extract(ASSET, llm)
    assert not result.complete and result.dropped == ["c1"] and result.claims == []
    assert "could not be found" in result.problems[0]


def test_corrupted_scope_quote_marks_review_incomplete():
    """The spike saw the model stuff a field into scope_quote; that must not pass silently."""
    llm = FakeLLM(
        extract=[{"claims": [_claim("c1", "pay 0% intro APR for 12 months", applies_to=["balance_transfers"],
                                    scope_quote="already approved','stage':'approval'}")]}],
        repair=[{"quote": ""}],
    )
    result = extract(ASSET, llm)
    assert not result.complete
    assert result.claims[0].scope_quote is None
    assert "scope evidence" in result.problems[0]


def test_failed_extraction_gives_an_incomplete_run_not_a_clean_one():
    run = review_asset(ASSET, FakeLLM(extract=[LLMError("timeout")]), load_reference_data())
    assert not run.complete and run.review is None
    assert "Claim extraction failed" in run.problems[0]


def test_pipeline_reviews_verified_claims():
    llm = FakeLLM(extract=[{"claims": [
        _claim("c1", "pay 0% intro APR for 12 months", duration={"min": 12, "max": 12, "unit": "months"},
               value={"min": 0, "max": 0, "unit": "percent"}, applies_to=["balance_transfers"],
               scope_quote="Move your existing card debt"),
        _claim("c2", "After that, a 19.99%–27.99% variable purchase APR applies.", section="fn1",
               claim_type="ongoing_apr", applies_to=["purchases"],
               value={"min": 19.99, "max": 27.99, "unit": "percent", "qualifier": "range"}),
    ]}], judge=[{"issues": []}])
    run = review_asset(ASSET, llm, load_reference_data())
    assert run.complete
    findings = {(r.rule_id, r.aspect) for r in run.review.by_outcome(Outcome.FINDING)}
    assert findings == {("REG-ACTUAL-TERMS", "scope"), ("REG-PROMO-DISCLOSURE", "follow_on_terms")}


def test_review_text_segments_then_reviews():
    llm = FakeLLM(
        segment=[_groups((1, 1, "headline"))],
        extract=[{"claims": []}],
        judge=[{"issues": []}],
    )
    run = review_text("Low rates for everyone.", asset_id="x", title="x", channel="social", completeness="complete",
                      offer_id="CARD-MAIN", campaign_date=date(2026, 12, 1), llm=llm, ref=load_reference_data())
    assert run.complete and run.asset.sections[0].role is SectionRole.HEADLINE and run.review.results == []


# -- recordings ------------------------------------------------------------------------


def test_replay_without_a_recording_is_an_error(tmp_path):
    llm = LLM(mode=Mode.REPLAY, recordings=tmp_path)
    from clearpath.extract import Extraction
    with pytest.raises(LLMError, match="No recording"):
        llm.call("extract", "sys", "user", Extraction)


def test_replay_serves_a_saved_recording_marked_cached(tmp_path):
    from clearpath.extract import Extraction
    llm = LLM(mode=Mode.REPLAY, recordings=tmp_path)
    path = llm._path("extract", llm._key("extract", "sys", "user", Extraction))
    llm._save(path, Extraction(claims=[]), CallMeta(step="extract", model="m", seconds=1.0))
    output, meta = llm.call("extract", "sys", "user", Extraction)
    assert output.claims == [] and meta.cached
