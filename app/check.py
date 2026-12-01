"""Submitter page: check ads before submitting them (nothing is recorded until you submit).

Three views of the same page:
  the form    add ads: upload files or paste copy; check them, or check and submit in one step
  the list    every ad you've added, with its result and where it will go; submit them together
  one ad      the ad beside its results; edit, fix, check again, submit
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import streamlit as st

from app.common import about, count_live_review, counted_use, details_inputs, edit_ad, live_allowed, llm, md, me, \
    offer_name, page_header, preview, reference, result_badges, show_ad, show_results, store, suggest_fix
from clearpath import view
from clearpath.ingest import IMAGE_TYPES, Document, ingest
from clearpath.models import Fidelity, Outcome
from clearpath.pipeline import FORM_DEFAULTS, review_asset
from clearpath.workflow import STATUS_LABELS, Status, route

UPLOAD_TYPES = ["txt", "md", "html", "htm", "eml", "docx", "pptx", "pdf", "csv", "xlsx", *[t[1:] for t in IMAGE_TYPES]]
SOURCES = ["Upload files", "Paste copy"]
AT_ONCE = 4  # ads checked at the same time in a batch
OFFER_IDS = sorted({o.offer_id for o in reference().catalog.offers})

drafts: dict[str, view.WorkItem] = st.session_state.setdefault("drafts", {})


def check(item: view.WorkItem) -> None:
    with counted_use(f"Checking {item.name}…"):
        view.add_revision(item, view.first_review(item, llm(), reference()))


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


def add_drafts(new: list[view.WorkItem]) -> None:
    """Add ads and check them. One ad opens with its results; several go to the list."""
    for item in new:
        base, n = item.id, 2
        while item.id in drafts:
            item.id, n = f"{base}-{n}", n + 1
        drafts[item.id] = item
    if not new:
        return
    st.session_state.adding = False  # leave the form: show what was just added
    if len(new) == 1:
        st.session_state.current_draft = new[0].id
        check(new[0])
    else:
        st.session_state.current_draft = None
        check_many(new)


def new_ad_form() -> None:
    st.markdown("##### 1. Add your ads")
    source = st.segmented_control("Source", SOURCES, default=SOURCES[0], required=True,
                                  label_visibility="collapsed", key="new-source")
    text, files = "", []
    if source == "Upload files":
        files = st.file_uploader("Files", type=UPLOAD_TYPES, accept_multiple_files=True, key="new-files",
                                 label_visibility="collapsed",
                                 help="Each file is one ad. Each spreadsheet row and email attachment is its own ad. "
                                      "A file with an offer id in its name (for example loan-personal) is checked "
                                      "against that offer.")
        st.caption("One file or many at once: web pages, emails, Word, PowerPoint, PDF, images, and "
                   "spreadsheets (one ad per row).")
        named = sorted({offer for f in files if (offer := view.offer_named_in(f.name, OFFER_IDS))})
        if named:  # say so before the check, since the choice below won't apply to these
            count = sum(view.offer_named_in(f.name, OFFER_IDS) is not None for f in files)
            st.caption(f":material/sell: {count} file{'s name their' if count != 1 else ' names its'} offer in the "
                       f"file name and will be checked against it: {', '.join(offer_name(o) for o in named)}.")
    else:
        text = st.text_area("Ad copy", height=160, key="new-text", label_visibility="collapsed",
                            placeholder="Paste the ad here. Leave a blank line between paragraphs.")
    st.markdown("##### 2. What are they for?")
    details = details_inputs(st.session_state.get("last-details", FORM_DEFAULTS), "new")
    ready = bool(text.strip() or files)
    row = st.container(horizontal=True)
    check_first = row.button("Check", type="primary", disabled=not ready, key="new-check", width="content",
                             help="See the results first. Nothing is sent to compliance until you press Submit.")
    send = row.button("Check and submit", disabled=not ready, key="new-submit", width="content",
                      help="Checks every ad and sends it to compliance in one step: ads with nothing found "
                           "arrive ready to approve, the rest go to a full review.")
    if check_first or send:
        st.session_state["last-details"] = details
        if files:
            intake = ingest([(f.name, f.getvalue()) for f in files], llm())
            new, problems = view.items_from_documents(intake.documents, details, OFFER_IDS)
            # Kept for the next run: st.rerun() below discards anything drawn in this one.
            st.session_state.intake_problems = [*intake.problems, *problems]
        else:
            n = sum(d.doc is not None and d.doc.format == "pasted" for d in drafts.values()) + 1
            doc = Document(name=f"Pasted ad {n}", format="pasted", fidelity=Fidelity.EXACT, text=text)
            new = [view.WorkItem(id=f"pasted-{n}", name=doc.name, defaults=details, doc=doc)]
        add_drafts(new)
        if send and new:
            submit(new)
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
    ads = list(drafts.values())
    clean = [d for d in ads if is_clean(d)]
    rest = len(ads) - len(clean)
    bar = st.container(horizontal=True, vertical_alignment="center")
    bar.markdown(f"**Your ads ({len(ads)})**")
    if bar.button(f"Submit all {len(ads)}", type="primary", key="submit-all", width="content"):
        submit(ads)
        st.rerun()
    if clean and rest and bar.button(f"Submit only the {len(clean)} with nothing found", key="submit-clean",
                                     width="content"):
        submit(clean)
        st.rerun()
    bar.button("New ad", icon=":material/add:", key="new-ad", width="content", on_click=start_adding)
    st.caption(f"Once submitted, {len(clean)} will arrive ready to approve and {rest} will get a full review. "
               + ("Compliance will send back the ads with problems, so open one to fix it first." if rest else ""))
    for item in ads:
        with st.container(border=True, key=f"card-draft-{item.id}"):
            left, right = st.columns([6, 1], vertical_alignment="center")
            left.markdown(f"**{md(item.name)}** &nbsp; {result_badges(item.latest)}")
            goes_to = STATUS_LABELS[route(item.latest)[0]]
            left.caption(f":material/arrow_forward: {goes_to} · "
                         f"{about(item.defaults.offer_id, item.defaults.channel)} · {md(preview(item, 140))}")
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
        if st.toggle("Edit", key=f"{key}-editing"):
            edited = edit_ad(item, key)
            if edited is not None:
                with counted_use("Checking your edit…"):
                    new_run = review_asset(edited, llm(), reference())
                view.add_revision(item, new_run.model_copy(update={"notes": item.runs[0].notes}))
                st.rerun()
        else:
            show_ad(item, original_open=True)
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
        show_results(item, mark=None, key=key, after_problems=lambda: suggest_fix(
            item, key, action_label="Use this version", primary=True,
            on_use=lambda attempt: view.add_revision(item, attempt.run)))


# -- the page -------------------------------------------------------------------------------------

page_header("Check an ad", "See what compliance will see before you submit. Nothing is sent until you press Submit.")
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
