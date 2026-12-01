"""Reviewer page: the shared queue, and deciding on one ad."""

from __future__ import annotations

import hashlib

import streamlit as st

from app.common import md, me, reference, show_ad, show_results, store, suggest_fix, summary
from clearpath import view
from clearpath.workflow import STATUS_LABELS, Status, WorkflowError

wf = store()


def open_ad(sub_id: str | None) -> None:
    st.session_state["queue-open"] = sub_id


def ad_row(sub) -> None:
    with st.container(border=True):
        c1, c2 = st.columns([5, 2])
        c1.markdown(f"**{md(sub.item.name)}** · from {md(sub.submitter)} · version {sub.revision}")
        preview = " ".join(s.text for s in sub.item.asset.sections) if sub.item.asset else ""
        c1.caption(summary(sub.item.latest) + (f" · {sub.route_reason}" if "problem" not in sub.route_reason
                                               and "request" not in sub.route_reason else ""))
        if preview:
            c1.markdown(f"> {md(preview[:220] + ('…' if len(preview) > 220 else ''))}")
        c2.button("Open", key=f"open-{sub.id}", on_click=open_ad, args=(sub.id,), use_container_width=True)
        if sub.status is Status.FAST_LANE and c2.button("✅ Approve", key=f"approve-{sub.id}", use_container_width=True):
            wf.approve(sub, me())
            st.session_state["queue-flash"] = f"Approved “{sub.item.name}”."
            st.rerun()


def queue_list() -> None:
    st.title("Review queue")
    if flash := st.session_state.pop("queue-flash", None):
        st.success(flash)
    stats = wf.stats()
    cols = st.columns(6)
    for col, status in zip(cols, Status):
        col.metric(STATUS_LABELS[status], stats.counts[status])
    cols[4].metric("Median time to a decision",
                   f"{stats.median_minutes_to_decision:g} min" if stats.median_minutes_to_decision is not None else "—")
    cols[5].metric("Sent to the fast lane", f"{stats.fast_lane_share:.0%}" if stats.fast_lane_share is not None else "—")

    choice = st.radio("Show", list(Status), index=1, horizontal=True, key="queue-filter",
                      format_func=lambda s: f"{STATUS_LABELS[s]} ({stats.counts[s]})", label_visibility="collapsed")
    if choice is Status.FAST_LANE:
        st.caption("Complete checks with nothing open. Read the preview and approve, or open it for a full look.")
    subs = wf.by_status(choice)
    if not subs:
        st.caption("Nothing here.")
    for sub in subs:
        ad_row(sub)


def decision_bar(sub) -> None:
    run = sub.item.latest
    findings, evidence, _ = sub.open_counts()
    st.markdown("##### Your decision")
    default = view.revision_request(run.review, sub.item.decisions) if run and run.review else ""
    if extra := st.session_state.get(f"fix-{sub.id}"):
        default += f"\n\nSuggested wording (checked by the tool):\n{extra}"
    digest = hashlib.sha1(default.encode()).hexdigest()[:8]  # a new default replaces an untouched note
    note = st.text_area("Message to the submitter (sent with “Request changes”)", default, height=170,
                        key=f"note-{sub.id}-{digest}")
    reason = ""
    if findings or evidence:
        reason = st.text_input(f"{findings + evidence} open item(s). To approve anyway, give a reason "
                               "(or dismiss them above):", key=f"reason-{sub.id}")
    row = st.container(horizontal=True)
    try:
        if row.button("✅ Approve", type="primary", key=f"approve-{sub.id}", width="content"):
            wf.approve(sub, me(), note=reason)
            st.session_state["queue-flash"] = f"Approved “{sub.item.name}”."
            open_ad(None)
            st.rerun()
        if row.button("✏️ Request changes", key=f"changes-{sub.id}", width="content"):
            wf.request_changes(sub, me(), note)
            st.session_state["queue-flash"] = f"Sent “{sub.item.name}” back to {sub.submitter} for changes."
            open_ad(None)
            st.rerun()
    except WorkflowError as e:
        st.error(str(e))


def ad_detail(sub) -> None:
    st.button("← Back to the queue", on_click=open_ad, args=(None,), key="back")
    st.title(sub.item.name)
    st.caption(f"{STATUS_LABELS[sub.status]} · from {sub.submitter} · version {sub.revision} · {sub.route_reason}")
    key = f"queue-{sub.id}-v{sub.revision}"
    decidable = sub.status in (Status.FAST_LANE, Status.NEEDS_REVIEW)
    left, right = st.columns([5, 6], gap="large")
    with left:
        show_ad(sub.item)
        with st.expander("History"):
            for e in wf.history(sub):
                st.markdown(f"- {e.at:%b %d %H:%M} · **{e.action.replace('_', ' ')}** by {md(e.actor)} · "
                            f"version {e.revision}" + (f" — {md(e.note)}" if e.note else ""))
    with right:
        def offer_fix():
            suggest_fix(sub.item, key, action_label="Add to my message",
                        on_use=lambda attempt: st.session_state.__setitem__(
                            f"fix-{sub.id}", "\n".join(s.text for s in attempt.draft.sections)))

        show_results(sub.item, key=key, mark=(lambda k, d: wf.mark(sub, me(), k, d)) if decidable else None,
                     after_problems=offer_fix if decidable else None)
    if decidable:
        st.divider()
        decision_bar(sub)


opened = wf.submissions.get(st.session_state.get("queue-open") or "")
if opened:
    ad_detail(opened)
else:
    queue_list()
