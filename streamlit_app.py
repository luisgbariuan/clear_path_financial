"""ClearPath Compliance Review: the reviewer's screen.

This file only draws. What to show and how to decide lives in clearpath/
(view.py for the screen's logic, pipeline.py for the review itself).
"""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import streamlit as st
from pydantic import ValidationError

from clearpath import view
from clearpath.auth import read_secret, require_password
from clearpath.checks import load_reference_data
from clearpath.ingest import IMAGE_TYPES, Document, ingest
from clearpath.llm import LLM, Mode
from clearpath.models import Asset, Channel, Completeness, Fidelity, RequestType, SectionRole
from clearpath.pipeline import AssetDefaults, document_defaults, review_asset, review_document
from clearpath.rewrite import rewrite, targets

ROOT = Path(__file__).parent
SAMPLES = ROOT / "samples"
SESSION_LIMIT = 25  # live reviews per browser session
DAILY_LIMIT = 300  # live reviews per day, across the app
UPLOAD_TYPES = ["txt", "md", "html", "htm", "eml", "docx", "pptx", "pdf", "csv", "xlsx", *[t[1:] for t in IMAGE_TYPES]]
SAMPLE_CHOICES = {
    "Brief demo: affiliate card headline (pre-sectioned)": "card-demo.yaml",
    "Landing page (HTML)": "ad.html",
    "Word document": "ad.docx",
    "Slide (PowerPoint)": "ad.pptx",
    "PDF": "ad.pdf",
    "Scanned PDF (transcribed)": "ad-scanned.pdf",
    "Banner image (transcribed)": "ad.png",
    "Marketing email with an attachment": "campaign.eml",
    "Spreadsheet: 10 ad variations": "variations.xlsx",
}
REQUEST_LABELS = {
    RequestType.MISSING_MATERIAL: "send the full asset",
    RequestType.SUBSTANTIATION: "proof needed",
    RequestType.PLACEMENT: "reviewer: judge the layout",
    RequestType.OFFER_INFO: "confirm the offer",
    RequestType.CLARIFICATION: "what does it cover?",
}

st.set_page_config(page_title="ClearPath Compliance Review", layout="wide")
require_password()


# -- shared resources and session state -----------------------------------------------------


@st.cache_resource
def reference():
    return load_reference_data()


@st.cache_resource
def shared() -> dict:
    """App-wide: the answer cache and the daily usage count (in memory; reset on restart)."""
    return {"memory": {}, "daily": {}, "lock": threading.Lock()}


def llm() -> LLM:
    if "llm" not in st.session_state:
        st.session_state.llm = LLM(Mode.CACHED, recordings=ROOT / "recordings", memory=shared()["memory"])
    return st.session_state.llm


def items() -> dict[str, view.WorkItem]:
    return st.session_state.setdefault("items", {})


def live_reviews_today() -> int:
    return shared()["daily"].get(date.today().isoformat(), 0)


def md(text: str) -> str:
    """Escape Markdown (and Streamlit's $...$ math) so ad copy shows literally."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!$|>~<])", r"\\\1", text)


# -- running a review -----------------------------------------------------------------------


@contextmanager
def counted_use(message: str):
    """Run model work under the usage caps; count it only if it made a live call."""
    client = llm()
    used = st.session_state.get("live_reviews", 0)
    client.live_allowed = used < SESSION_LIMIT and live_reviews_today() < DAILY_LIMIT
    before = client.live_calls
    with st.spinner(message):
        yield
    if client.live_calls > before:
        st.session_state.live_reviews = used + 1
        with shared()["lock"]:
            today = date.today().isoformat()
            shared()["daily"][today] = shared()["daily"].get(today, 0) + 1


def run_review(item: view.WorkItem, asset: Asset | None = None, defaults: AssetDefaults | None = None) -> None:
    """Review the item's document (first time) or its edited asset (a new revision)."""
    client, ref = llm(), reference()
    with counted_use(f"Reviewing {item.name}…"):
        if asset is not None:
            run = review_asset(asset, client, ref)
            run = run.model_copy(update={"notes": item.runs[0].notes if item.runs else []})
        elif item.doc is not None:
            doc = item.doc.model_copy(update={"overrides": {k: v for k, v in item.doc.overrides.items()
                                                              if k in ("asset_id", "title")}})
            run = review_document(doc, defaults or item.defaults, client, ref)
        else:
            run = review_asset(item.asset, client, ref)
    add_revision(item, run)


def add_revision(item: view.WorkItem, run) -> None:
    item.runs.append(run)
    item.decisions = {}
    item.rewrite = None
    if run.asset is not None:
        item.asset = run.asset
        item.defaults = AssetDefaults(channel=run.asset.channel, completeness=run.asset.completeness,
                                      offer_id=run.asset.offer_id, campaign_date=run.asset.campaign_date)


def add_items(new: list[view.WorkItem]) -> None:
    for item in new:
        base, n = item.id, 2
        while item.id in items():
            item.id, n = f"{base}-{n}", n + 1
        items()[item.id] = item
    if new:
        st.session_state.selected = new[0].id
    if len(new) == 1:  # a single ad is reviewed straight away; batches wait for "Review all"
        run_review(new[0])


def items_from_files(files: list[tuple[str, bytes]], defaults: AssetDefaults) -> None:
    intake = ingest(files, llm())
    for problem in intake.problems:
        st.warning(problem)
    new = []
    for doc in intake.documents:
        try:
            doc_defaults = document_defaults(doc, defaults)
        except ValueError as e:
            st.warning(str(e))
            doc_defaults = defaults
        new.append(view.WorkItem(id=re.sub(r"[^a-z0-9]+", "-", doc.name.lower()).strip("-"),
                                 name=doc.name, defaults=doc_defaults, doc=doc))
    add_items(new)


# -- intake -----------------------------------------------------------------------------------

st.title("ClearPath Compliance Review")
st.caption("Checks marketing copy against approved offers and advertising rules. "
           "A reviewer makes every decision; results never say an ad is \"compliant\".")

catalog = reference().catalog
offer_ids = sorted({o.offer_id for o in catalog.offers})

with st.container(border=True):
    st.markdown("**New ads** start with these settings (spreadsheet columns can override them per row).")
    c1, c2, c3, c4 = st.columns(4)
    upload_defaults = AssetDefaults(
        offer_id=c1.selectbox("Offer", offer_ids, index=offer_ids.index("CARD-MAIN"), key="in_offer"),
        channel=c2.selectbox("Channel", list(Channel), index=list(Channel).index(Channel.AFFILIATE),
                             format_func=lambda c: c.value.replace("_", " "), key="in_channel"),
        completeness=c3.selectbox("Supplied as", list(Completeness), format_func=lambda c: c.value,
                                  key="in_completeness"),
        campaign_date=c4.date_input("Campaign date", value=date(2026, 12, 1), key="in_date"),
    )
    tab_sample, tab_upload, tab_paste = st.tabs(["Try a sample", "Upload files", "Paste copy"])
    with tab_sample:
        choice = st.selectbox("Sample", list(SAMPLE_CHOICES), key="sample_choice")
        if st.button("Open sample", key="open_sample"):
            file = SAMPLE_CHOICES[choice]
            if file.endswith(".yaml"):
                add_items([view.load_preset(SAMPLES / file)])
            else:
                items_from_files([(file, (SAMPLES / file).read_bytes())], upload_defaults)
    with tab_upload:
        uploads = st.file_uploader("Files", type=UPLOAD_TYPES, accept_multiple_files=True,
                                   help="Each file is one ad; each spreadsheet row and email attachment "
                                        "is its own ad.", key="uploads")
        if st.button("Read files", disabled=not uploads, key="read_files"):
            items_from_files([(f.name, f.getvalue()) for f in uploads], upload_defaults)
    with tab_paste:
        pasted = st.text_area("Ad copy", height=160, key="pasted",
                              placeholder="Paste the ad. Leave a blank line between paragraphs.")
        if st.button("Review pasted copy", disabled=not pasted.strip(), key="review_pasted"):
            n = sum(i.doc is not None and i.doc.format == "pasted" for i in items().values()) + 1
            doc = Document(name=f"Pasted copy {n}", format="pasted", fidelity=Fidelity.EXACT, text=pasted)
            add_items([view.WorkItem(id=f"pasted-{n}", name=doc.name, defaults=upload_defaults, doc=doc)])


# -- sidebar: the ads in this session ------------------------------------------------------------

with st.sidebar:
    st.subheader("Ads in this session")
    if not items():
        st.caption("Open a sample, upload files, or paste copy.")
    else:
        ids = list(items())
        if st.session_state.get("selected") not in ids:
            st.session_state.selected = ids[0]
        # Labels include each ad's status, so the radio is rebuilt when a status
        # changes; the selection is kept separately and passed back in as the index.
        labels = [f"{items()[i].name} · {items()[i].status}" for i in ids]
        choice = st.radio("Ads", labels, index=ids.index(st.session_state.selected), label_visibility="collapsed")
        st.session_state.selected = ids[labels.index(choice)]
        pending = [i for i in items().values() if not i.runs]
        if pending and st.button(f"Review all {len(pending)} not yet reviewed", key="review_all"):
            for item in pending:
                run_review(item)
            st.rerun()
    st.divider()
    if read_secret("ANTHROPIC_API_KEY") is None:
        st.caption("⚪ No model API key is configured: only cached results (the samples) are available.")
    st.caption(f"Live reviews this session: {st.session_state.get('live_reviews', 0)} of {SESSION_LIMIT}. "
               "Identical requests reuse cached results and don't count. "
               "Everything here resets when the app restarts.")

if not items():
    st.stop()

item = items()[st.session_state.selected]
rev = len(item.runs)
k = f"{item.id}-r{rev}"  # widget keys change with each revision, so editors reload the latest text


# -- left: the ad -------------------------------------------------------------------------------

left, right = st.columns([5, 6], gap="large")

with left:
    st.subheader(item.name)
    transcribed = (item.asset is not None and item.asset.fidelity is Fidelity.TRANSCRIBED) or (
        item.doc is not None and item.doc.fidelity is Fidelity.TRANSCRIBED)
    if transcribed:
        st.warning("Transcribed: a model typed out this text from an image. Compare quotes with the original.")
        if item.doc and item.doc.original and (item.doc.media_type or "").startswith("image/"):
            st.image(item.doc.original, caption="Original")
        elif item.doc and item.doc.original:
            st.download_button("Download the original PDF", item.doc.original, file_name=item.doc.name,
                               key=f"{k}-orig")

    m1, m2, m3, m4 = st.columns(4)
    d = item.defaults
    meta = dict(
        offer_id=m1.selectbox("Offer", offer_ids, index=offer_ids.index(d.offer_id) if d.offer_id in offer_ids else 0,
                              key=f"{k}-offer"),
        channel=m2.selectbox("Channel", list(Channel), index=list(Channel).index(d.channel),
                             format_func=lambda c: c.value.replace("_", " "), key=f"{k}-channel"),
        completeness=m3.selectbox("Supplied as", list(Completeness), index=list(Completeness).index(d.completeness),
                                  format_func=lambda c: c.value, key=f"{k}-completeness"),
        campaign_date=m4.date_input("Campaign date", value=d.campaign_date, key=f"{k}-date"),
    )

    if item.asset is None:  # an uploaded or pasted document not yet reviewed
        st.text_area("Text read from the file", item.doc.text, height=220, disabled=True, key=f"{k}-raw")
        if st.button("Review", type="primary", key=f"{k}-review"):
            run_review(item, defaults=AssetDefaults(**meta))
            st.rerun()
    else:
        st.markdown(f"**The ad** · revision {max(rev, 1)} · one box per paragraph")
        extra = st.session_state.get(f"{k}-extra", 0)
        rows = [(s.id, s.role, s.text) for s in item.asset.sections]
        used_ids = {s.id for s in item.asset.sections}
        for n in range(extra):
            new_id = next(f"p{i}" for i in range(len(used_ids) + 1, 999) if f"p{i}" not in used_ids)
            used_ids.add(new_id)
            rows.append((new_id, SectionRole.BODY, ""))
        for sid, role, text in rows:
            r1, r2 = st.columns([1, 3])
            r1.selectbox("Role", list(SectionRole), index=list(SectionRole).index(role),
                         format_func=lambda x: x.value.replace("_", " "), key=f"{k}-{sid}-role")
            r1.checkbox("Remove", key=f"{k}-{sid}-remove")
            r2.text_area(f"Paragraph {sid}", text, key=f"{k}-{sid}-text", height=90)
        b1, b2 = st.columns(2)
        if b1.button("+ Add paragraph", key=f"{k}-add"):
            st.session_state[f"{k}-extra"] = extra + 1
            st.rerun()
        if b2.button(f"Re-review as revision {rev + 1}", type="primary", key=f"{k}-rereview"):
            sections = [{"id": sid, "role": st.session_state[f"{k}-{sid}-role"],
                         "text": st.session_state[f"{k}-{sid}-text"].strip()}
                        for sid, _, _ in rows
                        if not st.session_state[f"{k}-{sid}-remove"] and st.session_state[f"{k}-{sid}-text"].strip()]
            try:
                asset = Asset.model_validate(item.asset.model_dump() | meta | {"sections": sections})
            except ValidationError as e:
                st.error("This revision can't be reviewed: "
                         + "; ".join(err["msg"].removeprefix("Value error, ") for err in e.errors())
                         + ". A paragraph box can't contain a blank line; use \"+ Add paragraph\".")
            else:
                run_review(item, asset=asset)
                st.rerun()


# -- right: the results --------------------------------------------------------------------------


def add_to_request_control(key: str) -> None:
    """For "also noted" points: opt in to the revision request (nothing to dismiss)."""
    if item.decisions.get(key):
        c1, c2 = st.columns([4, 1])
        c1.caption("✔ Added to the revision request")
        if c2.button("Undo", key=f"{k}-undo-{key}"):
            item.decisions.pop(key)
            item.rewrite = None  # drafted for the old decisions
            st.rerun()
    elif st.button("Add to request", key=f"{k}-add-{key}"):
        item.decisions[key] = view.Decision(status="confirmed")
        item.rewrite = None
        st.rerun()


def decision_controls(key: str) -> None:
    decision = item.decisions.get(key)
    if decision:
        label = "✔ Confirmed" if decision.status == "confirmed" else f"✖ Dismissed: {decision.reason}"
        c1, c2 = st.columns([4, 1])
        c1.caption(label)
        if c2.button("Undo", key=f"{k}-undo-{key}"):
            item.decisions.pop(key)
            item.rewrite = None  # drafted for the old decisions
            st.rerun()
        return
    c1, c2, c3 = st.columns([1, 3, 1])
    if c1.button("Confirm", key=f"{k}-confirm-{key}"):
        item.decisions[key] = view.Decision(status="confirmed")
        item.rewrite = None
        st.rerun()
    reason = c2.text_input("Reason to dismiss", key=f"{k}-reason-{key}", label_visibility="collapsed",
                           placeholder="Reason to dismiss")
    if c3.button("Dismiss", key=f"{k}-dismiss-{key}", disabled=not reason.strip()):
        item.decisions[key] = view.Decision(status="dismissed", reason=reason.strip())
        item.rewrite = None
        st.rerun()


def result_card(r, label: str) -> None:
    with st.container(border=True):
        st.markdown(f"**{label}** · `{r.rule_id}`")
        st.markdown(md(r.message))
        if r.quote:
            st.markdown(f"> {md(r.quote)}")
        cites = " · ".join(x for x in (r.offer_ref, f"expected: {r.expected}" if r.expected else None) if x)
        if cites:
            st.caption(cites)
        if r.suggestion:
            st.markdown(f"*Suggested:* {md(r.suggestion)}")
        decision_controls(view.result_key(r))
        for f in also_noted.get(view.result_key(r), []):
            with st.container(border=True):
                verified = "evidence verified" if f.tier == 2 else "not verified"
                st.markdown(f"**AI also noted on these words** ({verified}): {md(f.problem)}")
                if f.facts:
                    st.caption("Cites " + "; ".join(f"{x.path} = {x.actual if x.ok else x.cited}" for x in f.facts))
                if f.suggestion:
                    st.markdown(f"*Suggested:* {md(f.suggestion)}")
                add_to_request_control(view.also_noted_key(f))


def flag_card(f) -> None:
    with st.container(border=True):
        st.markdown("**AI flag · needs your judgment**" + (f" · `{', '.join(f.rule_ids)}`" if f.rule_ids else ""))
        st.markdown(md(f.problem))
        st.markdown(f"> {md(f.quote)}")
        st.caption("Not verified: " + " ".join(f.unverified))
        if f.suggestion:
            st.markdown(f"*Suggested:* {md(f.suggestion)}")
        decision_controls(view.flag_key(f))


with right:
    run = item.latest
    if run is None:
        st.info("Not reviewed yet.")
        st.stop()
    for problem in run.problems:
        st.error(problem)
    status = [f"Revision {rev}", f"{run.seconds:.1f} s"]
    if run.cached:
        status.append("cached result")
    if run.review and run.review.offer_label:
        status.append(f"checked against {run.review.offer_label}")
    st.caption(" · ".join(status))
    if run.review is None:
        st.stop()

    diff = view.changes(item.runs[-2].review if rev > 1 and item.runs[-2].review else None, run.review)
    if diff:
        st.success(f"Since revision {rev - 1}: {len(diff.cleared)} cleared, {len(diff.still_open)} still open, "
                   f"{len(diff.new)} new.")
        for r in diff.cleared:
            st.caption(f"✓ cleared: {r.rule_id} · {r.aspect}")

    g = view.group(run.review)
    also_noted = view.also_noted(run.asset, run.review)
    findings = g.rule_findings + g.ai_findings
    st.markdown(f"#### 🔴 Findings ({len(findings)})")
    for r in g.rule_findings:
        result_card(r, "Rule finding")
    for r in g.ai_findings:
        result_card(r, "AI judgment · evidence verified")
    if not findings:
        st.caption("None on the checks that ran (see coverage below).")
    st.markdown(f"#### 🟡 Needs evidence ({len(g.needs_evidence)})")
    for r in g.needs_evidence:
        result_card(r, f"Needs evidence · {REQUEST_LABELS[r.request_type]}")
    st.markdown(f"#### 🔵 AI flags: your judgment ({len(g.flags)})")
    for f in g.flags:
        flag_card(f)
    with st.expander(f"⚪ No issue on these checks ({len(g.no_issue)})"):
        for r in g.no_issue:
            st.markdown(f"- `{r.rule_id}` · {r.aspect}: {md(r.message)}" + (f" — “{md(r.quote)}”" if r.quote else ""))

    st.markdown("#### 📋 Revision request")
    st.caption("Findings and evidence requests unless dismissed, plus AI flags and \"also noted\" points you "
               "added. Copy and send.")
    st.code(view.revision_request(run.review, item.decisions), language=None, wrap_lines=True)

    st.markdown("#### ✍️ Suggested rewrite")
    draft = item.rewrite
    if draft is None:
        if not targets(run, item.decisions):
            st.caption("No open findings to rewrite.")
        else:
            st.caption("The AI drafts new wording for the paragraphs with findings (not dismissed), using only "
                       "offer facts. The draft then goes through the same review as any ad, and only a draft "
                       "that passes is offered.")
            if st.button("Draft a rewrite", key=f"{k}-draft"):
                with counted_use("Drafting and re-reviewing a rewrite…"):
                    item.rewrite = rewrite(run, item.decisions, llm(), reference())
                st.rerun()
    elif draft.status == "passed":
        attempt = draft.passed
        tries = "on the first try" if len(draft.attempts) == 1 else "after one retry"
        st.success(f"AI draft · passed re-review {tries} ({draft.seconds:.0f} s). You decide whether to use it.")
        st.markdown(md(attempt.summary))
        for before, after in zip(item.asset.sections, attempt.draft.sections):
            if before.text != after.text:
                c1, c2 = st.columns(2)
                c1.caption(f"Now · {before.id}")
                c1.markdown(f"> {md(before.text)}")
                c2.caption(f"Draft · {after.id}")
                c2.markdown(f"> {md(after.text)}")
        flags = attempt.run.review.advisory
        st.caption(f"Re-review of the draft: no findings, no new evidence requests, {len(flags)} AI "
                   f"flag{'s' * (len(flags) != 1)} for your judgment.")
        for f in flags:
            st.caption(f"🔵 “{f.quote}”: {f.problem}")
        b1, b2 = st.columns(2)
        if b1.button(f"Apply as revision {rev + 1}", type="primary", key=f"{k}-apply"):
            add_revision(item, attempt.run)  # already reviewed: no second review needed
            st.rerun()
        if b2.button("Discard draft", key=f"{k}-discard"):
            item.rewrite = None
            st.rerun()
    else:
        st.warning("The automatic rewrite didn't pass re-review (two tries). Use the template fixes below, "
                   "or edit the ad by hand.")
        for n, attempt in enumerate(draft.attempts, 1):
            for failure in attempt.failures:
                st.caption(f"Try {n}: {failure}")
        st.code(draft.template, language=None, wrap_lines=True)
        if st.button("Discard", key=f"{k}-discard"):
            item.rewrite = None
            st.rerun()

    cov = view.coverage(run, reference())
    with st.expander("🧭 Coverage: what was and wasn't checked", expanded=True):
        st.markdown(f"**Offer:** {cov.offer or 'not determined'}")
        st.markdown("**Rules that ran**")
        for c in cov.checked:
            st.markdown(f"- `{c.rule_id}` {md(c.title)}: {c.findings} finding(s), "
                        f"{c.needs_evidence} needing evidence, {c.no_issue} with no issue")
        if not cov.checked:
            st.markdown("- None: no claims were found for the rules to check.")
        if cov.not_triggered:
            st.markdown("**Rules with nothing to check in this ad**")
            for t in cov.not_triggered:
                st.markdown(f"- {md(t)}")
        st.markdown(f"**AI open review:** {md(cov.open_review)}")
        if cov.this_asset:
            st.markdown("**Limits for this ad**")
            for t in cov.this_asset:
                st.markdown(f"- {md(t)}")
        st.markdown("**Never checked by this tool**")
        for t in cov.never_checked:
            st.markdown(f"- {md(t)}")
