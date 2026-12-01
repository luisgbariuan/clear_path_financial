"""The team workflow that replaces Excel and email: queue, decisions, audit log.

    submit ──► automatic review ──► route ──► FAST LANE ─────► Approve ──► APPROVED
                                       └────► NEEDS REVIEW ──► Approve ──► APPROVED
                                                         └───► Request changes ──► CHANGES REQUESTED
    CHANGES REQUESTED ──► submitter revises ──► resubmit ──► automatic review ──► route ...

Routing (the fast lane) only sorts the queue. A person still approves every
ad: the fast lane holds complete reviews where the rules and the AI both found
nothing, so approving them takes one click instead of a full read.

Everything a person does to a submitted ad is an append-only Event, with the
offer, policy, and model versions in force, so a decision can be traced to
the rules it was made under. Pre-checks (before submitting) aren't logged.

State lives in memory and resets when the app restarts (a demo choice; a
real deployment would use a database).
"""

from __future__ import annotations

import csv
import hashlib
import io
import statistics
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from clearpath.checks import ReferenceData
from clearpath.llm import STEPS
from clearpath.models import Completeness, Fidelity, Model, Outcome
from clearpath.pipeline import ReviewRun
from clearpath.view import Decision, WorkItem, also_noted_key, flag_key, result_key


class Status(StrEnum):
    FAST_LANE = "fast_lane"
    NEEDS_REVIEW = "needs_review"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"


STATUS_LABELS = {
    Status.FAST_LANE: "Ready to approve",
    Status.NEEDS_REVIEW: "Needs a full review",
    Status.CHANGES_REQUESTED: "Sent back for changes",
    Status.APPROVED: "Approved",
}
# The same statuses in the submitter's words: "ready to approve" is the reviewer's view.
SUBMITTER_LABELS = {
    Status.FAST_LANE: "With compliance · nothing flagged",
    Status.NEEDS_REVIEW: "With compliance · in review",
    Status.CHANGES_REQUESTED: "Changes requested",
    Status.APPROVED: "Approved",
}
Role = Literal["submitter", "reviewer", "system"]


class WorkflowError(ValueError):
    """An action the workflow doesn't allow (shown to the user as is)."""


def route(run: ReviewRun) -> tuple[Status, str]:
    """Where a freshly reviewed revision goes, and why."""
    if not run.complete or run.review is None:
        return Status.NEEDS_REVIEW, "The automatic review is incomplete."
    if run.review.needs_info:
        return Status.NEEDS_REVIEW, "The offer version couldn't be determined."
    if run.asset.fidelity is Fidelity.TRANSCRIBED:
        return Status.NEEDS_REVIEW, "The text was transcribed from an image."
    if run.segmentation_fallback:
        return Status.NEEDS_REVIEW, "The paragraphs were split automatically and need checking."
    if run.asset.completeness is Completeness.EXCERPT:
        return Status.NEEDS_REVIEW, "Only an excerpt was supplied."
    findings = len(run.review.by_outcome(Outcome.FINDING))
    evidence = len(run.review.by_outcome(Outcome.NEEDS_EVIDENCE))
    if findings or evidence:
        return Status.NEEDS_REVIEW, f"{_n(findings, 'problem')} to fix, {_n(evidence, 'question')} to answer."
    if run.needs_look:  # an unread figure, hidden page text, or an ad that names another product
        return Status.NEEDS_REVIEW, run.needs_look[0]
    if any(f.demoted for f in run.review.advisory):
        # The AI's evidence checked out, but a rule passed the same words on the same
        # fact. Two independent checks disagree, so a person reads the ad (D-040).
        return Status.NEEDS_REVIEW, "A rule passed wording that the AI disputes with offer facts that check out."
    if run.review.advisory:
        # One click is for ads where the rules AND the AI found nothing (D-046). An
        # unconfirmed AI issue may be minor, or it may be copy telling the reviewer
        # what to report; either way a person opens it.
        return Status.NEEDS_REVIEW, f"{_n(len(run.review.advisory), 'possible issue')} flagged by AI."
    return Status.FAST_LANE, "Nothing found on the checks."


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'s' * (count != 1)}"


class Event(Model):
    at: datetime
    actor: str
    role: Role
    asset_id: str
    ad: str
    revision: int
    action: str  # submitted, routed, confirmed, dismissed, undone, approved, changes_requested, resubmitted
    note: str = ""
    status: Status | None = None  # the status after this event
    findings: int = 0
    evidence_requests: int = 0
    ai_flags: int = 0
    content_sha256: str = ""  # fingerprint of this revision's text: what exactly was decided on
    ad_text: str = ""  # the text itself, on submissions and approvals
    offer: str = ""
    policy_version: str = ""
    catalog_version: str = ""
    models: str = ""


@dataclass
class Submission:
    id: str
    item: WorkItem
    submitter: str
    status: Status
    route_reason: str
    submitted_at: datetime
    updated_at: datetime
    request_note: str = ""  # the latest change request, shown to the submitter
    reply_note: str = ""  # the submitter's reply, sent with a resubmission
    fix_note: str = ""  # checked wording the reviewer added to the change request
    submitted_revisions: list[int] = field(default_factory=list)  # which revisions were sent for review

    @property
    def revision(self) -> int:
        return len(self.item.runs)

    def open_counts(self) -> tuple[int, int, int]:
        """(findings not dismissed, evidence requests not dismissed, AI flags) on the latest revision."""
        run = self.item.latest
        if run is None or run.review is None:
            return 0, 0, 0
        def kept(outcome):
            return sum(1 for r in run.review.by_outcome(outcome)
                       if (d := self.item.decisions.get(result_key(r))) is None or d.status != "dismissed")
        return kept(Outcome.FINDING), kept(Outcome.NEEDS_EVIDENCE), len(run.review.advisory)


class Stats(Model):
    counts: dict[Status, int]
    decided: int  # approvals and change requests so far
    median_minutes_to_decision: float | None  # submission (or resubmission) to the reviewer's decision
    revisions_per_approved: float | None  # how many submitted revisions an approved ad took
    fast_lane_share: float | None  # share of routings that went to the fast lane


class Workflow:
    """The shared queue. One per app; every method is safe to call from any session."""

    def __init__(self, ref: ReferenceData):
        self.ref = ref
        self.submissions: dict[str, Submission] = {}
        self.events: list[Event] = []
        self.lock = threading.RLock()

    # -- submitting -----------------------------------------------------------------------

    def submit(self, item: WorkItem, submitter: str, now: datetime | None = None) -> Submission:
        if item.latest is None:
            raise WorkflowError("Check the ad before submitting it.")
        now = now or _now()
        with self.lock:
            sub_id, n = item.id, 2
            while sub_id in self.submissions:
                sub_id, n = f"{item.id}-{n}", n + 1
            item.id = sub_id
            status, reason = route(item.latest)
            sub = Submission(id=sub_id, item=item, submitter=submitter, status=status, route_reason=reason,
                             submitted_at=now, updated_at=now, submitted_revisions=[len(item.runs)])
            self.submissions[sub_id] = sub
            self._log(sub, submitter, "submitter", "submitted", now=now)
            self._log(sub, "system", "system", "routed", note=reason, now=now)
            return sub

    def resubmit(self, sub: Submission, submitter: str, note: str = "", now: datetime | None = None) -> None:
        """Send a revised ad back. `note` is the submitter's reply to compliance (e.g. where the proof is)."""
        now = now or _now()
        with self.lock:
            if sub.status is not Status.CHANGES_REQUESTED:
                raise WorkflowError("Only an ad with changes requested can be resubmitted.")
            if sub.revision in sub.submitted_revisions:
                raise WorkflowError("Check your revised ad before resubmitting it.")
            sub.status, sub.route_reason = route(sub.item.latest)
            sub.submitted_revisions.append(sub.revision)
            sub.updated_at, sub.reply_note = now, note.strip()
            self._log(sub, submitter, "submitter", "resubmitted", note=note.strip(), now=now)
            self._log(sub, "system", "system", "routed", note=sub.route_reason, now=now)

    # -- reviewing ------------------------------------------------------------------------

    def mark(self, sub: Submission, reviewer: str, key: str, decision: Decision | None) -> None:
        """Confirm, dismiss, or undo one result (logged)."""
        with self.lock:
            self._require_open(sub)
            what = describe(sub, key)
            if decision is None:
                sub.item.decisions.pop(key, None)
                action, note = "undone", what
            else:
                sub.item.decisions[key] = decision
                action, note = decision.status, f"{what}: {decision.reason}" if decision.reason else what
            sub.item.rewrite = None
            self._log(sub, reviewer, "reviewer", action, note=note)

    def approve(self, sub: Submission, reviewer: str, note: str = "", now: datetime | None = None) -> None:
        with self.lock:
            self._require_open(sub)
            findings, evidence, _ = sub.open_counts()
            if (findings or evidence) and not note.strip():
                raise WorkflowError("This ad still has open items. Dismiss them, or give a reason for approving anyway.")
            sub.status, sub.updated_at = Status.APPROVED, now or _now()
            self._log(sub, reviewer, "reviewer", "approved", note=note.strip(), now=sub.updated_at)

    def request_changes(self, sub: Submission, reviewer: str, note: str, now: datetime | None = None) -> None:
        with self.lock:
            self._require_open(sub)
            if not note.strip():
                raise WorkflowError("Tell the submitter what to change.")
            sub.status, sub.updated_at, sub.request_note = Status.CHANGES_REQUESTED, now or _now(), note.strip()
            sub.reply_note = sub.fix_note = ""  # they belonged to the round that just ended
            self._log(sub, reviewer, "reviewer", "changes_requested", note=note.strip(), now=sub.updated_at)

    def _require_open(self, sub: Submission) -> None:
        if sub.status not in (Status.FAST_LANE, Status.NEEDS_REVIEW):
            raise WorkflowError(f"This ad is {STATUS_LABELS[sub.status].lower()}; "
                                "there's nothing to decide right now.")

    # -- reading ----------------------------------------------------------------------------

    def by_status(self, status: Status) -> list[Submission]:
        return sorted((s for s in self.submissions.values() if s.status is status), key=lambda s: s.updated_at)

    def for_submitter(self, name: str) -> list[Submission]:
        return sorted((s for s in self.submissions.values() if s.submitter == name),
                      key=lambda s: s.updated_at, reverse=True)

    def history(self, sub: Submission) -> list[Event]:
        return [e for e in self.events if e.asset_id == sub.id]

    def stats(self) -> Stats:
        counts = {status: sum(s.status is status for s in self.submissions.values()) for status in Status}
        waits, routed, fast = [], 0, 0
        last_sent: dict[str, datetime] = {}
        for e in self.events:
            if e.action in ("submitted", "resubmitted"):
                last_sent[e.asset_id] = e.at
            elif e.action in ("approved", "changes_requested") and e.asset_id in last_sent:
                waits.append((e.at - last_sent.pop(e.asset_id)).total_seconds() / 60)
            elif e.action == "routed":
                routed += 1
                fast += e.status is Status.FAST_LANE
        approved = [s for s in self.submissions.values() if s.status is Status.APPROVED]
        return Stats(
            counts=counts, decided=len(waits),
            median_minutes_to_decision=round(statistics.median(waits), 1) if waits else None,
            revisions_per_approved=round(statistics.mean(len(s.submitted_revisions) for s in approved), 2)
            if approved else None,
            fast_lane_share=round(fast / routed, 2) if routed else None,
        )

    def csv(self) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(Event.model_fields))
        writer.writeheader()
        for e in self.events:
            writer.writerow(e.model_dump(mode="json"))
        return buf.getvalue()

    # -- the log ---------------------------------------------------------------------------------

    def _log(self, sub: Submission, actor: str, role: Role, action: str, note: str = "",
             now: datetime | None = None) -> None:
        run = sub.item.latest
        review = run.review if run else None
        findings, evidence, flags = sub.open_counts()
        text = ad_text(sub.item)
        self.events.append(Event(
            at=now or _now(), actor=actor, role=role, asset_id=sub.id, ad=sub.item.name, revision=sub.revision,
            action=action, note=note, status=sub.status, findings=findings, evidence_requests=evidence,
            ai_flags=flags, content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest() if text else "",
            ad_text=text if action in ("submitted", "resubmitted", "approved") else "",
            offer=(review.offer_label or "") if review else "",
            policy_version=self.ref.policies.policy_version, catalog_version=self.ref.catalog.catalog_version,
            models=models_in_use(),
        ))


def ad_text(item: WorkItem) -> str:
    """The current revision's text, one paragraph per block."""
    return "\n\n".join(s.text for s in item.asset.sections) if item.asset else ""


def describe(sub: Submission, key: str) -> str:
    """A result key in words, for the log: the rule and the words it is about."""
    review = sub.item.latest.review if sub.item.latest else None
    if review is not None:
        for r in review.results:
            if result_key(r) == key:
                return f'{r.rule_id} ({r.aspect.replace("_", " ")}) on "{r.quote}"'
        for f in review.advisory:
            if flag_key(f) == key:
                return f'AI possible issue on "{f.quote}"'
        for f in review.duplicates:
            if also_noted_key(f) == key:
                return f'AI note on "{f.quote}"'
    return key


def models_in_use() -> str:
    return "; ".join(f"{step}={cfg.model}/{cfg.effort}" for step, cfg in STEPS.items())


def _now() -> datetime:
    return datetime.now(UTC)
