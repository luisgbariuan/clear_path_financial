"""The brief's example ad, step by step, from recordings (no API key, no cost).

The ad: an affiliate headline that offers 0% intro APR on "existing card debt"
(balance transfers), while the approved promotion covers purchases only. Each
step does what the screens do when a person edits an ad and checks it again.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from clearpath import view
from clearpath.checks import load_reference_data
from clearpath.llm import LLM, Mode
from clearpath.models import Asset, Outcome
from clearpath.pipeline import review_asset
from clearpath.rewrite import rewrite
from clearpath.workflow import Status, route

ROOT = Path(__file__).resolve().parent.parent
EDIT_1 = "Pay 0% intro APR on new purchases for 12 months."
EDIT_2 = EDIT_1 + " After that, a 19.99%–27.99% variable purchase APR applies."


@pytest.fixture(scope="module")
def ref():
    return load_reference_data()


@pytest.fixture(scope="module")
def llm():
    return LLM(mode=Mode.REPLAY, recordings=ROOT / "recordings")


def _checked(llm, ref) -> view.WorkItem:
    item = view.load_preset(ROOT / "samples" / "card-demo.yaml")
    view.add_revision(item, view.first_review(item, llm, ref))
    return item


def _edit(item: view.WorkItem, llm, ref, **changes) -> None:
    """Change the headline or a detail and check the ad again, as the Edit box does."""
    text = changes.pop("text", item.asset.sections[0].text)
    sections = [{"id": s.id, "role": s.role, "text": text} for s in item.asset.sections]
    edited = Asset.model_validate(item.asset.model_dump() | changes | {"sections": sections})
    view.add_revision(item, review_asset(edited, llm, ref))


def _problems(item: view.WorkItem) -> set[str]:
    return {f"{r.rule_id}/{r.aspect}" for r in item.latest.review.by_outcome(Outcome.FINDING)}


def test_as_written_it_has_two_problems(llm, ref):
    item = _checked(llm, ref)
    assert item.latest.complete, item.latest.problems
    assert _problems(item) == {"REG-ACTUAL-TERMS/scope", "REG-PROMO-DISCLOSURE/follow_on_terms"}
    assert route(item.latest)[0] is Status.NEEDS_REVIEW


def test_each_edit_clears_what_it_fixes(llm, ref):
    item = _checked(llm, ref)
    _edit(item, llm, ref, text=EDIT_1)  # purchases, not balances: the scope problem goes
    assert _problems(item) == {"REG-PROMO-DISCLOSURE/follow_on_terms"}
    diff = view.changes(item.runs[-2].review, item.latest.review)
    assert (len(diff.cleared), len(diff.still_open), len(diff.new)) == (1, 1, 0)
    _edit(item, llm, ref, text=EDIT_2)  # the APR after the promotion, in the same paragraph
    assert not _problems(item) and route(item.latest)[0] is Status.FAST_LANE


def test_a_later_campaign_date_is_checked_against_the_next_offer_version(llm, ref):
    item = _checked(llm, ref)
    _edit(item, llm, ref, campaign_date=date(2027, 2, 1))  # from 2027 the promotion covers transfers too
    assert view.coverage(item.latest, ref).offer == "CARD-MAIN v2"
    assert "REG-ACTUAL-TERMS/scope" not in _problems(item)
    assert any(r.tier == 2 for r in item.latest.review.results)  # the 60-day condition, found by AI


def test_the_suggested_fix_passes_the_same_check(llm, ref):
    item = _checked(llm, ref)
    fix = rewrite(item.latest, {}, llm, ref)
    assert fix.status == "passed" and route(fix.passed.run)[0] is Status.FAST_LANE
