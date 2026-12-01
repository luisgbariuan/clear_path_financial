"""The evaluation dataset: ads, their labels (kept apart), and the frozen holdout.

    data/eval/ads.yaml      the ads only (what the system under test sees)
    data/eval/labels.yaml   the reference labels (never shown to the system)
    data/eval/files/        each ad rendered in its delivery format
    data/eval/holdout.lock  a fingerprint of the holdout ads and labels

`validate()` checks the labels against the ads and the offer facts:
every quote is in its ad, every cited rule exists and covers the product, and
every cited offer fact holds the cited value on the offer in effect (or, for
"missing_fact", really isn't on the offer sheet). The tests run it, so a
label can't drift from the facts it relies on.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field

from clearpath.catalog import resolve_offer
from clearpath.checks import ReferenceData
from clearpath.judge import offer_sheet, same_value
from clearpath.models import Channel, Completeness, Model, Offer, Product

EVAL_DIR = Path(__file__).resolve().parent.parent / "data" / "eval"
# A second, harder dataset in the same format: long pages, near-miss figures, an offer
# change, and copy that tells the reviewer what to report. Kept apart so the main
# set's shape (12 families of 3) and its frozen holdout stay as they are.
HARD_DIR = EVAL_DIR / "hard"
Format = Literal["txt", "html", "docx", "pptx", "pdf", "pdf-scanned", "png", "eml", "xlsx-row"]
Split = Literal["dev", "holdout", "hard"]
Category = Literal["scope", "follow_on", "placement", "intro_label", "rate", "fee", "rewards", "eligibility",
                   "proceeds", "substantiation", "amount_term", "approval", "credit_check"]


class Family(Model):
    split: Split
    product: Product
    theme: str


class EvalAd(Model):
    id: str = Field(pattern=r"^f\d{2}-[a-c]$")
    family: str
    offer_id: str
    channel: Channel
    format: Format
    completeness: Completeness
    campaign_date: date
    text: str = Field(min_length=1)



class Label(Model):
    kind: Literal["problem", "question"]
    category: Category
    quote: str
    why: str
    # Other words a reviewer could fairly point at for the same issue (e.g. the
    # footnote itself, rather than the rate it should sit next to).
    alt_quotes: list[str] = []
    rule: str | None = None  # required in "expect"; optional in "also_ok"
    fact: str | None = None  # an offer-sheet line that contradicts the ad
    value: str | None = None  # what that line holds
    missing_fact: str | None = None  # the offer sheet has no such fact


class CleanClaim(Model):
    quote: str
    why: str


class AdLabels(Model):
    expect: list[Label] = []
    also_ok: list[Label] = []
    clean: list[CleanClaim] = []


class Dataset(Model):
    families: dict[str, Family]
    ads: list[EvalAd]
    labels: dict[str, AdLabels]

    def split(self, split: Split) -> list[EvalAd]:
        return [a for a in self.ads if self.families[a.family].split == split]

    def ad(self, ad_id: str) -> EvalAd:
        return next(a for a in self.ads if a.id == ad_id)

    def file_for(self, ad: EvalAd) -> str:
        """The file this ad is delivered in (spreadsheet rows share one sheet per split)."""
        if ad.format == "xlsx-row":
            return f"{self.families[ad.family].split}-rows.xlsx"
        if ad.format == "pdf-scanned":
            return f"{ad.id}-scanned.pdf"
        return f"{ad.id}.{ad.format}"


def load(eval_dir: Path = EVAL_DIR) -> Dataset:
    spec = yaml.safe_load((eval_dir / "ads.yaml").read_text(encoding="utf-8"))
    labels = yaml.safe_load((eval_dir / "labels.yaml").read_text(encoding="utf-8"))
    defaults = spec.get("defaults", {})
    return Dataset(families=spec["families"], ads=[defaults | ad for ad in spec["ads"]], labels=labels)


def validate(data: Dataset, ref: ReferenceData) -> list[str]:
    """Every way the labels disagree with the ads or the offer facts (empty = valid)."""
    errors: list[str] = []
    ids = [a.id for a in data.ads]
    if len(ids) != len(set(ids)):
        errors.append("duplicate ad ids")
    if missing := sorted(set(ids) - set(data.labels)):
        errors.append(f"ads without labels: {missing}")
    if extra := sorted(set(data.labels) - set(ids)):
        errors.append(f"labels without ads: {extra}")
    rules = {r.rule_id: r for r in ref.policies.rules}

    for ad in data.ads:
        family = data.families.get(ad.family)
        if family is None or not ad.id.startswith(ad.family):
            errors.append(f"{ad.id}: unknown or mismatched family {ad.family}")
            continue
        offer = resolve_offer(ref.catalog, ad.offer_id, ad.campaign_date)
        if not isinstance(offer, Offer):
            errors.append(f"{ad.id}: no offer in effect for {ad.offer_id} on {ad.campaign_date}")
            continue
        if offer.product is not family.product:
            errors.append(f"{ad.id}: offer {offer.label} is not a {family.product.value}")
        sheet = offer_sheet(offer)
        labels = data.labels.get(ad.id, AdLabels())
        for where, items in (("expect", labels.expect), ("also_ok", labels.also_ok), ("clean", labels.clean)):
            for item in items:
                for quote in [item.quote, *getattr(item, "alt_quotes", [])]:
                    if quote not in ad.text:
                        errors.append(f"{ad.id} {where}: quote not in the ad: {quote!r}")
        for label in labels.expect:
            errors += [f"{ad.id} expect {label.quote!r}: {e}" for e in _check_basis(label, offer, sheet, rules)]
        for label in labels.also_ok:
            if label.rule or label.fact:
                errors += [f"{ad.id} also_ok {label.quote!r}: {e}" for e in _check_basis(label, offer, sheet, rules)]
    return errors


def _check_basis(label: Label, offer: Offer, sheet: dict[str, str], rules: dict) -> list[str]:
    errors = []
    rule = rules.get(label.rule or "")
    if rule is None:
        errors.append(f"unknown rule {label.rule!r}")
    elif offer.product not in rule.applies_to_products:
        errors.append(f"{label.rule} doesn't cover {offer.product.value}")
    if label.fact:
        actual = sheet.get(label.fact)
        if actual is None:
            errors.append(f"no offer fact {label.fact!r} on {offer.label}")
        elif label.value is not None and not same_value(label.value, actual):
            errors.append(f"{label.fact} is {actual!r} on {offer.label}, not {label.value!r}")
    if label.missing_fact and any(p == label.missing_fact or p.startswith(label.missing_fact + ".")
                                  for p in sheet):
        errors.append(f"{label.missing_fact} IS on the offer sheet of {offer.label}")
    if label.kind == "problem" and label.missing_fact:
        errors.append("a missing fact can support a question, never a problem")
    return errors


# -- the frozen holdout ------------------------------------------------------------------------


def holdout_fingerprint(data: Dataset, split: Split = "holdout") -> str:
    """sha256 of one split's ads and their labels (the holdout by default), in a canonical form."""
    ads = sorted((a.model_dump(mode="json") for a in data.split(split)), key=lambda a: a["id"])
    # exclude_defaults: adding an optional field to the label schema doesn't change the fingerprint
    payload = {"ads": ads, "labels": {a["id"]: data.labels[a["id"]].model_dump(mode="json", exclude_defaults=True)
                                      for a in ads},
               "families": {k: v.model_dump(mode="json") for k, v in sorted(data.families.items())
                            if v.split == split}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
