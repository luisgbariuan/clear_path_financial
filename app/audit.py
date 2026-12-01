"""Reviewer page: the audit log (append-only) and its CSV export."""

from __future__ import annotations

import streamlit as st

from app.common import page_header, store
from clearpath.workflow import STATUS_LABELS

wf = store()
page_header("Audit log", "Every submission, routing, and reviewer action, with the offer, policy, and model "
                         "versions in force. Checks made before submitting aren't recorded. The log is in memory "
                         "and resets when the app restarts.")

ads = sorted({e.asset_id for e in wf.events})
bar = st.container(horizontal=True, vertical_alignment="bottom")
pick = bar.selectbox("Ad", ["All ads", *ads], key="audit-ad")
bar.download_button("Download the full log (CSV)", wf.csv(), file_name="clearpath-audit-log.csv", mime="text/csv",
                    icon=":material/download:", key="audit-csv", width="content")
events = [e for e in wf.events if pick == "All ads" or e.asset_id == pick]
rows = [{"When (UTC)": e.at.strftime("%Y-%m-%d %H:%M"), "Who": e.actor, "Role": e.role, "Ad": e.ad,
         "Version": e.revision, "Action": e.action.replace("_", " "), "Note": e.note,
         "Status after": STATUS_LABELS[e.status] if e.status else "", "Open problems": e.findings,
         "Offer": e.offer, "Text fingerprint": e.content_sha256[:12]} for e in reversed(events)]
st.dataframe(rows, use_container_width=True, hide_index=True)
st.caption("The fingerprint identifies the exact text that was submitted or approved. The CSV has the full "
           "fingerprint, the text itself for submissions and approvals, and the rule, offer, and model versions.")
