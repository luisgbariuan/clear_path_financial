"""Submitter page: check an ad before submitting it (nothing is recorded until you submit)."""

from __future__ import annotations

import streamlit as st

from app.common import SAMPLES, counted_use, details_inputs, edit_ad, llm, me, reference, show_ad, show_results, \
    store, suggest_fix, summary
from clearpath import view
from clearpath.demo import SAMPLE_DEFAULTS
from clearpath.ingest import IMAGE_TYPES, Document, ingest
from clearpath.models import Fidelity
from clearpath.pipeline import review_asset
from clearpath.workflow import STATUS_LABELS

UPLOAD_TYPES = ["txt", "md", "html", "htm", "eml", "docx", "pptx", "pdf", "csv", "xlsx", *[t[1:] for t in IMAGE_TYPES]]
SAMPLES_LIST = {
    "The brief's demo: an affiliate card headline": "card-demo.yaml",
    "Landing page (HTML)": "ad.html",
    "Word document": "ad.docx",
    "PowerPoint slide": "ad.pptx",
    "PDF": "ad.pdf",
    "Scanned PDF": "ad-scanned.pdf",
    "Banner image": "ad.png",
    "Marketing email with an attachment": "campaign.eml",
    "Spreadsheet of 10 ad variations": "variations.xlsx",
}

drafts: dict[str, view.WorkItem] = st.session_state.setdefault("drafts", {})


def check(item: view.WorkItem, defaults=None) -> None:
    with counted_use(f"Checking {item.name}…"):
        view.add_revision(item, view.first_review(item, llm(), reference(), defaults))


def add_drafts(new: list[view.WorkItem], details) -> None:
    for item in new:
        base, n = item.id, 2
        while item.id in drafts:
            item.id, n = f"{base}-{n}", n + 1
        drafts[item.id] = item
    if new:
        st.session_state.current_draft = new[0].id
    if len(new) == 1:  # one ad is checked straight away; a batch waits for "Check all"
        check(new[0], details)


def new_ad_form() -> None:
    st.markdown("##### 1. Add your ad")
    source = st.radio("Source", ["Paste copy", "Upload files", "Try a sample"], horizontal=True,
                      label_visibility="collapsed", key="new-source")
    text, files, sample = "", [], None
    if source == "Paste copy":
        text = st.text_area("Ad copy", height=160, key="new-text", label_visibility="collapsed",
                            placeholder="Paste the ad here. Leave a blank line between paragraphs.")
    elif source == "Upload files":
        files = st.file_uploader("Files", type=UPLOAD_TYPES, accept_multiple_files=True, key="new-files",
                                 label_visibility="collapsed",
                                 help="Each file is one ad. Each spreadsheet row and email attachment is its own ad.")
    else:
        sample = st.selectbox("Sample", list(SAMPLES_LIST), key="new-sample", label_visibility="collapsed")
    st.markdown("##### 2. What is it for?")
    details = details_inputs(st.session_state.get("last-details", SAMPLE_DEFAULTS), "new")
    ready = bool(text.strip() or files or sample)
    if st.button("Check", type="primary", disabled=not ready, key="new-check"):
        st.session_state["last-details"] = details
        if sample and SAMPLES_LIST[sample].endswith(".yaml"):
            add_drafts([view.load_preset(SAMPLES / SAMPLES_LIST[sample])], details)
        else:
            if sample:
                files_in = [(SAMPLES_LIST[sample], (SAMPLES / SAMPLES_LIST[sample]).read_bytes())]
            elif files:
                files_in = [(f.name, f.getvalue()) for f in files]
            else:
                n = sum(d.doc is not None and d.doc.format == "pasted" for d in drafts.values()) + 1
                doc = Document(name=f"Pasted ad {n}", format="pasted", fidelity=Fidelity.EXACT, text=text)
                add_drafts([view.WorkItem(id=f"pasted-{n}", name=doc.name, defaults=details, doc=doc)], details)
                st.rerun()
            intake = ingest(files_in, llm())
            for problem in intake.problems:
                st.warning(problem)
            new, problems = view.items_from_documents(intake.documents, details)
            for problem in problems:
                st.warning(problem)
            add_drafts(new, None if len(new) != 1 or new[0].doc.overrides else details)
        st.rerun()


def submit(item: view.WorkItem) -> None:
    sub = store().submit(item, me())
    drafts.pop(item.id, None)
    st.session_state.current_draft = next(iter(drafts), None)
    st.session_state.flash = (f"Submitted “{item.name}”. It's in the queue as {STATUS_LABELS[sub.status]}. "
                              "Follow it under My submissions.")


# -- the page -------------------------------------------------------------------------------------

st.title("Check an ad")
st.caption("See what compliance will see, before you submit. Nothing is recorded until you press Submit.")
if flash := st.session_state.pop("flash", None):
    st.success(flash)

current = drafts.get(st.session_state.get("current_draft") or "")
if current is None or st.session_state.get("adding"):
    with st.container(border=True):
        new_ad_form()
    if drafts and st.button("Cancel", key="cancel-new"):
        st.session_state.adding = False
        st.rerun()
    st.stop()

# A draft is open.
top = st.container(horizontal=True, vertical_alignment="bottom")
if len(drafts) > 1:
    ids = list(drafts)
    labels = [f"{drafts[i].name} · {summary(drafts[i].latest)}" for i in ids]
    choice = top.selectbox(f"Your ads ({len(ids)})", labels, index=ids.index(current.id), key="pick-draft")
    if ids[labels.index(choice)] != current.id:
        st.session_state.current_draft = ids[labels.index(choice)]
        st.rerun()
unchecked = [d for d in drafts.values() if d.latest is None]
if unchecked and top.button(f"Check all {len(unchecked)}", key="check-all", width="content"):
    for d in unchecked:
        check(d)
    st.rerun()
if top.button("+ New ad", key="new-ad", width="content"):
    st.session_state.adding = True
    st.rerun()
st.session_state.adding = False

st.subheader(current.name)
item = current
key = f"draft-{item.id}-v{len(item.runs)}"
left, right = st.columns([5, 6], gap="large")
with left:
    if item.latest is None:
        st.text(item.doc.text)
        if st.button("Check", type="primary", key=f"{key}-first"):
            check(item)
            st.rerun()
    elif st.toggle("✏️ Edit", key=f"{key}-editing"):
        edited = edit_ad(item, key)
        if edited is not None:
            with counted_use("Checking your edit…"):
                run = review_asset(edited, llm(), reference())
            view.add_revision(item, run.model_copy(update={"notes": item.runs[0].notes}))
            st.rerun()
    else:
        show_ad(item)
with right:
    if item.latest is not None:
        show_results(item, mark=None, key=key, after_problems=lambda: suggest_fix(
            item, key, action_label="Use this version", on_use=lambda attempt: view.add_revision(item, attempt.run)))

if item.latest is not None:
    st.divider()
    c1, c2 = st.columns([1, 3])
    if c1.button("Submit for review", type="primary", key=f"{key}-submit"):
        submit(item)
        st.rerun()
    c2.caption("Compliance gets this version. If nothing is found, it goes straight to \"Ready to approve\".")
