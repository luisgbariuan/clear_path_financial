"""Stage 5a: the review screen's logic (no Streamlit)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from clearpath import view
from clearpath.checks import load_reference_data, review
from clearpath.judge import JudgmentResult
from clearpath.models import Asset, Claim, Flag, Outcome
from clearpath.pipeline import ReviewRun

REF = load_reference_data()
SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def _asset(text, date_=date(2026, 12, 1), **kw):
    return Asset(asset_id="a", title="t", channel="affiliate", completeness=kw.pop("completeness", "complete"),
                 offer_id="CARD-MAIN", campaign_date=date_,
                 sections=[{"id": "headline", "role": "headline", "text": text}], **kw)


PROMO_BT = dict(claim_id="c1", claim_type="promo_apr", description="0% on moved debt",
                quote="pay 0% intro APR for 12 months", section_id="headline", applies_to=["balance_transfers"],
                scope_quote="Move your existing card debt", value={"min": 0, "max": 0, "unit": "percent"},
                duration={"min": 12, "max": 12, "unit": "months"})
ORIGINAL = "Move your existing card debt to ClearPath and pay 0% intro APR for 12 months."
FLAG = Flag(tier=3, quote="Move your existing card debt", section_id="headline", match="exact",
            problem="Implies transfers get 0%.", unverified=["No offer fact was cited."])


def _run(asset, claims, flags=(), **kw):
    rv = review(asset, [Claim(**c) for c in claims], REF).model_copy(update={"advisory": list(flags)})
    return ReviewRun(asset=asset, review=rv, complete=kw.pop("complete", True),
                     judgment=JudgmentResult(), **kw)


def test_groups_follow_the_screen_order():
    g = view.group(_run(_asset(ORIGINAL), [PROMO_BT], [FLAG]).review)
    assert {r.aspect for r in g.rule_findings} == {"scope", "follow_on_terms"}
    assert g.flags == [FLAG] and not g.ai_findings and g.no_issue


def test_revision_request_honors_dismissals_and_confirmed_flags():
    rv = _run(_asset(ORIGINAL), [PROMO_BT], [FLAG]).review
    scope = next(r for r in rv.results if r.aspect == "scope")
    text = view.revision_request(rv, {})
    assert text.count("Required change") == 2 and "Implies transfers" not in text  # flags are opt-in
    text = view.revision_request(rv, {
        view.result_key(scope): view.Decision(status="dismissed", reason="approved exception"),
        view.flag_key(FLAG): view.Decision(status="confirmed"),
    })
    assert "Implies transfers get 0%" in text and text.count("Required change") == 2
    assert scope.suggestion not in text


def test_changes_between_revisions_follow_the_card_demo_sequence():
    r1 = _run(_asset(ORIGINAL), [PROMO_BT]).review
    edited = "Pay 0% intro APR on new purchases for 12 months."
    purchases = PROMO_BT | {"quote": edited.rstrip("."), "applies_to": ["purchases"], "scope_quote": "on new purchases"}
    r2 = _run(_asset(edited), [purchases]).review
    diff = view.changes(r1, r2)
    assert [r.aspect for r in diff.cleared] == ["scope"]
    assert [r.aspect for r in diff.still_open] == ["follow_on_terms"] and not diff.new
    assert view.changes(None, r2) is None


def test_coverage_lists_what_ran_what_didnt_and_what_never_is():
    cov = view.coverage(_run(_asset(ORIGINAL), [PROMO_BT]), REF)
    assert cov.offer == "CARD-MAIN v1"
    ran = {c.rule_id: c for c in cov.checked}
    assert ran["REG-ACTUAL-TERMS"].findings == 1 and ran["REG-PROMO-DISCLOSURE"].findings == 1
    assert any(t.startswith("CP-APPROVAL-LANGUAGE") for t in cov.not_triggered)
    assert not any("REG-DECEPTION" in t for t in cov.not_triggered)  # judgment-only: not a tier 1 rule
    assert any(n.startswith("Visual prominence") for n in cov.never_checked)
    assert cov.open_review.startswith("Ran:") and cov.this_asset == []


@pytest.mark.parametrize(("change", "expected"), [
    ({"fidelity": "transcribed"}, "transcribed from an image"),
    ({"completeness": "excerpt"}, "excerpt"),
])
def test_coverage_names_this_asset_s_limits(change, expected):
    cov = view.coverage(_run(_asset(ORIGINAL, **change), [PROMO_BT]), REF)
    assert any(expected in line for line in cov.this_asset)


def test_coverage_of_an_incomplete_review_says_so():
    run = _run(_asset(ORIGINAL), [PROMO_BT], complete=False, problems=["The AI open review failed: timeout"])
    run = run.model_copy(update={"judgment": JudgmentResult(complete=False)})
    cov = view.coverage(run, REF)
    assert cov.open_review.startswith("Failed") and "Incomplete: The AI open review failed: timeout" in cov.this_asset


def test_coverage_when_the_offer_version_is_unknown():
    run = _run(_asset(ORIGINAL, date_=date(2025, 6, 1)), [PROMO_BT])
    cov = view.coverage(run, REF)
    assert cov.offer is None and any("couldn't be determined" in line for line in cov.this_asset)


def test_preset_loads_the_card_demo_pre_sectioned():
    item = view.load_preset(SAMPLES / "card-demo.yaml")
    assert item.asset.sections[0].text == ORIGINAL and item.defaults.channel.value == "affiliate"
    assert item.status == "not reviewed" and item.doc is None


FEE = Flag(tier=2, quote="pay 0% intro APR", section_id="headline", match="exact",
           problem="\"Pay 0%\" suggests transfers are free; there's a 3% fee.",
           suggestion="0% intro APR for 12 months on balance transfers (3% balance transfer fee applies).")


def test_ai_points_on_a_rule_finding_s_words_are_shown_not_hidden():
    run = _run(_asset(ORIGINAL), [PROMO_BT])
    rv = run.review.model_copy(update={"duplicates": [FEE]})
    # the fee point overlaps the follow-on finding's words ("pay 0% intro APR for 12 months"),
    # not the scope finding's; it is shown once, under that finding
    follow_on = next(r for r in rv.results if r.aspect == "follow_on_terms")
    assert view.also_noted(run.asset, rv) == {view.result_key(follow_on): [FEE]}


def test_also_noted_points_join_the_request_only_when_added():
    rv = _run(_asset(ORIGINAL), [PROMO_BT]).review.model_copy(update={"duplicates": [FEE]})
    assert "3% balance transfer fee" not in view.revision_request(rv, {})
    added = {view.also_noted_key(FEE): view.Decision(status="confirmed")}
    assert "3% balance transfer fee applies" in view.revision_request(rv, added)


# -- wording for readers ------------------------------------------------------------------------


def test_internal_names_are_swapped_for_plain_ones_on_screen_only():
    offer = next(o for o in REF.catalog.offers if o.label == "CARD-MAIN v1")
    asset = _asset(ORIGINAL).model_copy(update={"sections": [
        _asset(ORIGINAL).sections[0].model_copy(update={"id": "s10"})]})
    said = ("The ad promises 2% cash back, repeated in the s10 headline, but CARD-MAIN v1 has none "
            "(checked: s10). Remove it to match the offer (balance_transfer_apr.min, balance_transfer_fee_pct).")
    assert view.reader_text(said, asset, offer) == (
        "The ad promises 2% cash back, repeated in the headline, but the ClearPath Everyday Card offer has none. "
        "Remove it to match the offer (balance transfer apr › min, balance transfer fee).")
    assert view.fact_text("application_fee_usd = 0; promos[intro-purchases].applies_to = purchases") == \
        "Application fee: $0; Promos (intro-purchases) › applies to: purchases"


def test_a_suggested_fix_shows_what_changed_word_by_word():
    assert view.word_diff("Move your debt and pay 0% for 12 months.", "Pay 0% on purchases for 12 months.") == [
        ("removed", "Move your debt and pay"), ("added", "Pay"), ("same", "0%"), ("added", "on purchases"),
        ("same", "for 12 months.")]


def test_an_uploaded_web_page_is_shown_shut_off_from_the_app():
    """The page is someone else's code: it gets its own origin (a data: address) and a policy in
    front of everything it says, so scripts, remote content, forms, and links are off."""
    import base64

    page = "<html><head><script>parent.document.title = 'x'</script></head><body><p>0% APR</p></body></html>"
    url = view.page_preview_url(page)
    assert url.startswith("data:text/html;charset=utf-8;base64,")
    shown = base64.b64decode(url.split(",", 1)[1]).decode()
    policy, rest = shown.split(page)[0], shown[len(shown.split(page)[0]):]
    assert rest == page  # the page itself is unchanged, and nothing of it comes before the policy
    assert "Content-Security-Policy" in policy and "default-src 'none'" in policy and "script-src" not in policy
    assert "form-action 'none'" in policy and "pointer-events: none" in policy


def test_the_uploaded_file_is_named_without_its_row_or_its_email():
    from clearpath.ingest import Document
    from clearpath.models import Fidelity

    def name(n):
        return view.file_name(Document(name=n, format="x", fidelity=Fidelity.EXACT, text="t"))

    assert name("offer.pdf") == "offer.pdf"
    assert name("tracker.xlsx row 12") == "tracker.xlsx"
    assert name("mail.eml / key-terms.docx") == "key-terms.docx"


def test_a_pdf_is_drawn_one_picture_per_page():
    import io

    from PIL import Image

    pack = Path(__file__).resolve().parent.parent / "demo-uploads"
    pages = view.pdf_page_images((pack / "04-card-brochure.pdf").read_bytes(), width=600)
    assert len(pages) == 2
    first = Image.open(io.BytesIO(pages[0]))
    assert first.format == "JPEG" and abs(first.width - 600) <= 1 and first.height > first.width  # a portrait page
    with pytest.raises(Exception):  # not a PDF: the caller falls back to a download
        view.pdf_page_images(b"not a pdf")


def test_a_file_name_can_say_which_offer_the_ad_is_for():
    offers = ["CARD-MAIN", "LOAN-PERSONAL", "MORTGAGE-PREQUAL"]
    assert view.offer_named_in("09-loan-personal-landing-page.html", offers) == "LOAN-PERSONAL"
    assert view.offer_named_in("Q1 Mortgage Prequal flyer.pdf", offers) == "MORTGAGE-PREQUAL"
    assert view.offer_named_in("mail.eml / LOAN_PERSONAL terms.docx", offers) == "LOAN-PERSONAL"
    assert view.offer_named_in("01-card-landing-page.html", offers) is None  # "card" alone is not an offer id
    assert view.offer_named_in("postcard-main-street.pdf", offers) is None  # whole words only
    assert view.offer_named_in("card-main-vs-loan-personal.pdf", offers) is None  # two offers: don't pick one


def test_a_spreadsheet_column_wins_over_the_file_name():
    from clearpath.ingest import Document
    from clearpath.models import Fidelity
    from clearpath.pipeline import FORM_DEFAULTS

    def doc(**overrides):
        return Document(name="loan-personal-tracker.xlsx row 2", format="xlsx", fidelity=Fidelity.EXACT, text="t",
                        overrides=overrides)

    offers = ["CARD-MAIN", "LOAN-PERSONAL"]
    [named], _ = view.items_from_documents([doc()], FORM_DEFAULTS, offers)
    [column], _ = view.items_from_documents([doc(offer_id="CARD-MAIN")], FORM_DEFAULTS, offers)
    assert named.defaults.offer_id == "LOAN-PERSONAL" and column.defaults.offer_id == "CARD-MAIN"

