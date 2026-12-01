"""Shared resources and drawing helpers for the pages. Logic stays in clearpath/."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import streamlit as st
from pydantic import ValidationError

from clearpath import view
from clearpath.auth import SESSION_KEY
from clearpath.checks import load_reference_data
from clearpath.demo import seed
from clearpath.llm import LLM, Mode
from clearpath.ingest import Document
from clearpath.models import Asset, Channel, Completeness, Fidelity, Outcome, RequestType, SectionRole
from clearpath.pipeline import AssetDefaults, ReviewRun
from clearpath.rewrite import rewrite, targets
from clearpath.workflow import Status, Workflow, route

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
# One color per kind of result, used for the number on its card and the words it marks in the ad.
COLOR = {"must": "red", "proof": "orange", "look": "blue"}
LEGEND = {"must": "problem to fix", "proof": "question to answer", "look": "possible issue (AI)"}
# Paragraph roles shown as a small label above the text. Body copy needs none.
ROLE_LABELS = {r: r.value.replace("_", " ").capitalize() for r in SectionRole if r is not SectionRole.BODY}
# Menus and footers of a web page: shown on one muted line, not as paragraphs of their own.
FURNITURE = (SectionRole.OTHER, SectionRole.FOOTER)

# A little CSS on top of the theme (.streamlit/config.toml): a readable line
# length on wide screens, and white cards on the tinted page.
CSS = """
<style>
[data-testid="stMainBlockContainer"] { max-width: 1240px; }
[class*="st-key-card-"] { background: #ffffff; box-shadow: 0 1px 2px rgba(16, 24, 40, 0.05); }
[class*="st-key-ad-"] { background: #ffffff; box-shadow: 0 1px 2px rgba(16, 24, 40, 0.05); }
[class*="st-key-ad-"] p { font-size: 1.05rem; line-height: 1.7; }
/* The host's toolbar buttons (GitHub, Fork) and the app menu (View source) aren't part of this tool. */
[data-testid="stToolbarActions"], [data-testid="stMainMenu"], [data-testid="stAppDeployButton"] {
  display: none !important;
}
</style>
"""
PREVIEW_HEIGHT = 440  # of the original file shown above the ad text, in pixels
KEPT_ON_RESTART = (SESSION_KEY, "llm", "live_reviews")  # the sign-in and the usage count survive a restart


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


def live_allowed() -> bool:
    """True while this session and the app are under their usage caps."""
    used = st.session_state.get("live_reviews", 0)
    return used < SESSION_LIMIT and shared()["daily"].get(date.today().isoformat(), 0) < DAILY_LIMIT


def count_live_review() -> None:
    today = date.today().isoformat()
    st.session_state.live_reviews = st.session_state.get("live_reviews", 0) + 1
    with shared()["lock"]:
        shared()["daily"][today] = shared()["daily"].get(today, 0) + 1


@contextmanager
def counted_use(message: str):
    """Run model work under the usage caps; count it only if it made a live call."""
    client = llm()
    client.live_allowed = live_allowed()
    before = client.live_calls
    with st.spinner(message):
        yield
    if client.live_calls > before:
        count_live_review()


def md(text: str) -> str:
    """Escape Markdown (and Streamlit's $...$ math) so ad copy shows literally."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!$|>~<:])", r"\\\1", text)


def ago(when: datetime) -> str:
    minutes = max(0, int((datetime.now(UTC) - when).total_seconds() // 60))
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h" if minutes < 60 * 24 else f"{minutes // (60 * 24)} d"


def offer_name(offer_id: str) -> str:
    return next((o.name for o in reference().catalog.offers if o.offer_id == offer_id), offer_id)


def channel_name(channel: Channel) -> str:
    """The channel in words. It is optional: "other" also stands for "not given"."""
    return "Other / not specified" if channel is Channel.OTHER else channel.value.replace("_", " ").capitalize()


def about(offer_id: str, channel: Channel) -> str:
    """What an ad is for, on one line: the offer, and the channel if one was given."""
    return offer_id if channel is Channel.OTHER else f"{offer_id} · {channel_name(channel).lower()}"


def restart_demo() -> None:
    """Put the demo back to how it starts: the sample queue, an empty audit trail, no drafts.

    The queue is shared, so this resets it for everyone. The sign-in and the count of paid checks are kept.
    """
    store.clear()  # the next store() call builds the queue again from the samples, at no cost
    for key in [k for k in st.session_state if k not in KEPT_ON_RESTART]:
        del st.session_state[key]
    st.session_state.go_to = "app/home.py"
    st.session_state.restarted = True


def restart_control(key: str) -> None:
    st.caption("Clears the queue, the audit log, and your drafts, and puts the sample ads back. "
               "The queue is shared, so this resets it for everyone.")
    st.button("Restart the demo", icon=":material/restart_alt:", key=f"restart-{key}", on_click=restart_demo)


# -- page frame ------------------------------------------------------------------------------


def chrome() -> None:
    st.html(CSS)


def page_header(title: str, caption: str | None = None) -> None:
    """The page title, with who you are (and a way to change it) on the right."""
    role = st.session_state.get("role")
    left, right = st.columns([3, 1], vertical_alignment="center")
    left.title(title)
    if role:
        with right.container(horizontal=True, horizontal_alignment="right"):
            with st.popover(f"{me()} · {role.lower()}", icon=":material/account_circle:", width="content"):
                st.text_input("Your name (shown in the queue and the audit log)", key=f"{role}-name")
                st.page_link("app/home.py", label="Switch between submitter and reviewer", icon=":material/swap_horiz:")
                st.divider()
                restart_control(role)
    if caption:
        st.caption(caption)


def details_inputs(defaults: AssetDefaults, key: str) -> AssetDefaults:
    """Offer, channel, supplied-as, and campaign date: the facts the review is checked against."""
    offers = sorted({o.offer_id for o in reference().catalog.offers})
    c1, c2, c3, c4 = st.columns([3, 2, 2, 2])
    return AssetDefaults(
        offer_id=c1.selectbox("Offer", offers, index=offers.index(defaults.offer_id)
                              if defaults.offer_id in offers else 0, key=f"{key}-offer",
                              format_func=lambda o: f"{offer_name(o)} · {o}"),
        channel=c2.selectbox("Channel (optional)", list(Channel), index=list(Channel).index(defaults.channel),
                             format_func=channel_name, key=f"{key}-channel",
                             help="Where the ad will run. It gives the AI reviewer context; no rule depends on it. "
                                  "Choose “Other / not specified” if you don't know."),
        completeness=c3.selectbox("Supplied as", list(Completeness),
                                  index=list(Completeness).index(defaults.completeness),
                                  format_func=lambda c: {"complete": "Whole ad", "excerpt": "Excerpt"}[c.value],
                                  key=f"{key}-completeness"),
        campaign_date=c4.date_input("Campaign date", value=defaults.campaign_date, key=f"{key}-date"),
    )


def result_badges(run: ReviewRun | None) -> str:
    """One badge per kind of result, for lists: what is waiting in this ad."""
    if run is None:
        return ":gray-badge[Not checked yet]"
    if run.review is None or not run.complete:
        return ":gray-badge[:material/error: Check incomplete]"
    g = view.group(run.review)
    problems, questions, possible = len(g.rule_findings) + len(g.ai_findings), len(g.needs_evidence), len(g.flags)
    badges = []
    if problems:
        badges.append(f":red-badge[{problems} to fix]")
    if questions:
        badges.append(f":orange-badge[{questions} question{'s' * (questions != 1)}]")
    if not (problems or questions):  # green only when it can be approved in one click
        badges.append(":green-badge[:material/check: Nothing found]" if route(run)[0] is Status.FAST_LANE
                      else ":violet-badge[:material/visibility: Needs a look]")
    elif run.needs_look:
        badges.append(":violet-badge[:material/visibility: Needs a look]")
    if possible:
        badges.append(f":blue-badge[{possible} possible (AI)]")
    return " ".join(badges)


def summary(run: ReviewRun | None) -> str:
    """The same as result_badges, in plain words."""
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


def preview(item: view.WorkItem, limit: int = 200) -> str:
    """The ad's opening words, skipping menus and footers."""
    if item.asset is None:
        return (item.doc.text if item.doc else "")[:limit]
    text = " ".join(s.text for s in item.asset.sections if s.role not in FURNITURE) \
        or " ".join(s.text for s in item.asset.sections)
    return text[:limit] + ("…" if len(text) > limit else "")


# -- the ad ------------------------------------------------------------------------------------


def numbers(run: ReviewRun | None) -> dict[str, int]:
    """Each open result's number, in the order the cards appear. The same number marks its words in the ad."""
    if run is None or run.review is None:
        return {}
    g = view.group(run.review)
    keys = [view.result_key(r) for r in g.rule_findings + g.ai_findings + g.needs_evidence]
    keys += [view.flag_key(f) for f in g.flags]
    return {key: n for n, key in enumerate(keys, 1)}


def _marks(run: ReviewRun) -> dict[str, list[tuple[int, int, str, int]]]:
    """Per paragraph: (start, end, kind, number) for the words each open result points at."""
    out: dict[str, list[tuple[int, int, str, int]]] = {}
    if run.review is None or run.asset is None:
        return out
    number = numbers(run)
    marks = [(r.section_id, r.quote, "must" if r.outcome is Outcome.FINDING else "proof", number[view.result_key(r)])
             for r in run.review.results if r.outcome is not Outcome.NO_ISSUE]
    marks += [(f.section_id, f.quote, "look", number[view.flag_key(f)]) for f in run.review.advisory]
    for section_id, quote, kind, n in marks:
        section = run.asset.section(section_id) if section_id else None
        if section is None or not quote:
            continue
        start = section.text.find(quote)
        if start >= 0:
            out.setdefault(section_id, []).append((start, start + len(quote), kind, n))
    return out


def _highlight(text: str, marks: list[tuple[int, int, str, int]], line_break: str = "  \n") -> str:
    """The paragraph as Markdown: marked words tinted, each stretch led by its result numbers."""
    rank = {"must": 0, "proof": 1, "look": 2}
    kinds: list[str | None] = [None] * len(text)
    lead: dict[int, list[tuple[int, str]]] = {}  # where a stretch starts -> the numbers to show there
    for start, end, kind, n in sorted(marks, key=lambda m: m[3]):
        lead.setdefault(start, []).append((n, kind))
        for i in range(start, end):
            if kinds[i] is None or rank[kind] < rank[kinds[i]]:
                kinds[i] = kind
    out, i = [], 0
    while i < len(text):
        j = i + 1
        while j < len(text) and kinds[j] == kinds[i] and j not in lead:
            j += 1
        out += [f":{COLOR[kind]}-badge[{n}] " for n, kind in lead.get(i, [])]
        chunk = md(text[i:j]).replace("\n", line_break)
        out.append(f":{COLOR[kinds[i]]}-background[{chunk}]" if kinds[i] else chunk)
        i = j
    return "".join(out)


@st.cache_data(max_entries=24, show_spinner=False)
def pdf_pages(data: bytes) -> list[bytes]:
    """A PDF's pages as pictures; empty if it can't be drawn (then the file is offered as a download)."""
    try:
        return view.pdf_page_images(data)
    except Exception:  # an unusual PDF: the text was still read, only the picture is missing
        return []


def show_original(doc: Document | None, *, key: str, expanded: bool) -> None:
    """The file as it was uploaded. Pictures, PDFs, and web pages are shown; other files are a download."""
    if doc is None or doc.original is None:
        return
    kind, name = doc.media_type or "", view.file_name(doc)
    page = kind == "text/html" and len(doc.original) <= view.MAX_PAGE_PREVIEW_BYTES
    pages = pdf_pages(doc.original) if kind == "application/pdf" else []
    if not (kind.startswith("image/") or pages or page):
        st.download_button(f"Download the original: {md(name)}", doc.original, file_name=name, mime=kind or None,
                           icon=":material/download:", key=f"{key}-original", on_click="ignore",
                           help="This kind of file can't be shown in the browser.")
        return
    with st.expander(f"Original: {md(name)}", expanded=expanded, icon=":material/draft:"):
        if kind.startswith("image/"):
            st.image(doc.original)
        elif pages:
            with st.container(height=PREVIEW_HEIGHT, border=False):
                for n, picture in enumerate(pages, 1):
                    st.image(picture, width="stretch",
                             caption=f"Page {n} of {len(pages)}" if len(pages) > 1 else None)
        else:
            st.iframe(view.page_preview_url(doc.original.decode()), height=PREVIEW_HEIGHT)
            st.caption("As a visitor sees it. Scripts, links, and anything loaded from other sites are turned off.")


def show_ad(item: view.WorkItem, original_open: bool = False) -> None:
    """The uploaded file, then the ad's text with the words each result points at marked and numbered.

    The original starts open when asked (`original_open`), and always when the text was typed out
    from it by AI, since a person has to compare the two.
    """
    run = item.latest
    transcribed = item.asset is not None and item.asset.fidelity is Fidelity.TRANSCRIBED
    if transcribed:
        st.info("This text was typed out from an image by AI. Compare it with the original.", icon=":material/image:")
    show_original(item.doc, key=f"original-{item.id}", expanded=original_open or transcribed)
    if item.asset is None:
        st.text(item.doc.text if item.doc else "")
        return
    marks = _marks(run) if run else {}
    # Text typed out from an image keeps the picture's line wraps; they aren't the ad's own line breaks.
    line_break = " " if item.asset.fidelity is Fidelity.TRANSCRIBED else "  \n"
    with st.container(border=True, key=f"ad-{item.id}-{len(item.runs)}"):
        furniture: list[str] = []

        def flush() -> None:
            if furniture:
                st.caption(" · ".join(md(t) for t in furniture))
                furniture.clear()

        for section in item.asset.sections:
            if section.role in FURNITURE and section.id not in marks and len(section.text) <= 60:
                furniture.append(section.text)
                continue
            flush()
            if section.role in ROLE_LABELS:
                st.caption(ROLE_LABELS[section.role].upper())
            st.markdown(_highlight(section.text, marks.get(section.id, []), line_break))
        flush()
    used = {kind for section_marks in marks.values() for _, _, kind, _ in section_marks}
    if used:
        st.caption(" ".join(f":{COLOR[k]}-badge[{LEGEND[k]}]" for k in LEGEND if k in used))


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
            c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
            c1.selectbox(f"Type of paragraph {s.id}", list(SectionRole), index=list(SectionRole).index(s.role),
                         format_func=lambda r: r.value.replace("_", " ").capitalize(), key=f"{key}-{s.id}-role")
            c2.checkbox("Remove", key=f"{key}-{s.id}-remove")
        if st.button("Add a paragraph", icon=":material/add:", key=f"{key}-add"):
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


def show_results(item: view.WorkItem, *, mark: Mark | None, key: str, after_problems: Callable | None = None,
                 reply: str = "") -> None:
    """Results in plain language. `mark` (reviewers only) records dismiss / answered / add-to-message.
    `after_problems` draws something right after the problems (the "Fix it for me" button).
    `reply` is the submitter's latest reply, offered as the reason when a question is marked answered."""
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
    status, why = route(run)
    if problems:
        st.error(f"**{len(problems)} problem{'s' * (len(problems) != 1)} to fix**", icon=":material/error:")
    elif g.needs_evidence:
        st.warning("**No problems found, but there are questions to answer**", icon=":material/help:")
    elif status is Status.NEEDS_REVIEW:  # nothing failed, but it can't be approved in one click: say why
        st.warning("**Nothing failed a check, but a person should read this ad**\n\n"
                   + "\n".join(f"- {md(reason)}" for reason in run.needs_look or [why]), icon=":material/visibility:")
    else:
        st.success("**Nothing found on the checks that ran**", icon=":material/check_circle:")
    if problems or g.needs_evidence:
        for reason in run.needs_look:
            st.warning(reason, icon=":material/visibility:")
    if len(item.runs) > 1 and item.runs[-2].review:
        diff = view.changes(item.runs[-2].review, run.review)
        st.caption(f"Compared with the previous version: {len(diff.cleared)} fixed, "
                   f"{len(diff.still_open)} still open, {len(diff.new)} new.")

    number = numbers(run)
    also = view.also_noted(run.asset, run.review)
    for r in problems:
        _result_card(r, number, item, mark, key, also.get(view.result_key(r), []), reply)
    if after_problems:
        after_problems()
    if g.needs_evidence:
        with st.expander(f"Questions to answer ({len(g.needs_evidence)})", expanded=not problems,
                         icon=":material/help:"):
            for r in g.needs_evidence:
                _result_card(r, number, item, mark, key, [], reply)
    if g.flags:
        with st.expander(f"Possible issues, flagged by AI but not confirmed ({len(g.flags)})",
                         expanded=any(f.demoted for f in g.flags), icon=":material/auto_awesome:"):
            for f in g.flags:
                _flag_card(f, number, item, mark, key)
    _checked(run, g.no_issue)


def _decision_controls(row, key: str, item: view.WorkItem, mark: Mark | None, prefix: str, *,
                       opt_in: bool = False, question: bool = False, reply: str = "") -> None:
    """Reviewer controls, drawn into `row`. Submitters (mark=None) get none.

    A problem can be dismissed and a question marked answered, each with a reason.
    AI possible issues work the other way: they are left out unless added (`opt_in`).
    """
    if mark is None:
        return
    decision = item.decisions.get(key)
    if decision:
        if decision.status == "confirmed":
            label = "In your message"
        else:
            label = f"{'Answered' if question else 'Dismissed'}: {md(decision.reason)}" \
                + (" (kept from the previous version)" if decision.carried else "")
        row.caption(f":material/{'check' if decision.status == 'confirmed' or question else 'close'}: {label}")
        if row.button("Undo", key=f"{prefix}-undo-{key}", width="content"):
            mark(key, None)
            st.rerun()
        return
    if opt_in:
        if row.button("Add to my message", key=f"{prefix}-add-{key}", width="content"):
            mark(key, view.Decision(status="confirmed"))
            st.rerun()
        return
    with row.popover("Mark answered" if question else "Dismiss", width="content"):
        reason = st.text_input("What settles it? (e.g. where the proof is)" if question
                               else "Why is this not a problem?", value=reply if question else "",
                               key=f"{prefix}-reason-{key}")
        if st.button("Mark answered" if question else "Dismiss", key=f"{prefix}-dismiss-{key}",
                     disabled=not reason.strip()):
            mark(key, view.Decision(status="dismissed", reason=reason.strip()))
            st.rerun()


def _result_card(r, number: dict[str, int], item: view.WorkItem, mark: Mark | None, prefix: str, also: list,
                 reply: str) -> None:
    question = r.outcome is Outcome.NEEDS_EVIDENCE
    n = number[view.result_key(r)]
    asset, offer = item.latest.asset, view.offer_for(item.latest, reference())
    with st.container(border=True, key=f"card-{prefix}-{n}"):
        lead = f"{REQUEST_LABELS[r.request_type]}: " if question else ""
        source = " :violet-badge[:material/auto_awesome: Found by AI · evidence checked]" if r.tier == 2 else ""
        st.markdown(f":{COLOR['proof' if question else 'must']}-badge[{n}] "
                    f"**{md(lead + view.reader_text(r.message, asset, offer))}**{source}")
        if r.quote:
            st.markdown(f"> {md(r.quote)}")
        if r.suggestion:
            st.markdown(f":material/lightbulb: {md(view.reader_text(r.suggestion, asset, offer))}")
        row = st.container(horizontal=True, vertical_alignment="center")
        with row.popover("Why?", width="content"):
            rule = reference().policies.rule(r.rule_id)
            st.markdown(f"**Rule:** {md(rule.title)} ({r.rule_id})")
            cited = [s for s in rule.sources if s.url]
            if cited:
                st.markdown("**Source:** " + "; ".join(f"[{md(s.citation)}]({s.url})" for s in cited))
            if r.expected:
                st.markdown(f"**The offer says:** {md(view.fact_text(r.expected))}")
            if r.tier == 2:
                st.caption("Found by AI. The offer facts it cites were checked by the tool.")
            for f in also:
                st.markdown(f"**AI also noted:** {md(view.reader_text(f.problem, asset, offer))}")
                if mark is not None:
                    _decision_controls(st.container(horizontal=True), view.also_noted_key(f), item, mark, prefix,
                                       opt_in=True)
        _decision_controls(row, view.result_key(r), item, mark, prefix, question=question, reply=reply)


def _flag_card(f, number: dict[str, int], item: view.WorkItem, mark: Mark | None, prefix: str) -> None:
    n = number[view.flag_key(f)]
    asset, offer = item.latest.asset, view.offer_for(item.latest, reference())
    with st.container(border=True, key=f"card-{prefix}-{n}"):
        disputed = " :violet-badge[:material/balance: A rule passed this; the AI's evidence checks out]" \
            if f.demoted else ""
        st.markdown(f":{COLOR['look']}-badge[{n}] **{md(view.reader_text(f.problem, asset, offer))}**{disputed}")
        st.markdown(f"> {md(f.quote)}")
        if f.suggestion:
            st.markdown(f":material/lightbulb: {md(f.suggestion)}")
        row = st.container(horizontal=True, vertical_alignment="center")
        with row.popover("Why unconfirmed?", width="content"):
            st.markdown(md(" ".join(f.unverified)))
            for fact in f.facts:
                if fact.ok:
                    st.markdown(f"**The offer says:** {md(view.fact_text(f'{fact.path} = {fact.actual}'))}")
        _decision_controls(row, view.flag_key(f), item, mark, prefix, opt_in=True)


def _checked(run: ReviewRun, passed: list) -> None:
    cov = view.coverage(run, reference())
    offer = view.offer_for(run, reference())
    with st.expander("What was checked", icon=":material/fact_check:"):
        st.markdown(f"**Checked against:** {cov.offer or 'no offer (the version couldn’t be determined)'}"
                    + (f" ({md(offer.name)})" if offer else ""))
        if passed:
            st.markdown("**Passed**")
            for r in passed:
                st.markdown(f"- :material/check: {md(r.message)}")
        st.markdown(f"**AI read of the whole ad:** {md(cov.open_review)}")
        if cov.this_asset:
            st.markdown("**Limits for this ad**")
            for t in cov.this_asset:
                st.markdown(f"- {md(t)}")
        st.markdown("**Never checked by this tool**")
        for t in cov.never_checked:
            st.markdown(f"- {md(t.split(': ', 1)[0])}")


# -- rewrites -------------------------------------------------------------------------------------


def _diff_markdown(before: str, after: str) -> str:
    """The new paragraph with what changed marked: removed words struck through, new words tinted."""
    parts = []
    for op, text in view.word_diff(before, after):
        if op == "same":
            parts.append(md(text))
        elif op == "removed":
            parts.append(f":red[~~{md(text)}~~]")
        else:
            parts.append(f":green-background[{md(text)}]")
    return " ".join(parts)


def suggest_fix(item: view.WorkItem, key: str, *, action_label: str, on_use: Callable, primary: bool = False) -> None:
    """Draft a fix, re-reviewed before it's shown. `on_use(attempt)` decides what "use it" does."""
    run = item.latest
    if run is None or run.review is None or not targets(run, item.decisions):
        return
    draft = item.rewrite
    if draft is None:
        if st.button("Fix it for me", icon=":material/auto_fix_high:", key=f"{key}-draft",
                     type="primary" if primary else "secondary",
                     help="AI rewrites the paragraphs with problems using only offer facts. The draft is "
                          "checked like any ad, and only a draft that passes is shown."):
            with counted_use("Drafting a fix and checking it…"):
                item.rewrite = rewrite(run, item.decisions, llm(), reference())
            st.rerun()
        return
    with st.container(border=True, key=f"card-fix-{key}"):
        if draft.status == "passed":
            attempt = draft.passed
            st.markdown(":material/auto_fix_high: **Suggested fix** :green-badge[:material/check: Passed the same check as any ad]")
            for before in item.asset.sections:
                after = attempt.draft.section(before.id)
                if after is None:
                    st.markdown(f":red[~~{md(before.text)}~~] (removed)")
                elif after.text != before.text:
                    st.markdown(_diff_markdown(before.text, after.text))
            for f in attempt.run.review.advisory:
                st.caption(f"Possible issue (AI): “{f.quote}”: {f.problem}")
            row = st.container(horizontal=True)
            if row.button(action_label, type="primary", key=f"{key}-use", width="content"):
                on_use(attempt)
                st.rerun()
        else:
            st.warning("The AI couldn't produce a fix that passes the check. Suggested fixes per problem:")
            st.code(draft.template.split("\n", 1)[1], language=None, wrap_lines=True)
            row = st.container(horizontal=True)
        if row.button("Discard", key=f"{key}-discard", width="content"):
            item.rewrite = None
            st.rerun()
