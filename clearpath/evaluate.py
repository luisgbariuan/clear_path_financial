"""Score the tool and the single-prompt baseline against the labeled dataset.

    python -m clearpath.evaluate                       # replay both splits offline; rewrite the reports
    python -m clearpath.evaluate --split dev --record  # record missing model answers (costs money)

Each ad is read from its file exactly as the app would, then reviewed by:
  rules     tier 1 only (rule findings and evidence requests)
  tool      what the reviewer sees: tier 1 plus verified AI findings (tier 2);
            AI possible issues (tier 3) are scored separately
  baseline  one AI prompt with the same inputs and no checks

A result is matched to a label when it points at the same words (spans in
the ad overlap) and has the same kind (problem or question). Each result
matches at most one label. Results that match nothing are counted strictly:
a problem raised on a claim labeled true is a false alarm, and anything else
unlabeled counts as a false alarm too. "also_ok" labels are neutral.

Results go to data/eval/results/<split>.json and <split>.md. Replays are
deterministic (recorded answers carry their recorded time and tokens), so
the committed reports can be reproduced exactly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter
from pathlib import Path

from clearpath import baseline as baseline_mod
from clearpath import extract, judge, rewrite, segment
from clearpath.baseline import baseline
from clearpath.catalog import resolve_offer
from clearpath.checks import ReferenceData, load_reference_data
from clearpath.dataset import EVAL_DIR, AdLabels, Dataset, EvalAd, holdout_fingerprint, load
from clearpath.ingest import TRANSCRIBE_SYSTEM, Document, ingest
from clearpath.llm import LLM, PRICES, STEPS, CallMeta, Mode
from clearpath.locate import normalize
from clearpath.models import ClaimType, Model, Offer, Outcome
from clearpath.pipeline import AssetDefaults, ReviewRun, review_document
from clearpath.rewrite import rewrite as draft_rewrite
from clearpath.workflow import Status, route

ROOT = Path(__file__).resolve().parent.parent
RESULTS = EVAL_DIR / "results"
# The configuration the holdout was first (and blindly) run with. That run is
# archived as results/holdout-frozen-<id>.{json,md} and is the headline result.
# A holdout report made with any other configuration is labeled as a rerun.
FROZEN = "c4318c0d4b6763d0"
SYSTEMS = ("rules", "tool", "baseline")


# -- what a system raised -------------------------------------------------------------------


class Raised(Model):
    kind: str  # problem | question | flag
    quote: str
    source: str  # tier1 | tier2 | tier3 | baseline
    note: str = ""


def raised_by_rules(run: ReviewRun) -> list[Raised]:
    if run.review is None:
        return []
    out = []
    for r in run.review.results + run.review.superseded:
        if r.tier == 1 and r.outcome is not Outcome.NO_ISSUE and r.quote:
            out.append(Raised(kind="problem" if r.outcome is Outcome.FINDING else "question", quote=r.quote,
                              source="tier1", note=f"{r.rule_id}/{r.aspect}: {r.message}"))
    return out


def raised_by_tool(run: ReviewRun) -> list[Raised]:
    if run.review is None:
        return []
    return [Raised(kind="problem" if r.outcome is Outcome.FINDING else "question", quote=r.quote,
                   source=f"tier{r.tier}", note=f"{r.rule_id}/{r.aspect}: {r.message}")
            for r in run.review.results if r.outcome is not Outcome.NO_ISSUE and r.quote]


def flags_of(run: ReviewRun) -> list[Raised]:
    if run.review is None:
        return []
    return [Raised(kind="flag", quote=f.quote, source="tier3", note=f.problem) for f in run.review.advisory]


# -- matching -----------------------------------------------------------------------------------


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+(?:[.,]\d+)*", normalize(text)[0]))


def _spans(quote: str, folded_text: str) -> list[tuple[int, int]]:
    """Every place the quote occurs in the (folded) ad text: phrases can repeat, e.g. subject and body."""
    q = normalize(quote)[0].strip()
    return [(m.start(), m.end()) for m in re.finditer(re.escape(q), folded_text)] if q else []


def overlap(a: str, b: str, text: str) -> float:
    """How much two quotes share, 0..1: the best span overlap in the ad, or shared words as a fallback
    (for text that differs slightly, e.g. a transcription)."""
    folded = normalize(text)[0]
    sa, sb = _spans(a, folded), _spans(b, folded)
    if sa and sb:
        return max(max(0, min(ea, eb) - max(xa, xb)) / min(ea - xa, eb - xb) for xa, ea in sa for xb, eb in sb)
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / min(len(wa), len(wb)) if wa and wb else 0.0


MATCH = 0.5  # share of the shorter quote that must overlap


class Score(Model):
    caught: list[str] = []  # expected labels matched with the right kind
    missed: list[str] = []
    wrong_kind: list[str] = []  # right words, problem vs question swapped
    false_alarms: list[str] = []  # a problem raised on a claim labeled true
    unlabeled: list[str] = []  # anything else raised that matches no label (strict: counted against)
    neutral: list[str] = []  # also_ok matches and duplicates of a caught label


def score(raised: list[Raised], labels: AdLabels, text: str) -> Score:
    s = Score()
    used: set[int] = set()
    def near(quote: str, label) -> float:  # the label's own words, or a fair alternative
        return max(overlap(quote, q, text) for q in [label.quote, *getattr(label, "alt_quotes", [])])

    for label in labels.expect:
        best, best_i = 0.0, None
        for i, r in enumerate(raised):
            if i not in used and r.kind == label.kind and (o := near(r.quote, label)) >= MATCH and o > best:
                best, best_i = o, i
        if best_i is not None:
            used.add(best_i)
            s.caught.append(f"{label.kind}: {label.quote}")
        elif any(r.kind != label.kind and near(r.quote, label) >= MATCH for r in raised):
            s.wrong_kind.append(f"{label.kind}: {label.quote}")
        else:
            s.missed.append(f"{label.kind}: {label.quote}")
    for i, r in enumerate(raised):
        if i in used:
            continue
        what = f"{r.kind} [{r.source}]: {r.quote} — {r.note}"
        on = lambda items: any(near(r.quote, x) >= MATCH for x in items)  # noqa: E731
        if on(labels.also_ok) or on(labels.expect):
            s.neutral.append(what)
        elif r.kind == "problem" and on(labels.clean):
            s.false_alarms.append(what)
        else:
            s.unlabeled.append(what)
    return s


# -- one ad ---------------------------------------------------------------------------------------


class AdResult(Model):
    ad: str
    family: str
    split: str
    format: str
    fidelity: str
    product: str
    expected: int
    clean_ad: bool  # nothing expected
    complete: bool
    route: str
    scores: dict[str, Score]
    flags: Score  # tier 3, scored on its own
    demoted_correct: int  # tier 3 flags demoted by a rule's "no issue" that match an expected label
    claims: int
    other_claims: int
    rewrite: str | None  # passed / fallback / None (nothing to fix)
    rewrite_attempts: int = 0
    seconds: dict[str, float]  # estimated wait per ad: tool, baseline
    cost: dict[str, float]  # USD per ad: tool (incl. any rewrite separately), baseline, rewrite


def _cost(calls: list[CallMeta]) -> float:
    total = 0.0
    for c in calls:
        price_in, price_out = PRICES.get(c.model.split("[")[0], PRICES["claude-opus-5-5"])
        total += (c.input_tokens * price_in + c.output_tokens * price_out) / 1_000_000
    return round(total, 4)


def _wait(calls: list[CallMeta]) -> float:
    """Extraction and the open review run in parallel; everything else in sequence."""
    by = Counter()
    for c in calls:
        by[c.step] += c.seconds
    return round(by["transcribe"] + by["segment"] + max(by["extract"] + by["repair"], by["judge"]), 2)


def evaluate_ad(ad: EvalAd, doc: Document, transcribe_calls: list[CallMeta], data: Dataset, ref: ReferenceData,
                llm: LLM) -> AdResult:
    defaults = AssetDefaults(channel=ad.channel, completeness=ad.completeness, offer_id=ad.offer_id,
                             campaign_date=ad.campaign_date)
    doc = doc.model_copy(update={"overrides": {"asset_id": ad.id}})  # metadata comes from the ad, as set at upload
    run = review_document(doc, defaults, llm, ref)
    offer = resolve_offer(ref.catalog, ad.offer_id, ad.campaign_date)
    base = baseline(doc.text, ad.channel.value, ad.completeness.value, offer if isinstance(offer, Offer) else None,
                    ref.policies, llm)
    labels = data.labels[ad.id]
    text = doc.text
    base_raised = [Raised(kind=i.kind, quote=i.quote, source="baseline", note=i.explanation) for i in base.issues]
    scores = {"rules": score(raised_by_rules(run), labels, text), "tool": score(raised_by_tool(run), labels, text),
              "baseline": score(base_raised, labels, text)}
    flag_score = score([r.model_copy(update={"kind": "problem"}) for r in flags_of(run)], labels, text)
    demoted = 0
    if run.review:
        for f in run.review.advisory:
            if f.unverified and f.unverified[0].startswith("A rule check") and any(
                    overlap(f.quote, lb.quote, text) >= MATCH for lb in labels.expect):
                demoted += 1

    rewrite_status, attempts, rewrite_cost = None, 0, 0.0
    if run.review and run.review.by_outcome(Outcome.FINDING):
        before = len(_recorded_calls(llm))
        result = draft_rewrite(run, {}, llm, ref)
        rewrite_status, attempts = result.status, len(result.attempts)
        rewrite_cost = _cost(_recorded_calls(llm)[before:])
    claims = run.extraction.claims if run.extraction else []
    return AdResult(
        ad=ad.id, family=ad.family, split=data.families[ad.family].split, format=ad.format,
        fidelity=doc.fidelity.value, product=data.families[ad.family].product.value,
        expected=len(labels.expect), clean_ad=not labels.expect, complete=run.complete and base.complete,
        route=route(run)[0].value, scores=scores, flags=flag_score, demoted_correct=demoted,
        claims=len(claims), other_claims=sum(c.claim_type is ClaimType.OTHER for c in claims),
        rewrite=rewrite_status, rewrite_attempts=attempts,
        seconds={"tool": _wait(transcribe_calls + run.calls), "baseline": round(sum(c.seconds for c in base.calls), 2)},
        cost={"tool": _cost(transcribe_calls + run.calls), "baseline": _cost(base.calls), "rewrite": rewrite_cost},
    )


def _recorded_calls(llm: LLM) -> list[CallMeta]:
    return getattr(llm, "log", [])


class _LoggingLLM(LLM):
    """Keeps every call's metadata, so rewrite costs can be totaled."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.log: list[CallMeta] = []

    def call(self, step, system, user, output_model):
        output, meta = super().call(step, system, user, output_model)
        self.log.append(meta)
        return output, meta


# -- a whole split -------------------------------------------------------------------------------


def fingerprint() -> str:
    """What the results depend on: prompts, models, effort, and the rule and offer data versions."""
    ref = load_reference_data()
    parts = [extract.SYSTEM, extract.REPAIR_SYSTEM, judge.SYSTEM, segment.SYSTEM, rewrite.SYSTEM,
             baseline_mod.SYSTEM, TRANSCRIBE_SYSTEM,
             json.dumps({k: [v.model, v.effort] for k, v in sorted(STEPS.items())}),
             ref.policies.policy_version, ref.catalog.catalog_version, ref.field_map.map_version,
             (ROOT / "data" / "policies.yaml").read_text(encoding="utf-8"),
             (ROOT / "data" / "offers.yaml").read_text(encoding="utf-8"),
             (ROOT / "data" / "claim_fields.yaml").read_text(encoding="utf-8")]
    return hashlib.sha256("\n\x00\n".join(parts).encode()).hexdigest()[:16]


def evaluate(split: str, mode: Mode = Mode.REPLAY, recordings: Path = ROOT / "recordings") -> dict:
    data, ref = load(), load_reference_data()
    llm = _LoggingLLM(mode=mode, recordings=recordings)
    files: dict[str, tuple[list[Document], list[CallMeta]]] = {}
    results = []
    for ad in data.split(split):
        name = data.file_for(ad)
        if name not in files:
            path = EVAL_DIR / "files" / name
            intake = ingest([(name, path.read_bytes())], llm)
            files[name] = (intake.documents, intake.calls)
        docs, calls = files[name]
        doc = next(d for d in docs if d.overrides.get("asset_id", ad.id) == ad.id)
        transcribe = calls if doc.fidelity.value == "transcribed" else []
        results.append(evaluate_ad(ad, doc, transcribe, data, ref, llm))
    return {"split": split, "fingerprint": fingerprint(),
            "holdout_lock": holdout_fingerprint(data), "ads": [r.model_dump(mode="json") for r in results]}


# -- the report -------------------------------------------------------------------------------------


def summarize(report: dict) -> dict:
    ads = [AdResult.model_validate(a) for a in report["ads"]]
    expected = Counter(lb.kind for a in ads for lb in load().labels[a.ad].expect)
    out = {"ads": len(ads), "expected_problems": expected["problem"], "expected_questions": expected["question"],
           "clean_ads": sum(a.clean_ad for a in ads), "complete": sum(a.complete for a in ads)}
    for name in SYSTEMS:
        sc = [a.scores[name] for a in ads]
        caught = Counter(c.split(":")[0] for s in sc for c in s.caught)
        n_caught = sum(len(s.caught) for s in sc)
        fa = sum(len(s.false_alarms) for s in sc)
        unl = sum(len(s.unlabeled) for s in sc)
        out[name] = {
            "problems_caught": caught["problem"], "questions_caught": caught["question"],
            "missed": sum(len(s.missed) for s in sc), "wrong_kind": sum(len(s.wrong_kind) for s in sc),
            "false_alarms_on_true_claims": fa, "unlabeled_extras": unl,
            "precision": round(n_caught / (n_caught + fa + unl), 3) if n_caught + fa + unl else None,
            "clean_ads_with_nothing_raised": sum(1 for a, s in zip(ads, sc) if a.clean_ad and not (
                s.false_alarms or s.unlabeled or s.neutral)),
        }
    out["tool"]["clean_ads_ready_to_approve"] = sum(a.clean_ad and a.route == Status.FAST_LANE.value for a in ads)
    out["tool"]["ads_with_problems_sent_to_ready_to_approve"] = sum(
        (not a.clean_ad) and a.route == Status.FAST_LANE.value for a in ads)
    out["flags"] = {"raised": sum(len(a.flags.caught) + len(a.flags.neutral) + len(a.flags.false_alarms)
                                  + len(a.flags.unlabeled) for a in ads),
                    "pointing_at_a_labeled_issue": sum(len(a.flags.caught) + len(a.flags.neutral) for a in ads),
                    "on_true_claims": sum(len(a.flags.false_alarms) for a in ads)}
    out["demoted_correct_catches"] = sum(a.demoted_correct for a in ads)
    out["by_fidelity"] = {
        fid: {"ads": len(group), "problems_expected": sum(a.expected for a in group),
              "caught_by_tool": sum(len(a.scores["tool"].caught) for a in group)}
        for fid in ("exact", "transcribed") if (group := [a for a in ads if a.fidelity == fid])}
    rewrites = Counter((a.rewrite, a.rewrite_attempts) for a in ads if a.rewrite)
    out["rewrites"] = {"tried": sum(rewrites.values()), "passed_first_try": rewrites[("passed", 1)],
                       "passed_after_retry": rewrites[("passed", 2)], "fell_back": rewrites[("fallback", 2)]}
    out["other_claim_share"] = round(sum(a.other_claims for a in ads) / max(1, sum(a.claims for a in ads)), 3)
    for name in ("tool", "baseline"):
        out[name]["median_seconds"] = round(statistics.median(a.seconds[name] for a in ads), 1)
        out[name]["cost_per_ad"] = round(statistics.mean(a.cost[name] for a in ads), 4)
    out["rewrite_cost_per_rewrite"] = round(statistics.mean(a.cost["rewrite"] for a in ads if a.rewrite), 4) \
        if out["rewrites"]["tried"] else None
    return out


def markdown(report: dict) -> str:
    s = summarize(report)
    r, t, b = s["rules"], s["tool"], s["baseline"]
    pct = lambda v: "—" if v is None else f"{v:.0%}"  # noqa: E731
    lines = [
        f"# Evaluation: {report['split']} split",
        "",
        f"{s['ads']} ads ({s['clean_ads']} with nothing to find) · {s['expected_problems']} required problems · "
        f"{s['expected_questions']} required questions · config `{report['fingerprint']}` · "
        f"holdout lock `{report['holdout_lock'][:12]}`",
        "",
        "Generated by `python -m clearpath.evaluate` from recorded model answers; rerunning it reproduces this file.",
        "",
        *([f"> **Rerun after fixes found on the holdout: not an unseen test.** The blind result is "
           f"`holdout-frozen-{FROZEN[:8]}.md` (config `{FROZEN}`).", ""]
          if report["split"] == "holdout" and report["fingerprint"] != FROZEN else []),
        "## Tool vs. a single prompt",
        "",
        "| | Rules only | **Tool** (rules + verified AI) | Single prompt |",
        "|---|---|---|---|",
        f"| Problems caught (of {s['expected_problems']}) | {r['problems_caught']} | **{t['problems_caught']}** | "
        f"{b['problems_caught']} |",
        f"| Questions caught (of {s['expected_questions']}) | {r['questions_caught']} | **{t['questions_caught']}** | "
        f"{b['questions_caught']} |",
        f"| Right words, wrong severity | {r['wrong_kind']} | {t['wrong_kind']} | {b['wrong_kind']} |",
        f"| False alarms on true claims | {r['false_alarms_on_true_claims']} | **{t['false_alarms_on_true_claims']}** | "
        f"{b['false_alarms_on_true_claims']} |",
        f"| Other unlabeled results (counted as false alarms) | {r['unlabeled_extras']} | {t['unlabeled_extras']} | "
        f"{b['unlabeled_extras']} |",
        f"| Precision (catches ÷ everything counted) | {pct(r['precision'])} | **{pct(t['precision'])}** | "
        f"{pct(b['precision'])} |",
        f"| Ads with nothing to find that came out clean (of {s['clean_ads']}) | "
        f"{r['clean_ads_with_nothing_raised']} | **{t['clean_ads_with_nothing_raised']}** | "
        f"{b['clean_ads_with_nothing_raised']} |",
        f"| Median wait per ad | — | {t['median_seconds']} s | {b['median_seconds']} s |",
        f"| Model cost per ad | — | ${t['cost_per_ad']:.3f} | ${b['cost_per_ad']:.3f} |",
        "",
        "## The tool in the workflow",
        "",
        f"- Ads with nothing to find that arrived **ready to approve**: {t['clean_ads_ready_to_approve']} of "
        f"{s['clean_ads']}.",
        f"- Ads with a required problem that arrived ready to approve (missed entirely): "
        f"**{t['ads_with_problems_sent_to_ready_to_approve']}**.",
        f"- AI possible issues (tier 3): {s['flags']['raised']} raised, {s['flags']['pointing_at_a_labeled_issue']} "
        f"pointing at a labeled issue, {s['flags']['on_true_claims']} on true claims.",
        f"- Correct AI catches demoted to a possible issue because a rule found no issue on the same words: "
        f"{s['demoted_correct_catches']}.",
        f"- Claims the AI couldn't type (`other`): {pct(s['other_claim_share'])} of all claims.",
        f"- Reviews complete: {s['complete']} of {s['ads']}.",
        "",
        "**Rewrites** (ads where the tool found a problem): "
        f"{s['rewrites']['tried']} tried · {s['rewrites']['passed_first_try']} passed on the first try · "
        f"{s['rewrites']['passed_after_retry']} after a retry · {s['rewrites']['fell_back']} fell back to the template"
        + (f" · ${s['rewrite_cost_per_rewrite']:.3f} per rewrite." if s["rewrite_cost_per_rewrite"] else "."),
        "",
        "**By how the text was read:** " + "; ".join(
            f"{fid}: {v['caught_by_tool']} of {v['problems_expected']} required items caught on {v['ads']} ads"
            for fid, v in s["by_fidelity"].items()) + ".",
        "",
        "## Per ad",
        "",
        "| Ad | Format | Expected | Tool: caught / missed / false alarms | Single prompt: caught / missed / false alarms |",
        "|---|---|---|---|---|",
    ]
    for a in (AdResult.model_validate(x) for x in report["ads"]):
        cell = lambda sc: f"{len(sc.caught)} / {len(sc.missed) + len(sc.wrong_kind)} / "\
                          f"{len(sc.false_alarms) + len(sc.unlabeled)}"  # noqa: E731
        lines.append(f"| {a.ad} | {a.format} | {a.expected} | {cell(a.scores['tool'])} | {cell(a.scores['baseline'])} |")
    lines += ["", "## Every miss and false alarm", ""]
    for a in (AdResult.model_validate(x) for x in report["ads"]):
        for name in ("tool", "baseline"):
            sc = a.scores[name]
            items = [f"missed {m}" for m in sc.missed] + [f"wrong severity {m}" for m in sc.wrong_kind] + \
                    [f"false alarm on a true claim: {m}" for m in sc.false_alarms] + \
                    [f"unlabeled: {m}" for m in sc.unlabeled]
            for item in items:
                lines.append(f"- **{a.ad}** ({name}) {item}")
    return "\n".join(lines) + "\n"


def write(report: dict, results: Path = RESULTS) -> None:
    results.mkdir(parents=True, exist_ok=True)
    split = report["split"]
    (results / f"{split}.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (results / f"{split}.md").write_text(markdown(report), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--split", choices=["dev", "holdout", "all"], default="all")
    parser.add_argument("--record", action="store_true", help="call the API for answers not yet recorded")
    parser.add_argument("--allow-holdout", action="store_true",
                        help="required to record the holdout: it is run once, after the configuration is frozen")
    args = parser.parse_args()
    splits = ["dev", "holdout"] if args.split == "all" else [args.split]
    for split in splits:
        if split == "holdout" and args.record and not args.allow_holdout:
            parser.error("recording the holdout needs --allow-holdout (it is run once, after freezing; see R-007)")
        if split == "holdout" and not args.record and not (RESULTS / "holdout.json").exists():  # never rerun blind
            print("holdout: not run yet (skipped)")
            continue
        report = evaluate(split, Mode.RECORD if args.record else Mode.REPLAY)
        write(report)
        s = summarize(report)
        print(f"{split}: tool caught {s['tool']['problems_caught']}/{s['expected_problems']} problems and "
              f"{s['tool']['questions_caught']}/{s['expected_questions']} questions, precision "
              f"{s['tool']['precision']}; single prompt {s['baseline']['problems_caught']}/"
              f"{s['expected_problems']} and {s['baseline']['questions_caught']}/{s['expected_questions']}, "
              f"precision {s['baseline']['precision']}")


if __name__ == "__main__":
    main()
