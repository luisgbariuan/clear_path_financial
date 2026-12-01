"""Submitter page: check ads before submitting them (nothing is recorded until you submit).

Three views of the same page:
  the form    add an ad: paste, upload, or pick a sample
  the list    every ad you've added, with its result; check or submit them together
  one ad      the ad beside its results; edit, fix, check again, submit
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import streamlit as st

from app.common import SAMPLES, count_live_review, counted_use, details_inputs, edit_ad, live_allowed, llm, md, me, \
    page_header, preview, reference, result_badges, show_ad, show_results, store, suggest_fix
from clearpath import view
from clearpath.demo import SAMPLE_DEFAULTS
from clearpath.ingest import IMAGE_TYPES, Document, ingest
from clearpath.models import Fidelity, Outcome
from clearpath.pipeline import review_asset
from clearpath.workflow import STATUS_LABELS, Status, route

UPLOAD_TYPES = ["txt", "md", "html", "htm", "eml", "docx", "pptx", "pdf", "csv", "xlsx", *[t[1:] for t in IMAGE_TYPES]]
SAMPLES_LIST = {
    "Card demo: an affiliate card headline": "card-demo.yaml",
    "Landing page (HTML)": "ad.html",
    "Word document": "ad.docx",
    "PowerPoint slide": "ad.pptx",
    "PDF": "ad.pdf",
    "Scanned PDF": "ad-scanned.pdf",
    "Banner image": "ad.png",
    "Marketing email with an attachment": "campaign.eml",
    "Spreadsheet of 10 ad variations": "variations.xlsx",
}
SOURCES = ["Paste copy", "Upload files", "Try a sample"]
AT_ONCE = 4  # ads checked at the same time in a batch

drafts: dict[str, view.WorkItem] = st.session_state.setdefault("drafts", {})


def check(item: view.WorkItem, defaults=None) -> None:
    with counted_use(f"Checking {item.name}…"):
        view.add_revision(item, view.first_review(item, llm(), reference(), defaults))


def check_many(items: list[view.WorkItem]) -> None:
    """Check a batch a few ads at a time, with a progress bar. Usage caps are re-read between groups."""
    client, ref = llm(), reference()
    bar = st.progress(0.0, text=f"Checking {len(items)} ads…")
    for start in range(0, len(items), AT_ONCE):
        group = items[start:start + AT_ONCE]
        client.live_allowed = live_allowed()
        with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
            runs = list(pool.map(lambda item: view.first_review(item, client, ref), group))
        for item, run in zip(group, runs):
            view.add_revision(item, run)
            if any(not call.cached for call in run.calls):
                count_live_review()
        done = min(len(items), start + AT_ONCE)
        bar.progress(done / len(items), text=f"Checked {done} of {len(items)} ads…")
    bar.empty()


def add_drafts(new: list[view.WorkItem], details) -> None:
    for item in new:
        base, n = item.id, 2
        while item.id in drafts:
            item.id, n = f"{base}-{n}", n + 1
        drafts[item.id] = item
    if not new:
        return
    st.session_state.adding = False  # leave the form: show what was just added
    if len(new) == 1:  # one ad is checked straight away and opened; a batch goes to the list
        st.session_state.current_draft = new[0].id
        check(new[0], details)
    else:
        st.session_state.current_draft = None


def new_ad_form() -> None:
    st.markdown("##### 1. Add your ad")
    source = st.segmented_control("Source", SOURCES, default=SOURCES[0], required=True,
                                  label_visibility="collapsed", key="new-source")
    text, files, sample = "", [], None
    if source == "Paste copy":
        text = st.text_area("Ad copy", height=160, key="new-text", label_visibility="collapsed",
                            placeholder="Paste the ad here. Leave a blank line between paragraphs.")
    elif source == "Upload files":
        files = st.file_uploader("Files", type=UPLOAD_TYPES, accept_multiple_files=True, key="new-files",
                                 label_visibility="collapsed",
                                 help="Each file is one ad. Each spreadsheet row and email attachment is its own ad.")
        st.caption("Web pages, emails, Word, PowerPoint, PDF, images, and spreadsheets (one ad per row).")
    else:
        sample = st.selectbox("Sample", list(SAMPLES_LIST), key="new-sample", label_visibility="collapsed")
    st.markdown("##### 2. What is it for?")
    details = details_inputs(st.session_state.get("last-details", SAMPLE_DEFAULTS), "new")
    ready = bool(text.strip() or files or sample)
    if st.button("Check", type="primary", disabled=not ready, key="new-check"):
        st.session_state["last-details"] = details
        if sample and SAMPLES_LIST[sample].endswith(".yaml"):
            add_drafts([view.load_preset(SAMPLES / SAMPLES_LIST[sample])], details)
        elif sample or files:
            files_in = [(SAMPLES_LIST[sample], (SAMPLES / SAMPLES_LIST[sample]).read_bytes())] if sample \
                else [(f.name, f.getvalue()) for f in files]
            intake = ingest(files_in, llm())
            new, problems = view.items_from_documents(intake.documents, details)
            # Kept for the next run: st.rerun() below discards anything drawn in this one.
            st.session_state.intake_problems = [*intake.problems, *problems]
            add_drafts(new, None if len(new) != 1 or new[0].doc.overrides else details)
        else:
            n = sum(d.doc is not None and d.doc.format == "pasted" for d in drafts.values()) + 1
            doc = Document(name=f"Pasted ad {n}", format="pasted", fidelity=Fidelity.EXACT, text=text)
            add_drafts([view.WorkItem(id=f"pasted-{n}", name=doc.name, defaults=details, doc=doc)], details)
        st.rerun()


def submit(items: list[view.WorkItem]) -> None:
    # Submitting can rename an item (the queue keeps ids unique), so note its draft key first.
    keys = [key for key, draft in drafts.items() if any(draft is item for item in items)]
    subs = [store().submit(item, me()) for item in items]
    for key in keys:
        drafts.pop(key, None)
    st.session_state.current_draft = None
    if len(subs) == 1:
        st.session_state.flash = (f"Submitted “{items[0].name}”. It's in the queue as "
                                  f"{STATUS_LABELS[subs[0].status]}. Follow it under My submissions.")
    else:
        ready = sum(s.status is Status.FAST_LANE for s in subs)
        st.session_state.flash = (f"Submitted {len(subs)} ads: {ready} ready to approve, "
                                  f"{len(subs) - ready} for a full review. Follow them under My submissions.")


def is_clean(item: view.WorkItem) -> bool:
    """Checked, and nothing stands between it and a one-click approval."""
    return item.latest is not None and route(item.latest)[0] is Status.FAST_LANE


def open_draft(draft_id: str | None) -> None:
    st.session_state.current_draft = draft_id


def start_adding() -> None:
    st.session_state.adding = True


# -- the three views -------------------------------------------------------------------------------


def form_view() -> None:
    with st.container(border=True, key="card-new-ad"):
        new_ad_form()
    if drafts and st.button("Cancel", key="cancel-new"):
        st.session_state.adding = False
        st.rerun()


def list_view() -> None:
    unchecked = [d for d in drafts.values() if d.latest is None]
    checked = [d for d in drafts.values() if d.latest is not None]
    clean = [d for d in checked if is_clean(d)]
    bar = st.container(horizontal=True, vertical_alignment="center")
    bar.markdown(f"**Your ads ({len(drafts)})**")
    if unchecked and bar.button(f"Check all {len(unchecked)}", type="primary", key="check-all", width="content"):
        check_many(unchecked)
        st.rerun()
    if clean and bar.button(f"Submit the {len(clean)} with nothing found", key="submit-clean", width="content",
                            type="secondary" if unchecked else "primary"):
        submit(clean)
        st.rerun()
    if checked and len(checked) > len(clean) and bar.button(f"Submit all {len(checked)} checked", key="submit-all",
                                                            width="content"):
        submit(checked)
        st.rerun()
    bar.button("New ad", icon=":material/add:", key="new-ad", width="content", on_click=start_adding)
    if checked and len(checked) > len(clean):
        st.caption("Ads with problems can still be submitted, but compliance will send them back. "
                   "Open one to fix it first.")
    for item in drafts.values():
        with st.container(border=True, key=f"card-draft-{item.id}"):
            left, right = st.columns([6, 1], vertical_alignment="center")
            left.markdown(f"**{md(item.name)}** &nbsp; {result_badges(item.latest)}")
            left.caption(f"{item.defaults.offer_id} · {item.defaults.channel.value.replace('_', ' ')} · "
                         f"{md(preview(item, 140))}")
            right.button("Open", key=f"open-draft-{item.id}", on_click=open_draft, args=(item.id,),
                         use_container_width=True)


def detail_view(item: view.WorkItem) -> None:
    if len(drafts) > 1:
        st.button(f"All my ads ({len(drafts)})", icon=":material/arrow_back:", key="back-to-list",
                  on_click=open_draft, args=(None,))
    else:
        st.button("New ad", icon=":material/add:", key="new-ad", on_click=start_adding)
    st.subheader(item.name, anchor=False)
    key = f"draft-{item.id}-v{len(item.runs)}"
    run = item.latest
    open_problems = bool(run and run.review and run.review.by_outcome(Outcome.FINDING))
    left, right = st.columns([5, 6], gap="large")
    with left:
        if run is None:
            st.text(item.doc.text)
            if st.button("Check", type="primary", key=f"{key}-first"):
                check(item)
                st.rerun()
        elif st.toggle("Edit", key=f"{key}-editing"):
            edited = edit_ad(item, key)
            if edited is not None:
                with counted_use("Checking your edit…"):
                    new_run = review_asset(edited, llm(), reference())
                view.add_revision(item, new_run.model_copy(update={"notes": item.runs[0].notes}))
                st.rerun()
        else:
            show_ad(item)
        if run is not None:
            with st.container(border=True, key=f"card-submit-{key}"):
                if open_problems:
                    st.markdown("**Fix the problems first.** You can still submit, but compliance will send it back.")
                else:
                    st.markdown("**Ready to send.** Compliance gets this version"
                                + (", ready to approve in one click." if is_clean(item) else "."))
                if st.button("Submit for review", type="secondary" if open_problems else "primary",
                             key=f"{key}-submit"):
                    submit([item])
                    st.rerun()
    with right:
        if run is not None:
            show_results(item, mark=None, key=key, after_problems=lambda: suggest_fix(
                item, key, action_label="Use this version", primary=True,
                on_use=lambda attempt: view.add_revision(item, attempt.run)))


# -- the page -------------------------------------------------------------------------------------

page_header("Check an ad", "See what compliance will see, before you submit. Nothing is recorded until you press Submit.")
if flash := st.session_state.pop("flash", None):
    st.success(flash)
for problem in st.session_state.pop("intake_problems", []):
    st.warning(problem, icon=":material/block:")

current = drafts.get(st.session_state.get("current_draft") or "")
if not drafts or st.session_state.get("adding"):
    form_view()
elif current is None and len(drafts) == 1:
    detail_view(next(iter(drafts.values())))
elif current is None:
    list_view()
else:
    detail_view(current)
