"""Stage 6: the workflow (queue, routing, decisions, audit log), with a fake model."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta

import pytest

from clearpath import view
from clearpath.checks import load_reference_data
from clearpath.models import Asset
from clearpath.pipeline import AssetDefaults, review_asset
from clearpath.workflow import Status, Workflow, WorkflowError, route
from tests.test_reading import FakeLLM

REF = load_reference_data()
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
BAD = "Move your existing card debt to ClearPath and pay 0% intro APR for 12 months."
GOOD = "Pay 0% intro APR on new purchases for 12 months. After that, a 19.99%–27.99% variable purchase APR applies."
PROMO_BT = {"claim_id": "c1", "claim_type": "promo_apr", "description": "d", "quote": "pay 0% intro APR for 12 months",
            "section_id": "headline", "applies_to": ["balance_transfers"], "scope_quote": "Move your existing card debt",
            "value": {"min": 0, "max": 0, "unit": "percent"}, "duration": {"min": 12, "max": 12, "unit": "months"}}
PROMO_OK = PROMO_BT | {"quote": "Pay 0% intro APR on new purchases for 12 months", "applies_to": ["purchases"],
                       "scope_quote": "on new purchases"}
FOLLOW_ON = {"claim_id": "c2", "claim_type": "ongoing_apr", "description": "d", "section_id": "headline",
             "quote": "After that, a 19.99%–27.99% variable purchase APR applies.", "applies_to": ["purchases"],
             "value": {"min": 19.99, "max": 27.99, "unit": "percent", "qualifier": "range"}}


def _asset(text, **kw):
    return Asset(asset_id="ad1", title="t", channel="affiliate", completeness=kw.pop("completeness", "complete"),
                 offer_id="CARD-MAIN", campaign_date=date(2026, 12, 1),
                 sections=[{"id": "headline", "role": "headline", "text": text}], **kw)


def _run(text, claims, flags=(), **kw):
    issues = [{"quote": q, "section_id": "headline", "problem": "p", "offer_facts": [], "rule_ids": [],
               "suggestion": None} for q in flags]
    return review_asset(_asset(text, **kw), FakeLLM(extract=[{"claims": claims}], judge=[{"issues": issues}]), REF)


def _item(run, id_="ad1"):
    item = view.WorkItem(id=id_, name="Card headline", defaults=AssetDefaults(
        channel="affiliate", completeness="complete", offer_id="CARD-MAIN", campaign_date=date(2026, 12, 1)))
    item.runs.append(run)
    item.asset = run.asset
    return item


# -- routing -------------------------------------------------------------------------------


def test_clean_complete_ads_go_to_the_fast_lane_even_with_ai_flags():
    status, reason = route(_run(GOOD, [PROMO_OK, FOLLOW_ON], flags=["Pay 0%"]))
    assert status is Status.FAST_LANE and "1 possible issue flagged by AI" in reason


def test_ads_with_open_items_need_review():
    status, reason = route(_run(BAD, [PROMO_BT]))
    assert status is Status.NEEDS_REVIEW and reason.startswith("2 problems to fix")


@pytest.mark.parametrize(("change", "reason"), [
    ({"fidelity": "transcribed"}, "transcribed"),
    ({"completeness": "excerpt"}, "excerpt"),
])
def test_some_clean_ads_still_need_a_full_review(change, reason):
    status, why = route(_run(GOOD, [PROMO_OK, FOLLOW_ON], **change))
    assert status is Status.NEEDS_REVIEW and reason in why


def test_incomplete_reviews_never_reach_the_fast_lane():
    run = _run(GOOD, [PROMO_OK, FOLLOW_ON]).model_copy(update={"complete": False})
    assert route(run)[0] is Status.NEEDS_REVIEW


# -- the full loop ----------------------------------------------------------------------------


def test_submit_request_changes_resubmit_approve():
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam (marketing)", now=T0)
    assert sub.status is Status.NEEDS_REVIEW

    wf.request_changes(sub, "Riley (compliance)", "Scope the promo to purchases.", now=T0 + timedelta(minutes=30))
    assert sub.status is Status.CHANGES_REQUESTED and sub.request_note == "Scope the promo to purchases."

    with pytest.raises(WorkflowError, match="Check your revised ad"):
        wf.resubmit(sub, "Sam (marketing)")  # nothing new to send yet
    sub.item.runs.append(_run(GOOD, [PROMO_OK, FOLLOW_ON]))  # the submitter revised and re-checked
    wf.resubmit(sub, "Sam (marketing)", now=T0 + timedelta(minutes=40))
    assert sub.status is Status.FAST_LANE and sub.submitted_revisions == [1, 2]

    wf.approve(sub, "Riley (compliance)", now=T0 + timedelta(minutes=50))
    assert sub.status is Status.APPROVED
    actions = [(e.action, e.revision, e.status) for e in wf.history(sub)]
    assert actions == [
        ("submitted", 1, Status.NEEDS_REVIEW), ("routed", 1, Status.NEEDS_REVIEW),
        ("changes_requested", 1, Status.CHANGES_REQUESTED),
        ("resubmitted", 2, Status.FAST_LANE), ("routed", 2, Status.FAST_LANE),
        ("approved", 2, Status.APPROVED),
    ]
    stats = wf.stats()
    assert stats.median_minutes_to_decision == 20.0  # 30 min, then 10 min
    assert stats.revisions_per_approved == 2 and stats.fast_lane_share == 0.5


def test_approving_with_open_items_needs_a_reason():
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam")
    with pytest.raises(WorkflowError, match="still has open items"):
        wf.approve(sub, "Riley")
    wf.approve(sub, "Riley", note="Approved exception: legal signed off.")
    assert wf.events[-1].note == "Approved exception: legal signed off."


def test_dismissing_every_open_item_allows_a_plain_approval_and_is_logged():
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam")
    run = sub.item.latest
    for r in run.review.results:
        if r.outcome.value == "finding":
            wf.mark(sub, "Riley", view.result_key(r), view.Decision(status="dismissed", reason="ok per legal"))
    wf.approve(sub, "Riley")
    assert [e.action for e in wf.history(sub)][-3:] == ["dismissed", "dismissed", "approved"]
    assert "ok per legal" in wf.history(sub)[-2].note


def test_request_changes_needs_a_note_and_closed_ads_cant_be_decided():
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam")
    with pytest.raises(WorkflowError, match="what to change"):
        wf.request_changes(sub, "Riley", "  ")
    wf.request_changes(sub, "Riley", "Fix the scope.")
    with pytest.raises(WorkflowError, match="nothing to decide"):
        wf.approve(sub, "Riley", note="x")


def test_submitting_twice_gets_a_unique_id_and_my_submissions_filters_by_name():
    wf = Workflow(REF)
    a = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam")
    b = wf.submit(_item(_run(BAD, [PROMO_BT])), "Alex")
    assert a.id == "ad1" and b.id == "ad1-2"
    assert [s.id for s in wf.for_submitter("Alex")] == ["ad1-2"]


# -- the audit log ------------------------------------------------------------------------------


def test_audit_csv_records_versions_and_models_for_every_step():
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam")
    wf.request_changes(sub, "Riley", "Fix the scope.")
    rows = list(csv.DictReader(io.StringIO(wf.csv())))
    assert [r["action"] for r in rows] == ["submitted", "routed", "changes_requested"]
    first = rows[0]
    assert first["offer"] == "CARD-MAIN v1" and first["policy_version"] == REF.policies.policy_version
    assert "judge=claude-opus-5-5/medium" in first["models"] and first["findings"] == "2"
    assert rows[2]["note"] == "Fix the scope." and rows[2]["actor"] == "Riley"
