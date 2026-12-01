"""What the review screen shows, as plain functions (tested without Streamlit).

streamlit_app.py only draws. Everything it decides lives here:
  - WorkItem: one ad in the reviewer's session, with its revisions and decisions
  - group(): results by tier, the order the screen shows them
  - also_noted(): AI points on the same words as a rule finding (never hidden)
  - revision_request(): one message for the submitter, honoring confirm/dismiss
  - changes(): what cleared, stayed open, or appeared since the last revision
  - coverage(): what was checked, what wasn't, and why: never "compliant"
"""

from __future__ import annotations

import base64
import io
import re
import threading
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal

import yaml

from clearpath.catalog import resolve_offer
from clearpath.checks import ReferenceData, Review
from clearpath.ingest import Document
from clearpath.judge import offer_sheet, overlaps
from clearpath.models import Asset, CheckResult, Completeness, Fidelity, Flag, Model, Offer, Outcome, SectionRole
from clearpath.pipeline import AssetDefaults, ReviewRun

# -- session state --------------------------------------------------------------------


class Decision(Model):
    status: Literal["confirmed", "dismissed"]
    reason: str = ""  # required to dismiss
    carried: bool = False  # made on an earlier version and kept because the words didn't change


@dataclass
class WorkItem:
    """One ad the reviewer is working on. Lives in session memory only."""

    id: str
    name: str
    defaults: AssetDefaults
    doc: Document | None = None  # what was uploaded or pasted (None for a pre-sectioned sample)
    asset: Asset | None = None  # the current sections + metadata; set by the first review
    runs: list[ReviewRun] = field(default_factory=list)  # one per revision
    decisions: dict[str, Decision] = field(default_factory=dict)  # by result key, for the latest revision
    rewrite: object | None = None  # a RewriteResult for the latest revision and decisions (clearpath.rewrite)

    @property
    def latest(self) -> ReviewRun | None:
        return self.runs[-1] if self.runs else None

    @property
    def status(self) -> str:
        run = self.latest
        if run is None:
            return "not reviewed"
        if not run.complete or run.review is None:
            return "incomplete"
        n = len(run.review.by_outcome(Outcome.FINDING))
        return f"{n} finding{'s' * (n != 1)}" if n else "no findings"


def first_review(item: WorkItem, llm, ref: ReferenceData, defaults: AssetDefaults | None = None) -> ReviewRun:
    """Review an item for the first time: a pre-sectioned asset as is, or a document (segmented first).

    `defaults` (offer, channel, completeness, date) replace the item's own; a
    spreadsheet row's columns were already merged into them when the item was
    created, so only its id and title are taken from the row here.
    """
    from clearpath.pipeline import review_asset, review_document  # avoids a cycle at import time

    if item.doc is None:
        asset = item.asset if defaults is None else Asset.model_validate(item.asset.model_dump() | defaults.model_dump())
        return review_asset(asset, llm, ref)
    doc = item.doc.model_copy(update={"overrides": {k: v for k, v in item.doc.overrides.items()
                                                    if k in ("asset_id", "title")}})
    return review_document(doc, defaults or item.defaults, llm, ref)


def add_revision(item: WorkItem, run: ReviewRun) -> None:
    """Make a review the item's latest revision.

    Drafts start fresh. So do decisions, with one exception: a dismissal is kept
    when the new version raises the same result on the same words, so a reviewer
    who settled a point (e.g. "proof is on file") isn't asked again every round.
    """
    item.runs.append(run)
    still_raised = {result_key(r) for r in run.review.results} if run.review else set()
    item.decisions = {key: d.model_copy(update={"carried": True}) for key, d in item.decisions.items()
                      if d.status == "dismissed" and key in still_raised}
    item.rewrite = None
    if run.asset is not None:
        item.asset = run.asset
        item.defaults = AssetDefaults(channel=run.asset.channel, completeness=run.asset.completeness,
                                      offer_id=run.asset.offer_id, campaign_date=run.asset.campaign_date)


def offer_named_in(file_name: str, offer_ids) -> str | None:
    """The offer a file says it is for: "09-loan-personal-page.html" names LOAN-PERSONAL.

    The name must contain exactly one offer id, as whole words. Nothing is guessed from the ad itself.
    """
    def words(text: str) -> str:
        return "-" + re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") + "-"

    named = sorted({offer for offer in offer_ids if words(offer) in words(file_name)})
    return named[0] if len(named) == 1 else None


def items_from_documents(docs: list[Document], defaults: AssetDefaults,
                         offer_ids=()) -> tuple[list[WorkItem], list[str]]:
    """One WorkItem per document, with what the document says about itself merged into the defaults:
    its spreadsheet columns, or an offer id in its file name (a column wins over the name)."""
    from clearpath.pipeline import document_defaults

    items, problems = [], []
    for doc in docs:
        named = offer_named_in(doc.name, offer_ids)
        if named and "offer_id" not in doc.overrides:
            doc = doc.model_copy(update={"overrides": doc.overrides | {"offer_id": named}})
        try:
            doc_defaults = document_defaults(doc, defaults)
        except ValueError as e:
            problems.append(str(e))
            doc_defaults = defaults
        slug = re.sub(r"[^a-z0-9]+", "-", doc.name.lower()).strip("-") or "ad"
        row_id = doc.overrides.get("asset_id")  # a spreadsheet row: name it by its own id
        name = doc.overrides.get("title") or (f"{row_id} ({doc.name})" if row_id else doc.name)
        items.append(WorkItem(id=slug, name=name, defaults=doc_defaults, doc=doc))
    return items, problems


def load_preset(path: Path) -> WorkItem:
    """A pre-sectioned ad (YAML), reviewed as-is with no segmentation. Used by tests and recorded scenarios."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    asset = Asset.model_validate({k: v for k, v in data.items() if k != "name"})
    defaults = AssetDefaults(channel=asset.channel, completeness=asset.completeness,
                             offer_id=asset.offer_id, campaign_date=asset.campaign_date)
    return WorkItem(id=asset.asset_id, name=data.get("name", asset.title), defaults=defaults, asset=asset)


# -- keys: what counts as "the same result" ------------------------------------------------


def result_key(r: CheckResult) -> str:
    """Identifies a result within one revision (for confirm/dismiss)."""
    return f"t{r.tier}|{r.rule_id}|{r.aspect}|{r.section_id}|{r.quote}"


def flag_key(f: Flag) -> str:
    return f"t3|{f.section_id}|{f.quote}"


def also_noted_key(f: Flag) -> str:
    return f"also|{f.section_id}|{f.quote}|{f.problem}"


def issue_key(r: CheckResult) -> tuple:
    """Identifies an issue ACROSS revisions. The quote is left out because the
    submitter edits it; the section id stays put when sections are edited."""
    return (r.tier, r.rule_id, r.aspect, r.section_id)


# -- grouping ----------------------------------------------------------------------------


class Groups(Model):
    rule_findings: list[CheckResult] = []  # tier 1
    ai_findings: list[CheckResult] = []  # tier 2: AI judgment, evidence verified
    needs_evidence: list[CheckResult] = []
    flags: list[Flag] = []  # tier 3: needs your judgment
    no_issue: list[CheckResult] = []


def group(review: Review) -> Groups:
    findings = review.by_outcome(Outcome.FINDING)
    return Groups(
        rule_findings=[r for r in findings if r.tier == 1],
        ai_findings=[r for r in findings if r.tier == 2],
        needs_evidence=review.by_outcome(Outcome.NEEDS_EVIDENCE),
        flags=list(review.advisory),
        no_issue=review.by_outcome(Outcome.NO_ISSUE),
    )


def also_noted(asset: Asset, review: Review) -> dict[str, list[Flag]]:
    """The AI's points on the same words as a rule finding, by that finding's key.

    The merge drops them as duplicates, since a rule already found a problem
    there. But the AI may have spotted a DIFFERENT problem on those words (e.g.
    an undisclosed transfer fee next to a missing follow-on APR), so the screen
    shows them under the finding instead of hiding them. Each point is shown
    once, under the first rule finding it overlaps.
    """
    findings = [r for r in review.results if r.tier == 1 and r.outcome is Outcome.FINDING]
    out: dict[str, list[Flag]] = {}
    for f in review.duplicates:
        first = next((r for r in findings if overlaps(asset, f, r)), None)
        if first is not None:
            out.setdefault(result_key(first), []).append(f)
    return out


# -- the revision request ------------------------------------------------------------------


def revision_request(review: Review, decisions: dict[str, Decision]) -> str:
    """One message for the submitter.

    Findings and evidence requests are included unless the reviewer dismissed
    them. AI flags and "also noted" points only if the reviewer confirmed them.
    """
    lines = []
    for r in review.results:
        if r.outcome is Outcome.NO_ISSUE or not r.suggestion:
            continue
        decision = decisions.get(result_key(r))
        if decision and decision.status == "dismissed":
            continue
        tag = "Required change" if r.outcome is Outcome.FINDING else "Information needed"
        lines.append((r.quote, tag, r.suggestion))
    added = [(f, flag_key(f)) for f in review.advisory] + [(f, also_noted_key(f)) for f in review.duplicates]
    for f, key in added:  # AI flags and "also noted" points: only if the reviewer confirmed them
        decision = decisions.get(key)
        if decision and decision.status == "confirmed":
            lines.append((f.quote, "Required change", f.suggestion or f"Revise: {f.problem}"))
    if not lines:
        return "No changes requested on the checks that ran."
    out = ["Please revise this asset before resubmitting:", ""]
    out += [f'{i}. {tag}{f" ({chr(34)}{quote}{chr(34)})" if quote else ""}: {text}'
            for i, (quote, tag, text) in enumerate(lines, 1)]
    return "\n".join(out)


# -- wording for readers ---------------------------------------------------------------------

_PART_OF_AD = {
    SectionRole.HEADLINE: "the headline", SectionRole.SUBHEAD: "the subhead", SectionRole.BODY: "another paragraph",
    SectionRole.CTA: "the button text", SectionRole.FOOTNOTE: "the footnote",
    SectionRole.DISCLOSURE_BLOCK: "the terms box", SectionRole.SUBJECT: "the subject line",
    SectionRole.PREHEADER: "the preview line", SectionRole.FOOTER: "the footer",
    SectionRole.TABLE_ROW: "a table row", SectionRole.SOCIAL_POST: "the post",
    SectionRole.OTHER: "another part of the ad",
}


def offer_for(run: ReviewRun, ref: ReferenceData) -> Offer | None:
    """The offer version this run was checked against, or None if it couldn't be determined."""
    if run.asset is None:
        return None
    offer = resolve_offer(ref.catalog, run.asset.offer_id, run.asset.campaign_date)
    return offer if isinstance(offer, Offer) else None


def reader_text(text: str, asset: Asset | None, offer: Offer | None) -> str:
    """A result's wording with internal names swapped for plain ones (display only).

    "CARD-MAIN v1" becomes "the ClearPath Everyday Card offer", and a paragraph id
    the AI mentioned ("the s10 headline") becomes the part of the ad it names.
    The stored result keeps its original wording: the rewrite step and the log use it.
    """
    text = re.sub(r" \(checked: [^)]*\)", "", text)  # which paragraphs were searched: a detail for the log
    if offer is not None:
        text = text.replace(offer.label, f"the {offer.name} offer")
        for path in sorted(offer_sheet(offer), key=len, reverse=True):  # "balance_transfer_fee_pct" -> words
            text = text.replace(path, _fact_name(path))
    for section in asset.sections if asset else []:
        if not re.fullmatch(r"[sp]\d+", section.id):  # only ids the tool generated; "headline" is a real word
            continue
        mention = rf"\b(?:the\s+)?(?:section\s+|paragraph\s+)?{section.id}"
        role = re.escape(section.role.value.replace("_", " "))
        text = re.sub(rf"{mention}\s+(?={role}\b)", "the ", text)  # "the s10 headline" -> "the headline"
        text = re.sub(rf"{mention}\b", _PART_OF_AD[section.role], text)  # "in s3" -> "in another paragraph"
    text = re.sub(r"(?<=[.!?] )the ", "The ", text)
    return text[:1].upper() + text[1:]


def _fact_name(path: str) -> str:
    """An offer-sheet line's name in words: "promos[intro-purchases].applies_to" -> "promos (intro-purchases) › applies to"."""
    path = re.sub(r"_(usd|pct)\b", "", path)
    return re.sub(r"\[([^\]]+)\]", r" (\1)", path).replace(".", " › ").replace("_", " ")


def fact_text(expected: str) -> str:
    """An offer fact for a reader: "application_fee_usd = 0" -> "Application fee: $0"."""
    out = []
    for part in expected.split("; "):
        if " = " not in part:
            out.append(part)
            continue
        path, value = part.split(" = ", 1)
        if re.fullmatch(r"[\d.,]+", value):
            value = f"${value}" if "_usd" in path else f"{value}%" if "_pct" in path else value
        name = _fact_name(path)
        out.append(f"{name[:1].upper() + name[1:]}: {value}")
    return "; ".join(out)


def word_diff(before: str, after: str) -> list[tuple[str, str]]:
    """What changed between two versions of a paragraph, word by word: (same | removed | added, words)."""
    a, b = before.split(), after.split()
    out: list[tuple[str, str]] = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(("same", " ".join(a[i1:i2])))
            continue
        if i2 > i1:
            out.append(("removed", " ".join(a[i1:i2])))
        if j2 > j1:
            out.append(("added", " ".join(b[j1:j2])))
    return out


# -- showing the uploaded file ----------------------------------------------------------------

MAX_PAGE_PREVIEW_BYTES = 1_000_000  # larger pages are offered as a download instead
_PDF_LOCK = threading.Lock()
# Put in front of an uploaded web page before it is shown. The page is someone else's code, so it
# may only draw itself: no scripts, nothing fetched from other sites, no forms, no working links.
# It is drawn at 60% size, so a page made for a wide screen fits beside the results.
_PAGE_GUARD = (
    '<!doctype html><meta charset="utf-8">'
    "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
    "img-src data:; font-src data:; form-action 'none'; base-uri 'none'\">"
    "<style>html { zoom: 0.6; } a, button, input, select, textarea, form { pointer-events: none !important; }</style>")


def file_name(doc: Document) -> str:
    """The file a document came from: "mail.eml / terms.docx" -> "terms.docx", "ads.xlsx row 3" -> "ads.xlsx"."""
    return re.sub(r" row \d+$", "", doc.name).rsplit(" / ", 1)[-1]


def pdf_page_images(data: bytes, width: int = 900) -> list[bytes]:
    """Each page of a PDF as a picture (JPEG), so it fits the column and looks the same in every browser."""
    import pypdfium2 as pdfium

    with _PDF_LOCK:  # PDFium must not be used from two threads at once
        pdf = pdfium.PdfDocument(data)
        try:
            pages = []
            for page in pdf:
                image = page.render(scale=width / page.get_width()).to_pil().convert("RGB")
                out = io.BytesIO()
                image.save(out, "JPEG", quality=85)
                pages.append(out.getvalue())
            return pages
        finally:
            pdf.close()


def page_preview_url(html: str) -> str:
    """A data: address that shows an uploaded web page as a visitor sees it, shut off from the app.

    Two guards: a data: address has an origin of its own, so the page can't reach the app around
    it; and the policy in front of it turns off scripts and anything loaded from elsewhere.
    """
    return "data:text/html;charset=utf-8;base64," + base64.b64encode((_PAGE_GUARD + html).encode()).decode()


# -- changes between revisions -------------------------------------------------------------


class Changes(Model):
    cleared: list[CheckResult] = []  # open last time, gone now
    still_open: list[CheckResult] = []
    new: list[CheckResult] = []


def changes(previous: Review | None, current: Review) -> Changes | None:
    if previous is None:
        return None

    def open_items(review: Review) -> dict[tuple, CheckResult]:
        return {issue_key(r): r for r in review.results if r.outcome is not Outcome.NO_ISSUE}

    before, after = open_items(previous), open_items(current)
    return Changes(
        cleared=[r for k, r in before.items() if k not in after],
        still_open=[r for k, r in after.items() if k in before],
        new=[r for k, r in after.items() if k not in before],
    )


# -- coverage --------------------------------------------------------------------------------


class RuleCoverage(Model):
    rule_id: str
    title: str
    findings: int = 0
    needs_evidence: int = 0
    no_issue: int = 0


class Coverage(Model):
    offer: str | None  # "CARD-MAIN v1", or None if it couldn't be resolved
    checked: list[RuleCoverage] = []  # rules that ran on at least one claim
    not_triggered: list[str] = []  # rules for this product with nothing to check in this ad
    open_review: str  # did the AI open review run?
    this_asset: list[str] = []  # limits specific to this ad
    never_checked: list[str] = []  # standing list from policies.yaml


def coverage(run: ReviewRun, ref: ReferenceData) -> Coverage:
    review, asset = run.review, run.asset
    offer = resolve_offer(ref.catalog, asset.offer_id, asset.campaign_date) if asset else None
    offer = offer if isinstance(offer, Offer) else None

    by_rule: dict[str, RuleCoverage] = {}
    for r in (review.results + review.superseded) if review else []:
        if r.tier != 1:
            continue
        rule = ref.policies.rule(r.rule_id)
        line = by_rule.setdefault(r.rule_id, RuleCoverage(rule_id=r.rule_id, title=rule.title))
        counts = {Outcome.FINDING: "findings", Outcome.NEEDS_EVIDENCE: "needs_evidence", Outcome.NO_ISSUE: "no_issue"}
        by_rule[r.rule_id] = line.model_copy(update={counts[r.outcome]: getattr(line, counts[r.outcome]) + 1})

    not_triggered = [
        f"{rule.rule_id}: {rule.title}" for rule in ref.policies.rules
        if offer and offer.product in rule.applies_to_products and not rule.judgment_only
        and rule.rule_id not in by_rule
    ]

    judgment = run.judgment
    if judgment is None:
        open_review = "Did not run."
    elif not judgment.complete:
        open_review = "Failed, so problems no rule describes were not looked for. The review is incomplete."
    else:
        verified = sum(r.tier == 2 for r in review.results) if review else 0
        flags = len(review.advisory) if review else 0
        open_review = (f"Ran: {verified} verified finding{'s' * (verified != 1)}, "
                       f"{flags} flag{'s' * (flags != 1)} for your judgment.")

    limits: list[str] = []
    if not run.complete:
        limits += [f"Incomplete: {p}" for p in run.problems]
    if review and review.needs_info:
        limits.append(f"The offer version couldn't be determined: {review.needs_info.message}")
    if asset and asset.fidelity is Fidelity.TRANSCRIBED:
        limits.append("The text was transcribed from an image by a model. Quotes were checked against the "
                      "transcription, not the original pixels: compare them with the original.")
    if asset and asset.completeness is Completeness.EXCERPT:
        limits.append("This is an excerpt, so a missing disclosure can't be proven missing.")
    if run.segmentation_fallback:
        limits.append("Paragraphs were split on blank lines (the model's grouping was invalid). "
                      "Check the paragraph roles before relying on placement results.")
    limits += run.needs_look
    limits += run.notes
    if judgment and judgment.dropped:
        limits.append(f"{len(judgment.dropped)} AI issue(s) were dropped because their quote isn't in the ad.")

    return Coverage(
        offer=offer.label if offer else None, checked=list(by_rule.values()), not_triggered=not_triggered,
        open_review=open_review, this_asset=limits,
        never_checked=[f"{n.area}: {n.why}" for n in ref.policies.not_checked],
    )
