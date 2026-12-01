"""The reviewer timing study (D-010): build the by-hand packet, and score the results.

    python scripts/timing_study.py packet    # writes docs/timing/by-hand-packet.md
    python scripts/timing_study.py score docs/timing/results.csv

Two matched sets of 6 dev ads (one ad per family in each set). Set A is
reviewed with the tool first; set B by hand second, so any learning favors the
by-hand set (a conservative comparison). The measure is reviewer minutes per
correctly reviewed ad: an ad is correct when the decision matches the labels
(any expected problem or question -> "changes"; nothing expected -> "approve").
"""

from __future__ import annotations

import csv
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clearpath.catalog import resolve_offer  # noqa: E402
from clearpath.checks import load_reference_data  # noqa: E402
from clearpath.dataset import load  # noqa: E402
from clearpath.judge import offer_sheet  # noqa: E402

SET_A_WITH_TOOL = ["f01-a", "f02-c", "f04-c", "f06-b", "f08-a", "f11-b"]
SET_B_BY_HAND = ["f01-c", "f02-a", "f04-a", "f06-c", "f08-b", "f11-c"]
PACKET = ROOT / "docs" / "timing" / "by-hand-packet.md"


def packet() -> None:
    data, ref = load(), load_reference_data()
    lines = ["# By-hand review packet (set B)", "",
             "Review each ad the way the team does today: read it against the offer facts and the rules below, "
             "note every problem or question, and decide **approve** or **changes**. Time each ad from first "
             "read to decision. Don't use the tool for this set.", ""]
    offers = {}
    for ad_id in SET_B_BY_HAND:
        ad = data.ad(ad_id)
        offer = resolve_offer(ref.catalog, ad.offer_id, ad.campaign_date)
        offers[offer.label] = offer
        lines += [f"## Ad {ad_id}", "",
                  f"Offer **{offer.label}** · channel {ad.channel.value.replace('_', ' ')} · "
                  f"campaign date {ad.campaign_date} · delivered as {ad.format}", "", "```", ad.text, "```", ""]
    lines += ["# Offer facts", ""]
    for label, offer in offers.items():
        lines += [f"## {label} ({offer.name})", "", "| Fact | Value |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in offer_sheet(offer).items()]
        lines.append("")
    lines += ["# Rules", ""]
    for rule in ref.policies.rules:
        lines.append(f"- **{rule.rule_id}: {rule.title}.** {' '.join(rule.required_evidence.split())}")
    PACKET.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {PACKET}")


def score(results: Path) -> None:
    data = load()
    rows = list(csv.DictReader(results.open(encoding="utf-8")))
    for name, ads in (("A: with the tool", SET_A_WITH_TOOL), ("B: by hand", SET_B_BY_HAND)):
        mine = [r for r in rows if r["ad"] in ads and r["minutes"].strip()]
        if not mine:
            print(f"Set {name}: no results yet")
            continue
        minutes = [float(r["minutes"]) for r in mine]
        right = [r for r in mine if (r["decision"].strip().lower() == "changes") == bool(data.labels[r["ad"]].expect)]
        per_correct = sum(minutes) / len(right) if right else float("inf")
        print(f"Set {name}: {len(mine)} ads · median {statistics.median(minutes):.1f} min · "
              f"{len(right)}/{len(mine)} decisions correct · {per_correct:.1f} min per correctly reviewed ad")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "packet":
        packet()
    elif len(sys.argv) == 3 and sys.argv[1] == "score":
        score(Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
