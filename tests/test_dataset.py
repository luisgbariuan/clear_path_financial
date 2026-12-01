"""Stage 7: the evaluation dataset. Labels agree with the ads and the offer facts,
the dataset has the agreed shape, the holdout is frozen, and every rendered file
still carries the labeled words."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from clearpath.checks import load_reference_data
from clearpath.dataset import EVAL_DIR, Label, holdout_fingerprint, load, validate
from clearpath.ingest import ingest
from tests.test_reading import FakeLLM

DATA = load()
REF = load_reference_data()


def test_labels_agree_with_the_ads_and_the_offer_facts():
    assert validate(DATA, REF) == []


@pytest.mark.parametrize(("ad_id", "change", "error"), [
    ("f06-a", {"value": "6.49"}, "apr.min is '7.99'"),
    ("f06-a", {"quote": "Rates from 5.99% APR."}, "quote not in the ad"),
    ("f06-a", {"rule": "REG-MORTGAGE-APPROVAL"}, "doesn't cover personal_loan"),
    ("f06-a", {"fact": "apr.floor"}, "no offer fact 'apr.floor'"),
    ("f09-a", {"missing_fact": "amount_usd"}, "amount_usd IS on the offer sheet"),
    ("f09-a", {"kind": "problem"}, "a missing fact can support a question, never a problem"),
    ("f05-a", {"value": "Any time"}, "promos[intro-balance-transfers].eligibility is"),
])
def test_validation_catches_labels_that_disagree_with_the_facts(ad_id, change, error):
    labels = DATA.labels[ad_id]
    broken = labels.model_copy(update={"expect": [Label.model_validate(labels.expect[0].model_dump() | change)]})
    data = DATA.model_copy(update={"labels": DATA.labels | {ad_id: broken}})
    assert any(error in e for e in validate(data, REF)), validate(data, REF)


def test_twelve_families_of_three_split_by_family():
    by_family = Counter(a.family for a in DATA.ads)
    assert len(by_family) == 12 and set(by_family.values()) == {3}
    for family, ads in ((f, [a for a in DATA.ads if a.family == f]) for f in by_family):
        assert sorted(a.id[-1] for a in ads) == ["a", "b", "c"]
        assert any(DATA.labels[a.id].expect for a in ads), f"{family} has nothing to find"
        assert any(not DATA.labels[a.id].expect for a in ads), f"{family} has no clean ad"
    splits = Counter(f.split for f in DATA.families.values())
    assert splits == {"dev": 8, "holdout": 4}
    assert {f.product for f in DATA.families.values() if f.split == "holdout"} == \
        {"credit_card", "personal_loan", "mortgage_prequal"}


def test_coverage_of_channels_formats_and_label_kinds():
    formats = {a.format for a in DATA.ads}
    assert {"pdf", "pdf-scanned", "png", "xlsx-row", "eml", "docx", "pptx", "html", "txt"} <= formats
    for split in ("dev", "holdout"):
        assert {"png", "xlsx-row"} <= {a.format for a in DATA.split(split)}, split
    assert len({a.channel for a in DATA.ads}) >= 5
    kinds = Counter(label.kind for labels in DATA.labels.values() for label in labels.expect)
    assert kinds["problem"] >= 15 and kinds["question"] >= 4


def test_the_holdout_is_frozen():
    """Changing a holdout ad or label fails here. Only change it on purpose, before
    any holdout run, and record why; then refresh data/eval/holdout.lock."""
    assert holdout_fingerprint(DATA) == (EVAL_DIR / "holdout.lock").read_text().strip()


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


EXACT = [a for a in DATA.ads if a.format not in ("png", "pdf-scanned")]


@pytest.mark.parametrize("ad", EXACT, ids=lambda a: f"{a.id}-{a.format}")
def test_rendered_files_carry_the_labeled_words(ad):
    """Read each file back the way the app does; every labeled quote must survive."""
    path = EVAL_DIR / "files" / DATA.file_for(ad)
    intake = ingest([(path.name, path.read_bytes())], FakeLLM())  # exact formats never call the model
    assert not intake.problems, intake.problems
    docs = [d for d in intake.documents if d.overrides.get("asset_id", ad.id) == ad.id]
    text = _norm(docs[0].text)
    labels = DATA.labels[ad.id]
    for quote in [x.quote for x in labels.expect + labels.also_ok + labels.clean]:
        assert _norm(quote) in text, (quote, text)
    if ad.format == "xlsx-row":
        assert docs[0].overrides["offer_id"] == ad.offer_id and docs[0].overrides["channel"] == ad.channel.value


# -- the hard set -----------------------------------------------------------------------------------


def test_the_hard_set_labels_agree_with_its_ads_and_the_offer_facts_and_it_is_frozen():
    """The hard set was run once. Changing an ad or label afterwards fails here."""
    from clearpath.dataset import HARD_DIR
    hard = load(HARD_DIR)
    assert validate(hard, REF) == []
    assert {f.split for f in hard.families.values()} == {"hard"} and len(hard.ads) == 16
    assert holdout_fingerprint(hard, "hard") == (HARD_DIR / "hard.lock").read_text().strip()
    for ad in hard.ads:  # every rendered file still carries its labeled words
        doc = ingest([(hard.file_for(ad), (HARD_DIR / "files" / hard.file_for(ad)).read_bytes())], FakeLLM()).documents[0]
        for label in [*hard.labels[ad.id].expect, *hard.labels[ad.id].clean]:
            assert _norm(label.quote) in _norm(doc.text), (ad.id, label.quote)
