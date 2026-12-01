"""Reviewer page: the audit log (append-only) and its CSV export."""

from __future__ import annotations

import streamlit as st

from app.common import store

wf = store()
st.title("Audit log")
st.caption("Every submission, routing, and reviewer action, with the offer, policy, and model versions in force. "
           "Pre-checks aren't recorded. The log is in memory and resets when the app restarts.")

ads = sorted({e.asset_id for e in wf.events})
pick = st.selectbox("Ad", ["All ads", *ads], key="audit-ad")
events = [e for e in wf.events if pick == "All ads" or e.asset_id == pick]
st.download_button("Download the full log (CSV)", wf.csv(), file_name="clearpath-audit-log.csv", mime="text/csv",
                   key="audit-csv")
rows = [{"When": e.at.strftime("%Y-%m-%d %H:%M"), "Who": e.actor, "Role": e.role, "Ad": e.ad, "Version": e.revision,
         "Action": e.action.replace("_", " "), "Note": e.note, "Status after": e.status.value if e.status else "",
         "Open findings": e.findings, "Offer": e.offer} for e in reversed(events)]
st.dataframe(rows, use_container_width=True, hide_index=True)
