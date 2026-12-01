"""Shared resources and drawing helpers for the pages. Logic stays in clearpath/."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import streamlit as st
from pydantic import ValidationError

from clearpath import view
from clearpath.checks import load_reference_data
from clearpath.demo import seed
from clearpath.llm import LLM, Mode
from clearpath.models import Asset, Channel, Completeness, Fidelity, Outcome, RequestType, SectionRole
from clearpath.pipeline import AssetDefaults, ReviewRun
from clearpath.rewrite import rewrite, targets
from clearpath.workflow import Workflow

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
RECORDINGS = ROOT / "recordings"
SESSION_LIMIT = 25  # live reviews per browser session
DAILY_LIMIT = 300  # live reviews per day, across the app

REQUEST_LABELS = {
    RequestType.MISSING_MATERIAL: "Send the full ad",
    RequestType.SUBSTANTIATION: "Proof needed",
    RequestType.PLACEMENT: "Reviewer to check the layout",
    RequestType.OFFER_INFO: "Confirm which offer",
    RequestType.CLARIFICATION: "Say what it covers",
}
HIGHLIGHT = {"must": "red", "proof": "orange", "look": "blue"}


# -- shared resources ----------------------------------------------------------------------


@st.cache_resource
def reference():
    return load_reference_data()


@st.cache_resource
def shared() -> dict:
    """App-wide, in memory: the answer cache and the daily usage count."""
    return {"memory": {}, "daily": {}, "lock": threading.Lock()}


@st.cache_resource
def store() -> Workflow:
    """The team's shared queue, seeded with the sample ads (from cached reviews, at no cost)."""
    workflow = Workflow(reference())
    seeder = LLM(Mode.CACHED, recordings=RECORDINGS, memory=shared()["memory"])
    seeder.live_allowed = False
    seed(workflow, seeder, reference(), SAMPLES)
    return workflow


def llm() -> LLM:
    if "llm" not in st.session_state:
        st.session_state.llm = LLM(Mode.CACHED, recordings=RECORDINGS, memory=shared()["memory"])
    return st.session_state.llm


def me() -> str:
    return st.session_state.get("name") or "Anonymous"


@contextmanager
def counted_use(message: str):
    """Run model work under the usage caps; count it only if it made a live call."""
    client = llm()
    used = st.session_state.get("live_reviews", 0)
    today = date.today().isoformat()
    client.live_allowed = used < SESSION_LIMIT and shared()["daily"].get(today, 0) < DAILY_LIMIT
    before = client.live_calls
    with st.spinner(message):
        yield
    if client.live_calls > before:
        st.session_state.live_reviews = used + 1
        with shared()["lock"]:
            shared()["daily"][today] = shared()["daily"].get(today, 0) + 1


def md(text: str) -> str:
    """Escape Markdown (and Streamlit's $...$ math) so ad copy shows literally."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!$|>~<:])", r"\\\1", text)


def details_inputs(defaults: AssetDefaults, key: str) -> AssetDefaults:
    """Offer, channel, supplied-as, and campaign date: the facts the review is checked against."""
    offers = sorted({o.offer_id for o in reference().catalog.offers})
    c1, c2, c3, c4 = st.columns([3, 3, 2, 2])
    return AssetDefaults(
        offer_id=c1.selectbox("Offer", offers, index=offers.index(defaults.offer_id)
                              if defaults.offer_id in offers else 0, key=f"{key}-offer"),
        channel=c2.selectbox("Channel", list(Channel), index=list(Channel).index(defaults.channel),
                             format_func=lambda c: c.value.replace("_", " ").capitalize(), key=f"{key}-channel"),
        completeness=c3.selectbox("Supplied as", list(Completeness),
                                  index=list(Completeness).index(defaults.completeness),
                                  format_func=lambda c: {"complete": "Whole ad", "excerpt": "Excerpt"}[c.value],
                                  key=f"{key}-completeness"),
        campaign_date=c4.date_input("Campaign date", value=defaults.campaign_date, key=f"{key}-date"),
    )


# -- the ad ------------------------------------------------------------------------------------


def _spans(run: ReviewRun) -> dict[str, list[tuple[int, int, str]]]:
    out: dict[str, list[tuple[int, int, str]]] = {}
    if run.review is None or run.asset is None:
        return out
    marks = [(r.section_id, r.quote, "must" if r.outcome is Outcome.FINDING else "proof")
             for r in run.review.results if r.outcome is not Outcome.NO_ISSUE]
    marks += [(f.section_id, f.quote, "look") for f in run.review.advisory]
    for section_id, quote, kind in marks:
        section = run.asset.section(section_id) if section_id else None
        if section is None or not quote:
            continue
        start = section.text.find(quote)
        if start >= 0:
            out.setdefault(section_id, []).append((start, start + len(quote), kind))
    return out


def _highlight(text: str, spans: list[tuple[int, int, str]]) -> str:
    rank = {"must": 0, "proof": 1, "look": 2}
    kinds: list[str | None] = [None] * len(text)
    for start, end, kind in spans:
        for i in range(start, end):
            if kinds[i] is None or rank[kind] < rank[kinds[i]]:
                kinds[i] = kind
    out, i = [], 0
    while i < len(text):
        j = i
        while j < len(text) and kinds[j] == kinds[i]:
            j += 1
        chunk = md(text[i:j]).replace("\n", "  \n")
        out.append(f":{HIGHLIGHT[kinds[i]]}-background[{chunk}]" if kinds[i] else chunk)
        i = j
    return "".join(out)


def show_ad(item: view.WorkItem) -> None:
    """The ad as a reader sees it, with the problem words highlighted."""
    run = item.latest
    if item.asset is None:
        st.text(item.doc.text if item.doc else "")
        return
    if item.asset.fidelity is Fidelity.TRANSCRIBED:
        st.info("This text was typed out from an image by AI. Compare it with the original.", icon="🖼️")
        if item.doc and item.doc.original and (item.doc.media_type or "").startswith("image/"):
            st.image(item.doc.original, caption="Original")
    spans = _spans(run) if run else {}
    with st.container(border=True):
        for section in item.asset.sections:
            st.caption(section.role.value.replace("_", " ").upper())
            st.markdown(_highlight(section.text, spans.get(section.id, [])))
    used = {kind for marks in spans.values() for _, _, kind in marks}
    legend = {"must": "problem to fix", "proof": "question to answer", "look": "possible issue (AI)"}
    if used:
        st.caption(" · ".join(f":{HIGHLIGHT[k]}-background[{legend[k]}]" for k in legend if k in used))


def edit_ad(item: view.WorkItem, key: str) -> Asset | None:
    """Paragraph editor. Returns the edited ad when the user asks to check it, else None."""
    sections = list(item.asset.sections)
    extra = st.session_state.get(f"{key}-extra", 0)
    used = {s.id for s in sections}
    for _ in range(extra):
        new_id = next(f"p{i}" for i in range(len(used) + 1, 999) if f"p{i}" not in used)
        used.add(new_id)
        sections.append(item.asset.sections[0].model_copy(update={"id": new_id, "role": SectionRole.BODY, "text": "x"}))
    st.caption("One box per paragraph. A disclosure counts as \"next to\" a rate only in the same box.")
    for n, s in enumerate(sections):
        is_new = n >= len(item.asset.sections)
        st.text_area(s.role.value.replace("_", " ").capitalize(), "" if is_new else s.text,
                     key=f"{key}-{s.id}-text", height=80)
    with st.expander("Paragraph types, adding paragraphs, and ad details"):
        for s in sections:
            c1, c2 = st.columns([3, 1])
            c1.selectbox(f"Type of paragraph {s.id}", list(SectionRole), index=list(SectionRole).index(s.role),
                         format_func=lambda r: r.value.replace("_", " ").capitalize(), key=f"{key}-{s.id}-role")
            c2.checkbox("Remove", key=f"{key}-{s.id}-remove")
        if st.button("+ Add a paragraph", key=f"{key}-add"):
            st.session_state[f"{key}-extra"] = extra + 1
            st.rerun()
        details = details_inputs(item.defaults, key)
    if not st.button("Check this version", type="primary", key=f"{key}-check"):
        return None
    new = [{"id": s.id, "role": st.session_state[f"{key}-{s.id}-role"], "text": st.session_state[f"{key}-{s.id}-text"].strip()}
           for s in sections
           if not st.session_state[f"{key}-{s.id}-remove"] and st.session_state[f"{key}-{s.id}-text"].strip()]
    try:
        return Asset.model_validate(item.asset.model_dump() | details.model_dump() | {"sections": new})
    except ValidationError as e:
        st.error("This version can't be checked: "
                 + "; ".join(err["msg"].removeprefix("Value error, ") for err in e.errors())
                 + ". A box can't contain a blank line; add a paragraph instead.")
        return None


# -- the results ---------------------------------------------------------------------------------

Mark = Callable[[str, "view.Decision | None"], None]


def summary(run: ReviewRun | None) -> str:
    if run is None:
        return "not checked yet"
    if run.review is None:
        return "check incomplete"
    g = view.group(run.review)
    problems, questions, possible = len(g.rule_findings) + len(g.ai_findings), len(g.needs_evidence), len(g.flags)
    if not (problems or questions):
        return "nothing found" + (f" · {possible} possible (AI)" if possible else "")
    parts = [f"{problems} to fix" if problems else "", f"{questions} question{'s' * (questions != 1)}" if questions else "",
             f"{possible} possible (AI)" if possible else ""]
    return " · ".join(p for p in parts if p)


def show_results(item: view.WorkItem, *, mark: Mark | None, key: str, after_problems: Callable | None = None) -> None:
    """Results in plain language. `mark` (reviewers only) records confirm/dismiss.
    `after_problems` draws something right after the problems (the "Fix it for me" button)."""
    run = item.latest
    if run is None:
        st.info("Not checked yet.")
        return
    for problem in run.problems:
        st.error(problem)
    if run.review is None:
        return

    g = view.group(run.review)
    problems = g.rule_findings + g.ai_findings
    if problems:
        st.error(f"**{len(problems)} problem{'s' * (len(problems) != 1)} to fix**", icon="🔴")
    elif g.needs_evidence:
        st.warning("**No problems found, but there are questions to answer**", icon="🟠")
    else:
        st.success("**Nothing found on the checks that ran**", icon="✅")
    if len(item.runs) > 1 and item.runs[-2].review:
        diff = view.changes(item.runs[-2].review, run.review)
        st.caption(f"Compared with the previous version: {len(diff.cleared)} fixed, "
                   f"{len(diff.still_open)} still open, {len(diff.new)} new.")

    also = view.also_noted(run.asset, run.review)
    for r in problems:
        _result_card(r, item, mark, key, also.get(view.result_key(r), []))
    if after_problems:
        after_problems()
    if g.needs_evidence:
        with st.expander(f"🟠 Questions to answer ({len(g.needs_evidence)})", expanded=not problems):
            for r in g.needs_evidence:
                _result_card(r, item, mark, key, [])
    if g.flags:
        with st.expander(f"🔵 Possible issues, flagged by AI but not confirmed ({len(g.flags)})"):
            for f in g.flags:
                _flag_card(f, item, mark, key)
    _checked(run, g.no_issue)


def _decision_controls(row, key: str, item: view.WorkItem, mark: Mark | None, prefix: str, *,
                       opt_in: bool = False) -> None:
    """Reviewer buttons, drawn into `row`. Submitters (mark=None) get none."""
    if mark is None:
        return
    decision = item.decisions.get(key)
    if decision:
        label = ("✔ In your message" if opt_in else "✔ Confirmed") if decision.status == "confirmed" \
            else f"✖ Dismissed: {decision.reason}"
        row.caption(label)
        if row.button("Undo", key=f"{prefix}-undo-{key}", width="content"):
            mark(key, None)
            st.rerun()
        return
    if opt_in:
        if row.button("Add to my message", key=f"{prefix}-add-{key}", width="content"):
            mark(key, view.Decision(status="confirmed"))
            st.rerun()
        return
    if row.button("✔ Confirm", key=f"{prefix}-confirm-{key}", width="content"):
        mark(key, view.Decision(status="confirmed"))
        st.rerun()
    with row.popover("Dismiss", width="content"):
        reason = st.text_input("Why is this not a problem?", key=f"{prefix}-reason-{key}")
        if st.button("Dismiss", key=f"{prefix}-dismiss-{key}", disabled=not reason.strip()):
            mark(key, view.Decision(status="dismissed", reason=reason.strip()))
            st.rerun()


def _result_card(r, item: view.WorkItem, mark: Mark | None, prefix: str, also: list) -> None:
    with st.container(border=True):
        lead = f"{REQUEST_LABELS[r.request_type]}: " if r.outcome is Outcome.NEEDS_EVIDENCE else ""
        message = re.sub(r" \(checked: [^)]*\)", "", r.message)  # internal detail, not for readers
        st.markdown(f"**{md(lead + message)}**")
        if r.quote:
            st.markdown(f"> {md(r.quote)}")
        if r.suggestion:
            st.markdown(f"💡 {md(r.suggestion)}")
        row = st.container(horizontal=True)
        with row.popover("Why?", width="content"):
            rule = reference().policies.rule(r.rule_id)
            st.markdown(f"**Rule:** {md(rule.title)} ({r.rule_id})")
            if r.expected:
                st.markdown(f"**The offer says:** {md(r.expected)}")
            if r.tier == 2:
                st.caption("Found by AI. The offer facts it cites were checked by the tool.")
            for f in also:
                st.markdown(f"**AI also noted:** {md(f.problem)}")
                if mark is not None:
                    _decision_controls(st.container(horizontal=True), view.also_noted_key(f), item, mark, prefix,
                                       opt_in=True)
        _decision_controls(row, view.result_key(r), item, mark, prefix)


def _flag_card(f, item: view.WorkItem, mark: Mark | None, prefix: str) -> None:
    with st.container(border=True):
        st.markdown(f"**{md(f.problem)}**")
        st.markdown(f"> {md(f.quote)}")
        if f.suggestion:
            st.markdown(f"💡 {md(f.suggestion)}")
        row = st.container(horizontal=True)
        with row.popover("Why unconfirmed?", width="content"):
            st.markdown(md(" ".join(f.unverified)))
        _decision_controls(row, view.flag_key(f), item, mark, prefix, opt_in=True)


def _checked(run: ReviewRun, passed: list) -> None:
    cov = view.coverage(run, reference())
    with st.expander("What was checked"):
        st.markdown(f"**Checked against:** {cov.offer or 'no offer (the version couldn’t be determined)'}")
        if passed:
            st.markdown("**Passed**")
            for r in passed:
                st.markdown(f"- ✓ {md(r.message)}")
        st.markdown(f"**AI read of the whole ad:** {md(cov.open_review)}")
        if cov.this_asset:
            st.markdown("**Limits for this ad**")
            for t in cov.this_asset:
                st.markdown(f"- {md(t)}")
        st.markdown("**Never checked by this tool**")
        for t in cov.never_checked:
            st.markdown(f"- {md(t.split(': ', 1)[0])}")


# -- rewrites -------------------------------------------------------------------------------------


def suggest_fix(item: view.WorkItem, key: str, *, action_label: str, on_use: Callable) -> None:
    """Draft a fix, re-reviewed before it's shown. `on_use(attempt)` decides what "use it" does."""
    run = item.latest
    if run is None or run.review is None or not targets(run, item.decisions):
        return
    draft = item.rewrite
    if draft is None:
        if st.button("✨ Fix it for me", key=f"{key}-draft",
                     help="AI rewrites the paragraphs with problems using only offer facts. The draft is "
                          "checked like any ad, and only a draft that passes is shown."):
            with counted_use("Drafting a fix and checking it…"):
                item.rewrite = rewrite(run, item.decisions, llm(), reference())
            st.rerun()
        return
    with st.container(border=True):
        if draft.status == "passed":
            attempt = draft.passed
            st.markdown("**✨ Suggested fix** · it passed the same check as any ad")
            for before in item.asset.sections:
                after = attempt.draft.section(before.id)
                if after is None:
                    st.markdown(f"~~{md(before.text)}~~ (removed)")
                elif after.text != before.text:
                    st.markdown(f"{md(after.text)}")
            for f in attempt.run.review.advisory:
                st.caption(f"Possible issue (AI): “{f.quote}”: {f.problem}")
            c1, c2 = st.columns(2)
            if c1.button(action_label, type="primary", key=f"{key}-use"):
                on_use(attempt)
                st.rerun()
        else:
            st.warning("The AI couldn't produce a fix that passes the check. Suggested fixes per problem:")
            st.code(draft.template.split("\n", 1)[1], language=None, wrap_lines=True)
            c2 = st.columns(2)[1]
        if c2.button("Discard", key=f"{key}-discard"):
            item.rewrite = None
            st.rerun()
