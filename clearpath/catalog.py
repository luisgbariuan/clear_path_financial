"""Load the offer catalog and policy list, and pick the offer in effect.

The reviewer must compare an ad with the offer that was actually in effect on
the campaign date. If that can't be pinned to exactly one version, it returns
NeedsInfo explaining what the reviewer must supply, and never guesses.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from pathlib import Path

import yaml

from clearpath.models import Model, Offer, OfferCatalog, PolicyList

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
OFFERS_PATH = DATA_DIR / "offers.yaml"
POLICIES_PATH = DATA_DIR / "policies.yaml"


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_catalog(path: Path = OFFERS_PATH) -> OfferCatalog:
    return OfferCatalog.model_validate(_read_yaml(path))


def load_policies(path: Path = POLICIES_PATH) -> PolicyList:
    return PolicyList.model_validate(_read_yaml(path))


class NeedsInfoReason(StrEnum):
    UNKNOWN_OFFER = "unknown_offer"
    NO_VERSION_IN_EFFECT = "no_version_in_effect"
    AMBIGUOUS_VERSION = "ambiguous_version"


class NeedsInfo(Model):
    reason: NeedsInfoReason
    message: str  # what the reviewer needs to supply, in plain English
    candidate_versions: list[int] = []


def resolve_offer(
    catalog: OfferCatalog, offer_id: str, campaign_date: date
) -> Offer | NeedsInfo:
    """Return the single offer version in effect on `campaign_date`, or NeedsInfo."""
    versions = [o for o in catalog.offers if o.offer_id == offer_id]
    if not versions:
        return NeedsInfo(
            reason=NeedsInfoReason.UNKNOWN_OFFER,
            message=f"No offer {offer_id!r} in catalog {catalog.catalog_version}. "
            "Confirm which approved offer this campaign promotes.",
        )

    in_effect = [o for o in versions if o.in_effect_on(campaign_date)]
    if len(in_effect) == 1:
        return in_effect[0]

    if not in_effect:
        return NeedsInfo(
            reason=NeedsInfoReason.NO_VERSION_IN_EFFECT,
            message=f"No version of {offer_id} is in effect on {campaign_date}. "
            "Confirm the campaign date or the offer version.",
            candidate_versions=sorted(o.version for o in versions),
        )

    return NeedsInfo(
        reason=NeedsInfoReason.AMBIGUOUS_VERSION,
        message=f"{len(in_effect)} versions of {offer_id} are in effect on "
        f"{campaign_date}. Specify which version this campaign uses.",
        candidate_versions=sorted(o.version for o in in_effect),
    )
