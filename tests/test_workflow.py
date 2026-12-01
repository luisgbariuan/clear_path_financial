"""Stage 6: the workflow (queue, routing, decisions, audit log), with a fake model."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import UTC, date, datetime, timedelta

import pytest

from clearpath import view
from clearpath.checks import load_reference_data
from clearpath.models import Asset, Outcome
from clearpath.pipeline import AssetDefaults, review_asset, wrong_offer_warning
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


def test_one_click_approval_is_for_ads_where_rules_and_ai_both_found_nothing():
    assert route(_run(GOOD, [PROMO_OK, FOLLOW_ON])) == (Status.FAST_LANE, "Nothing found on the checks.")
    # An unconfirmed AI issue may be minor, or copy telling the reviewer what to report: a person opens it.
    status, reason = route(_run(GOOD, [PROMO_OK, FOLLOW_ON], flags=["Pay 0%"]))
    assert status is Status.NEEDS_REVIEW and reason == "1 possible issue flagged by AI."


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


# -- what keeps an ad out of one-click approval (D-040, D-041) ------------------------------------


def test_an_ad_the_ai_disputes_with_verified_facts_needs_a_full_review():
    """A rule passed the words on the very fact the AI cites (the promotion's length), and the AI's
    citation checks out. Two checks disagree about the same thing: a person reads the ad."""
    dispute = {"quote": "Pay 0% intro APR on new purchases for 12 months", "section_id": "headline",
               "problem": "Implies there are no costs.", "suggestion": None, "rule_ids": ["REG-DECEPTION"],
               "offer_facts": [{"path": "promos[intro-purchases].duration_months", "value": "12"}]}
    run = review_asset(_asset(GOOD), FakeLLM(extract=[{"claims": [PROMO_OK, FOLLOW_ON]}],
                                             judge=[{"issues": [dispute]}]), REF)
    assert [f.demoted for f in run.review.advisory] == [True] and not run.review.by_outcome(Outcome.FINDING)
    status, reason = route(run)
    assert status is Status.NEEDS_REVIEW and "disputes" in reason


def test_a_figure_no_check_read_sends_the_ad_to_a_person():
    """The model returned nothing about "5% back": an omission can't be verified, but it can be noticed."""
    run = _run(GOOD + " Earn 5% back.", [PROMO_OK, FOLLOW_ON])
    assert run.complete and not run.review.by_outcome(Outcome.FINDING)
    assert run.needs_look == ["No check picked up these figures, so read them yourself: 5%."]
    assert route(run) == (Status.NEEDS_REVIEW, run.needs_look[0])
    assert not _run(GOOD, [PROMO_OK, FOLLOW_ON]).needs_look  # every figure was read: nothing to add


def test_an_ad_filed_under_the_wrong_offer_is_called_out():
    loan_ad = _asset("Get a ClearPath personal loan with rates from 7.99% APR.")
    card = next(o for o in REF.catalog.offers if o.offer_id == "CARD-MAIN")
    loan = next(o for o in REF.catalog.offers if o.offer_id == "LOAN-PERSONAL")
    assert "mentions a loan and never a card" in wrong_offer_warning(loan_ad, card)
    assert wrong_offer_warning(loan_ad, loan) is None
    assert wrong_offer_warning(_asset("Pay off card debt with a personal loan."), card) is None  # unsure: stay quiet
    assert wrong_offer_warning(_asset("0% intro APR for 12 months."), card) is None  # names no product at all


# -- replies, carried decisions, and who may approve ----------------------------------------------


def test_a_reply_travels_with_the_resubmission_until_the_next_round():
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam")
    wf.request_changes(sub, "Riley", "Fix the scope.")
    sub.item.runs.append(_run(GOOD, [PROMO_OK, FOLLOW_ON]))
    wf.resubmit(sub, "Sam", note="  Done. Legal has the rate sheet.  ")
    assert sub.reply_note == "Done. Legal has the rate sheet."
    assert [e.note for e in wf.history(sub) if e.action == "resubmitted"] == ["Done. Legal has the rate sheet."]
    sub.fix_note = "checked wording"
    wf.request_changes(sub, "Riley", "One more thing.")
    assert sub.reply_note == "" and sub.fix_note == ""  # both belonged to the round that just ended


def test_a_dismissal_is_kept_when_the_next_version_raises_the_same_point():
    item = _item(_run(BAD, [PROMO_BT]))
    scope, follow_on = (view.result_key(r) for r in item.latest.review.by_outcome(Outcome.FINDING))
    item.decisions = {scope: view.Decision(status="dismissed", reason="approved exception"),
                      follow_on: view.Decision(status="confirmed")}
    view.add_revision(item, _run(BAD, [PROMO_BT]))  # the same words come back
    assert item.decisions == {scope: view.Decision(status="dismissed", reason="approved exception", carried=True)}
    view.add_revision(item, _run(GOOD, [PROMO_OK, FOLLOW_ON]))  # the point is gone: so is the decision
    assert item.decisions == {}


def test_the_submitter_may_approve_their_own_ad_for_now():
    """One user runs both sides today (D-039). Production would separate the two."""
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(GOOD, [PROMO_OK, FOLLOW_ON])), "Sam")
    wf.approve(sub, "Sam")
    assert sub.status is Status.APPROVED


def test_the_log_identifies_the_exact_text_and_says_what_was_dismissed():
    wf = Workflow(REF)
    sub = wf.submit(_item(_run(BAD, [PROMO_BT])), "Sam")
    scope = next(r for r in sub.item.latest.review.results if r.aspect == "scope")
    wf.mark(sub, "Riley", view.result_key(scope), view.Decision(status="dismissed", reason="ok per legal"))
    wf.approve(sub, "Riley", note="Exception approved.")
    submitted, routed, dismissed, approved = wf.history(sub)
    fingerprint = hashlib.sha256(BAD.encode()).hexdigest()
    assert {e.content_sha256 for e in wf.history(sub)} == {fingerprint}
    assert submitted.ad_text == approved.ad_text == BAD and routed.ad_text == dismissed.ad_text == ""
    assert dismissed.note == 'REG-ACTUAL-TERMS (scope) on "Move your existing card debt": ok per legal'
    assert "content_sha256" in wf.csv().splitlines()[0]
