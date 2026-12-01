"""Submitter page: my submissions, and revising an ad when compliance asks for changes."""

from __future__ import annotations

import streamlit as st

from app.common import counted_use, edit_ad, llm, md, me, page_header, reference, show_ad, show_results, store, \
    suggest_fix, summary
from clearpath import view
from clearpath.pipeline import review_asset
from clearpath.workflow import SUBMITTER_LABELS, Status, WorkflowError

STATUS_COLOR = {Status.FAST_LANE: "blue", Status.NEEDS_REVIEW: "blue", Status.CHANGES_REQUESTED: "orange",
                Status.APPROVED: "green"}

wf = store()
page_header("My submissions", f"Ads submitted as **{me()}**. To see someone else's, change your name in the "
                              "menu at the top right.")
if flash := st.session_state.pop("mine-flash", None):
    st.success(flash)

subs = wf.for_submitter(me())
if not subs:
    st.info("Nothing submitted yet. Check an ad, then press Submit.")
    st.stop()

ids = [s.id for s in subs]
labels = [f"{SUBMITTER_LABELS[s.status]} · {s.item.name}" for s in subs]
current = st.session_state.get("mine-current")
choice = st.selectbox(f"Submission ({len(subs)})", labels, index=ids.index(current) if current in ids else 0,
                      key="mine-pick")
sub = subs[labels.index(choice)]
st.session_state["mine-current"] = sub.id
item = sub.item
key = f"mine-{sub.id}-v{sub.revision}"
revising = sub.status is Status.CHANGES_REQUESTED

if revising:
    st.warning(f"**Compliance asked for changes:**\n\n{sub.request_note}", icon=":material/edit_note:")
else:
    st.markdown(f":{STATUS_COLOR[sub.status]}-badge[{SUBMITTER_LABELS[sub.status]}] &nbsp; "
                f"version {sub.submitted_revisions[-1]} · {md(summary(item.latest))}")

left, right = st.columns([5, 6], gap="large")
with left:
    if revising and st.toggle("Edit", key=f"{key}-editing"):
        edited = edit_ad(item, key)
        if edited is not None:
            with counted_use("Checking your edit…"):
                run = review_asset(edited, llm(), reference())
            with wf.lock:
                view.add_revision(item, run.model_copy(update={"notes": item.runs[0].notes}))
            st.rerun()
    else:
        show_ad(item)
    if revising:
        with st.container(border=True, key=f"card-resubmit-{key}"):
            already_sent = sub.revision in sub.submitted_revisions
            if already_sent:
                st.markdown("**Revise, then send it back.** Edit the ad or use a suggested fix, and check it.")
            else:
                st.markdown(f"**Version {sub.revision} is ready to send:** {md(summary(item.latest))}.")
            reply = st.text_area("Reply to compliance (optional)", key=f"{key}-reply", height=90,
                                 placeholder="Answer their questions here, e.g. where the proof for a claim is.")
            if st.button(f"Resubmit version {sub.revision}", type="primary", disabled=already_sent,
                         key=f"{key}-resubmit"):
                try:
                    wf.resubmit(sub, me(), note=reply)
                except WorkflowError as e:
                    st.error(str(e))
                else:
                    st.session_state["mine-flash"] = ("Resubmitted. It's back with compliance: "
                                                      f"{SUBMITTER_LABELS[sub.status].split(' · ')[-1]}.")
                    st.rerun()
    with st.expander("History", icon=":material/history:"):
        for e in wf.history(sub):
            st.markdown(f"- {e.at:%b %d %H:%M} UTC · **{e.action.replace('_', ' ')}** by {md(e.actor)} · "
                        f"version {e.revision}" + (f": {md(e.note)}" if e.note and e.action != "routed" else ""))
with right:
    show_results(item, mark=None, key=key, after_problems=(lambda: suggest_fix(
        item, key, action_label="Use this version", primary=True,
        on_use=lambda attempt: view.add_revision(item, attempt.run))) if revising else None)
