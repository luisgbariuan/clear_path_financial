"""Stage 8: the evaluation's scoring rules, and that the committed reports reproduce."""

from __future__ import annotations

import json

import pytest

from clearpath.dataset import AdLabels
from clearpath.evaluate import RESULTS, Raised, evaluate, markdown, overlap, score

AD = ("Subject: Personal loans from 6.49% APR\n\nPay off high-interest debt with a ClearPath personal loan. "
      "Rates from 6.49% APR. No application fee.")
LABELS = AdLabels.model_validate({
    "expect": [
        {"kind": "problem", "category": "rate", "quote": "Subject: Personal loans from 6.49% APR", "why": "w"},
        {"kind": "problem", "category": "rate", "quote": "Rates from 6.49% APR.", "why": "w"},
    ],
    "also_ok": [{"kind": "question", "category": "substantiation", "quote": "Pay off high-interest debt", "why": "w"}],
    "clean": [{"quote": "No application fee.", "why": "w"}],
})


def _r(kind, quote, source="tier1"):
    return Raised(kind=kind, quote=quote, source=source)


def test_overlap_uses_positions_in_the_ad():
    assert overlap("Rates from 6.49% APR", "Rates from 6.49% APR.", AD) == 1.0
    assert overlap("from 6.49% APR", "Rates from 6.49% APR.", AD) == 1.0
    assert overlap("No application fee", "Rates from 6.49% APR.", AD) == 0.0


def test_each_result_matches_one_label_and_kinds_must_agree():
    s = score([_r("problem", "Personal loans from 6.49% APR"), _r("question", "Rates from 6.49% APR")], LABELS, AD)
    assert s.caught == ["problem: Subject: Personal loans from 6.49% APR"]
    assert s.wrong_kind == ["problem: Rates from 6.49% APR."] and not s.missed


def test_one_long_quote_cant_catch_everything():
    """A result quoting a whole passage matches at most one label."""
    s = score([_r("problem", AD)], LABELS, AD)
    assert len(s.caught) <= 1 and len(s.missed) >= 1


def test_false_alarms_unlabeled_and_neutral_results():
    s = score([
        _r("problem", "No application fee"),  # a true claim called a problem
        _r("question", "Pay off high-interest debt"),  # also_ok: neutral
        _r("problem", "with a ClearPath personal loan"),  # nothing labeled there
        _r("problem", "Rates from 6.49% APR."), _r("problem", "Rates from 6.49% APR"),  # second one is a duplicate
    ], LABELS, AD)
    assert len(s.caught) == 1 and len(s.false_alarms) == 1 and len(s.unlabeled) == 1 and len(s.neutral) == 2


def test_a_question_on_a_true_claim_isnt_a_false_alarm_but_is_unlabeled():
    s = score([_r("question", "No application fee")], LABELS, AD)
    assert not s.false_alarms and len(s.unlabeled) == 1


# -- the committed reports reproduce ------------------------------------------------------------


@pytest.mark.parametrize("split", ["dev", "holdout", "hard"])
def test_committed_results_reproduce_exactly(split):
    """`python -m clearpath.evaluate` replays recorded answers; the reports must not change."""
    committed = RESULTS / f"{split}.json"
    if not committed.exists():
        pytest.skip(f"{split} not run yet")
    report = evaluate(split)
    assert report == json.loads(committed.read_text(encoding="utf-8"))
    assert markdown(report) == (RESULTS / f"{split}.md").read_text(encoding="utf-8")


def test_the_blind_holdout_run_is_archived_with_the_frozen_configuration():
    from clearpath.evaluate import FROZEN
    frozen = json.loads((RESULTS / f"holdout-frozen-{FROZEN[:8]}.json").read_text(encoding="utf-8"))
    assert frozen["fingerprint"] == FROZEN and frozen["split"] == "holdout"
