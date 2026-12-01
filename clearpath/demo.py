"""Fill the queue with the sample ads at startup, so a demo never starts empty.

Reviews come from recordings (no live calls, no cost). Anything without a
recording simply arrives as an incomplete review, which routes to full review.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from clearpath.checks import ReferenceData
from clearpath.ingest import ingest
from clearpath.llm import LLM
from clearpath.pipeline import AssetDefaults
from clearpath.view import add_revision, first_review, items_from_documents, load_preset
from clearpath.workflow import Workflow

DEMO_SUBMITTER = "Demo marketer"
SAMPLE_AFFILIATE = "Sample affiliate partner"
SAMPLE_DEFAULTS = AssetDefaults(channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                                campaign_date=date(2026, 12, 1))


def seed(workflow: Workflow, llm: LLM, ref: ReferenceData, samples: Path, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    entries = [(load_preset(samples / "card-demo.yaml"), DEMO_SUBMITTER)]
    for file, submitter in (("campaign.eml", DEMO_SUBMITTER), ("ad.png", SAMPLE_AFFILIATE),
                            ("variations.xlsx", SAMPLE_AFFILIATE)):
        intake = ingest([(file, (samples / file).read_bytes())], llm)
        items, _ = items_from_documents(intake.documents, SAMPLE_DEFAULTS)
        entries += [(item, submitter) for item in items]
    for minutes_ago, (item, submitter) in zip(range(len(entries) * 7, 0, -7), entries):
        add_revision(item, first_review(item, llm, ref))
        workflow.submit(item, submitter, now=now - timedelta(minutes=minutes_ago))
