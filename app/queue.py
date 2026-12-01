"""Reviewer page: the shared queue, and deciding on one ad."""

from __future__ import annotations

import hashlib

import streamlit as st

from app.common import about, ago, md, me, page_header, preview, reference, result_badges, show_ad, show_results, \
    store, suggest_fix
from clearpath import view
from clearpath.workflow import STATUS_LABELS, Status, WorkflowError

STATUS_ICONS = {Status.FAST_LANE: "bolt", Status.NEEDS_REVIEW: "inbox", Status.CHANGES_REQUESTED: "edit_note",
                Status.APPROVED: "check_circle"}
STATUS_COLOR = {Status.FAST_LANE: "green", Status.NEEDS_REVIEW: "blue", Status.CHANGES_REQUESTED: "orange",
                Status.APPROVED: "gray"}

wf = store()


def open_ad(sub_id: str | None) -> None:
    st.session_state["queue-open"] = sub_id


def facts(sub) -> str:
    """Who sent it, what it is for, and how long it has waited."""
    asset = sub.item.asset
    what = f"{about(asset.offer_id, asset.channel)} · " if asset else ""
    waiting = f" · waiting {ago(sub.updated_at)}" if sub.status in (Status.FAST_LANE, Status.NEEDS_REVIEW) else ""
    return f"{what}from {sub.submitter} · version {sub.revision}{waiting}"


def ad_row(sub) -> None:
    with st.container(border=True, key=f"card-queue-{sub.id}"):
        left, right = st.columns([6, 1], vertical_alignment="center")
        left.markdown(f"**{md(sub.item.name)}** &nbsp; {result_badges(sub.item.latest)}")
        # The routing reason, when it says more than the badges do (e.g. "transcribed from an image").
        why = sub.route_reason if sub.status is Status.NEEDS_REVIEW and "to fix" not in sub.route_reason else ""
        left.caption(md(facts(sub)) + (f" · {md(why)}" if why else ""))
        if text := preview(sub.item):
            left.markdown(f"> {md(text)}")
        if sub.status is Status.FAST_LANE and right.button("Approve", icon=":material/check:", type="primary",
                                                           key=f"approve-{sub.id}", use_container_width=True):
            wf.approve(sub, me())
            st.session_state["queue-flash"] = f"Approved “{sub.item.name}”."
            st.rerun()
        right.button("Open", key=f"open-{sub.id}", on_click=open_ad, args=(sub.id,), use_container_width=True)


def queue_list() -> None:
    page_header("Review queue")
    if flash := st.session_state.pop("queue-flash", None):
        st.success(flash)
    stats = wf.stats()
    choice = st.segmented_control(
        "Show", list(Status), default=Status.NEEDS_REVIEW, required=True, key="queue-filter",
        format_func=lambda s: f":material/{STATUS_ICONS[s]}: {STATUS_LABELS[s]} ({stats.counts[s]})",
        label_visibility="collapsed")
    so_far = []
    if stats.fast_lane_share is not None:
        so_far.append(f"{stats.fast_lane_share:.0%} of submissions arrived ready to approve")
    if stats.median_minutes_to_decision is not None:
        so_far.append(f"median time to a decision: {stats.median_minutes_to_decision:g} min")
    if stats.revisions_per_approved is not None:
        so_far.append(f"{stats.revisions_per_approved:g} versions per approved ad")
    if so_far:
        st.caption("So far: " + " · ".join(so_far) + ".")
    if choice is Status.FAST_LANE:
        st.caption("Nothing was found on these. Read the preview and approve, or open one for a full look.")
    subs = wf.by_status(choice)
    if not wf.submissions:
        st.info("No ads have been submitted yet. They appear here as soon as a submitter sends them.",
                icon=":material/inbox:")
    elif not subs:
        st.info("Nothing here.", icon=":material/inbox:")
    for sub in subs:
        ad_row(sub)


def decision_panel(sub) -> None:
    """The reviewer's decision, beside the ad: the message, then approve or send back."""
    run = sub.item.latest
    findings, evidence, _ = sub.open_counts()
    still_open = findings + evidence
    with st.container(border=True, key=f"card-decision-{sub.id}"):
        st.markdown("##### Your decision")
        default = view.revision_request(run.review, sub.item.decisions) if run and run.review else ""
        if sub.fix_note:
            default += f"\n\nSuggested wording (checked by the tool):\n{sub.fix_note}"
        digest = hashlib.sha1(default.encode()).hexdigest()[:8]  # a new default replaces an untouched note
        note = st.text_area("Message to the submitter (sent with “Request changes”)", default, height=190,
                            key=f"note-{sub.id}-{digest}")
        reason = ""
        if still_open:
            reason = st.text_input(f"{still_open} open item{'s' * (still_open != 1)}. To approve anyway, say why "
                                   "(or settle them on the right):", key=f"reason-{sub.id}")
        # Both buttons are drawn before either acts, so a refused action never hides the other.
        row = st.container(horizontal=True)
        approve = row.button("Approve", icon=":material/check:", key=f"approve-{sub.id}", width="content",
                             type="secondary" if still_open else "primary")
        changes = row.button("Request changes", icon=":material/edit_note:", key=f"changes-{sub.id}",
                             width="content", type="primary" if still_open else "secondary")
        try:
            if approve:
                wf.approve(sub, me(), note=reason)
                st.session_state["queue-flash"] = f"Approved “{sub.item.name}”."
            elif changes:
                wf.request_changes(sub, me(), note)
                st.session_state["queue-flash"] = f"Sent “{sub.item.name}” back to {sub.submitter} for changes."
        except WorkflowError as e:
            st.error(str(e))
        else:
            if approve or changes:
                open_ad(None)
                st.rerun()


def ad_detail(sub) -> None:
    st.button("Back to the queue", icon=":material/arrow_back:", on_click=open_ad, args=(None,), key="back")
    page_header(sub.item.name)
    st.markdown(f":{STATUS_COLOR[sub.status]}-badge[:material/{STATUS_ICONS[sub.status]}: {STATUS_LABELS[sub.status]}]"
                f" &nbsp; {md(facts(sub))}")
    key = f"queue-{sub.id}-v{sub.revision}"
    decidable = sub.status in (Status.FAST_LANE, Status.NEEDS_REVIEW)
    left, right = st.columns([5, 6], gap="large")
    with left:
        if sub.reply_note:
            st.info(f"**Reply from {md(sub.submitter)}:** {md(sub.reply_note)}", icon=":material/reply:")
        show_ad(sub.item)
        if decidable:
            decision_panel(sub)
        with st.expander("History", icon=":material/history:"):
            for e in wf.history(sub):
                st.markdown(f"- {e.at:%b %d %H:%M} UTC · **{e.action.replace('_', ' ')}** by {md(e.actor)} · "
                            f"version {e.revision}" + (f": {md(e.note)}" if e.note else ""))
    with right:
        def offer_fix():
            suggest_fix(sub.item, key, action_label="Add to my message",
                        on_use=lambda attempt: setattr(sub, "fix_note",
                                                       "\n".join(s.text for s in attempt.draft.sections)))

        show_results(sub.item, key=key, mark=(lambda k, d: wf.mark(sub, me(), k, d)) if decidable else None,
                     after_problems=offer_fix if decidable else None, reply=sub.reply_note)


opened = wf.submissions.get(st.session_state.get("queue-open") or "")
if opened:
    ad_detail(opened)
else:
    queue_list()
