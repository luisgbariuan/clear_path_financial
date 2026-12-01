"""Submitter page: my submissions, and revising an ad when compliance asks for changes."""

from __future__ import annotations

import streamlit as st

from app.common import counted_use, edit_ad, llm, me, reference, show_ad, show_results, store, suggest_fix, summary
from clearpath import view
from clearpath.pipeline import review_asset
from clearpath.workflow import STATUS_LABELS, Status, WorkflowError

wf = store()
st.title("My submissions")
st.caption(f"Ads submitted as **{me()}**. Change your name in the sidebar to see someone else's.")
if flash := st.session_state.pop("mine-flash", None):
    st.success(flash)

subs = wf.for_submitter(me())
if not subs:
    st.info("Nothing submitted yet. Check an ad, then press Submit.")
    st.stop()

ids = [s.id for s in subs]
labels = [f"{STATUS_LABELS[s.status]} · {s.item.name}" for s in subs]
current = st.session_state.get("mine-current")
choice = st.selectbox("Submission", labels, index=ids.index(current) if current in ids else 0, key="mine-pick")
sub = subs[labels.index(choice)]
st.session_state["mine-current"] = sub.id
item = sub.item
key = f"mine-{sub.id}-v{sub.revision}"

if sub.status is Status.CHANGES_REQUESTED:
    st.warning(f"**Compliance asked for changes:**\n\n{sub.request_note}", icon="✏️")
else:
    st.info(f"{STATUS_LABELS[sub.status]} · version {sub.submitted_revisions[-1]} · {sub.route_reason}")

left, right = st.columns([5, 6], gap="large")
with left:
    if sub.status is Status.CHANGES_REQUESTED and st.toggle("✏️ Edit", key=f"{key}-editing"):
        edited = edit_ad(item, key)
        if edited is not None:
            with counted_use("Checking your edit…"):
                run = review_asset(edited, llm(), reference())
            with wf.lock:
                view.add_revision(item, run.model_copy(update={"notes": item.runs[0].notes}))
            st.rerun()
    else:
        show_ad(item)
with right:
    show_results(item, mark=None, key=key, after_problems=(lambda: suggest_fix(
        item, key, action_label="Use this version", on_use=lambda attempt: view.add_revision(item, attempt.run)))
        if sub.status is Status.CHANGES_REQUESTED else None)

if sub.status is Status.CHANGES_REQUESTED:
    st.divider()
    c1, c2 = st.columns([1, 3])
    already_sent = sub.revision in sub.submitted_revisions
    if c1.button(f"Resubmit version {sub.revision}", type="primary", disabled=already_sent, key=f"{key}-resubmit"):
        try:
            wf.resubmit(sub, me())
        except WorkflowError as e:
            st.error(str(e))
        else:
            st.session_state["mine-flash"] = f"Resubmitted. It's back in the queue as {STATUS_LABELS[sub.status]}."
            st.rerun()
    c2.caption("Edit the ad or use a suggested fix, check it, then resubmit." if already_sent
               else f"Version {sub.revision}: {summary(item.latest)}.")

with st.expander("History"):
    for e in wf.history(sub):
        st.markdown(f"- {e.at:%b %d %H:%M} · **{e.action.replace('_', ' ')}** by {e.actor} · version {e.revision}"
                    + (f" — {e.note}" if e.note and e.action != "routed" else ""))
