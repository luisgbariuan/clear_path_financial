"""Stage 4: file ingestion. Offline; the model is faked where a file needs transcribing."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

import clearpath.ingest as ingest_mod
from clearpath.checks import load_reference_data
from clearpath.ingest import html_to_text, ingest
from clearpath.llm import LLMError
from clearpath.models import Fidelity
from clearpath.pipeline import AssetDefaults, review_document
from tests.test_reading import FakeLLM

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
HEADLINE = "Move your existing card debt to ClearPath"
BODY = "Pay 0% intro APR on new purchases for 12 months.* No annual fee."
FOOTNOTE = "*After the intro period, a 19.99%–27.99% variable purchase APR applies."
TRANSCRIBED = {"text": f"{HEADLINE}\n\n{BODY}\n\nApply now\n\n{FOOTNOTE}",
               "visual_notes": ["The footnote is in small, low-contrast text at the bottom."]}


def _sample(name: str) -> tuple[str, bytes]:
    return name, (SAMPLES / name).read_bytes()


def _one(name: str, data: bytes | None = None, llm=None):
    result = ingest([(name, data) if data is not None else _sample(name)], llm or FakeLLM())
    return result


# -- exact formats ------------------------------------------------------------------


@pytest.mark.parametrize("name", ["ad.txt", "ad.md", "ad.html", "ad.docx", "ad.pptx", "ad.pdf"])
def test_exact_formats_keep_the_ads_words(name):
    result = _one(name)
    assert not result.problems
    [doc] = result.documents
    assert doc.fidelity is Fidelity.EXACT and doc.format == name.split(".")[1]
    for words in (HEADLINE, BODY, FOOTNOTE):
        assert words in doc.text


@pytest.mark.parametrize("name", ["ad.txt", "ad.html", "ad.docx", "ad.pptx"])
def test_paragraphs_are_separated_by_blank_lines(name):
    """Segmentation treats a blank line as a hard paragraph break, so keep them."""
    text = _one(name).documents[0].text
    assert f"{HEADLINE}\n\n" in text and f"\n\n{FOOTNOTE}" in text


def test_html_drops_scripts_styles_and_head_and_keeps_inline_tags_in_their_paragraph():
    text = html_to_text("<html><head><title>T</title><style>p{}</style></head><body><script>x=1</script>"
                        "<p>Pay <strong>0% intro APR</strong> for 12 months.<br>Then 19.99%.</p>"
                        "<table><tr><td>Rate</td><td>0%</td></tr></table><p>A &amp; B</p></body></html>")
    assert text == "Pay 0% intro APR for 12 months.\nThen 19.99%.\n\nRate | 0%\n\nA & B"


def test_email_is_an_ad_and_each_attachment_is_its_own_ad():
    result = _one("campaign.eml")
    assert not result.problems
    email, attachment = result.documents
    assert email.text.startswith("Subject: Your 0% intro APR is waiting\n\nPay 0% intro APR")
    assert "Earn 2% cash back" in email.text
    assert attachment.name == "campaign.eml / landing-page-copy.docx" and attachment.format == "docx"
    assert HEADLINE in attachment.text


def test_spreadsheet_rows_become_ads_with_their_own_metadata():
    result = _one("variations.xlsx")
    assert not result.problems and len(result.documents) == 10
    first, last = result.documents[0], result.documents[-1]
    assert first.name == "variations.xlsx row 2"
    assert first.overrides == {"asset_id": "aff-01", "channel": "affiliate", "offer_id": "CARD-MAIN",
                               "campaign_date": "2026-12-01"}
    assert last.overrides["campaign_date"] == "2027-02-01" and "on transfers" in last.text
    assert {d.overrides["offer_id"] for d in result.documents} == {"CARD-MAIN", "LOAN-PERSONAL", "MORTGAGE-PREQUAL"}


def test_csv_headers_are_matched_loosely_and_blank_rows_skipped():
    data = "Ad Copy,Offer\r\n\"Line one\nline two\",loan-personal\r\n,,\r\nSecond ad,\r\n".encode()
    docs = _one("sheet.csv", data).documents
    assert [d.text for d in docs] == ["Line one\nline two", "Second ad"]
    assert docs[0].overrides == {"offer_id": "loan-personal"} and docs[1].overrides == {}


def test_sheet_without_a_copy_column_is_refused():
    result = _one("sheet.csv", b"headline,offer\r\nHi,CARD-MAIN\r\n")
    assert not result.documents and "no copy column" in result.problems[0]


# -- transcribed formats ---------------------------------------------------------------


def test_image_is_transcribed_and_labeled():
    llm = FakeLLM(transcribe=[TRANSCRIBED])
    [doc] = _one("ad.png", llm=llm).documents
    assert doc.fidelity is Fidelity.TRANSCRIBED and doc.media_type == "image/png"
    assert doc.original == (SAMPLES / "ad.png").read_bytes()  # kept to show next to the transcription
    assert doc.visual_notes and llm.calls == ["transcribe"]


def test_scanned_pdf_pages_are_transcribed_and_text_pages_are_not():
    llm = FakeLLM(transcribe=[TRANSCRIBED])
    [scanned] = _one("ad-scanned.pdf", llm=llm).documents
    assert scanned.fidelity is Fidelity.TRANSCRIBED and scanned.transcribed_pages == [1]
    [text_pdf] = _one("ad.pdf", llm=FakeLLM()).documents  # no transcribe answer queued: none needed
    assert text_pdf.fidelity is Fidelity.EXACT and text_pdf.transcribed_pages == []


def test_failed_transcription_is_reported_not_reviewed():
    result = _one("ad.png", llm=FakeLLM(transcribe=[LLMError("timeout")]))
    assert not result.documents and "couldn't be transcribed" in result.problems[0]


def test_transcription_limit_per_upload(monkeypatch):
    monkeypatch.setattr(ingest_mod, "MAX_TRANSCRIPTIONS", 1)
    png = _sample("ad.png")[1]
    result = ingest([("a.png", png), ("b.png", png)], FakeLLM(transcribe=[TRANSCRIBED, TRANSCRIBED]))
    assert [d.name for d in result.documents] == ["a.png"]
    assert "limit of 1 images or scanned pages" in result.problems[0]


# -- limits and refusals -------------------------------------------------------------------


@pytest.mark.parametrize(("name", "data", "message"), [
    ("promo.mp4", b"\x00" * 10, "audio and video aren't supported"),
    ("archive.zip", b"PK", "unsupported format (.zip)"),
    ("README", b"hi", "unsupported format (no extension)"),
    ("broken.docx", b"not a zip at all", "couldn't be read"),
    ("empty.txt", b"   \n", "no text found"),
])
def test_unreadable_files_get_a_clear_message(name, data, message):
    result = _one(name, data)
    assert not result.documents and message in result.problems[0]


def test_one_bad_file_doesnt_stop_the_rest():
    result = ingest([("broken.docx", b"junk"), _sample("ad.txt")], FakeLLM())
    assert [d.name for d in result.documents] == ["ad.txt"] and len(result.problems) == 1


def test_size_limits(monkeypatch):
    monkeypatch.setattr(ingest_mod, "MAX_FILE_BYTES", 10)
    assert "larger than" in _one("ad.txt").problems[0]


def test_too_many_rows_refuses_the_sheet(monkeypatch):
    monkeypatch.setattr(ingest_mod, "MAX_ROWS", 3)
    result = _one("variations.xlsx")
    assert not result.documents and "the limit is 3 per sheet" in result.problems[0]


def test_too_many_files(monkeypatch):
    monkeypatch.setattr(ingest_mod, "MAX_FILES", 1)
    result = ingest([_sample("ad.txt"), _sample("ad.md")], FakeLLM())
    assert len(result.documents) == 1 and "Only the first 1 files" in result.problems[0]


def test_zip_bombs_are_refused(monkeypatch):
    monkeypatch.setattr(ingest_mod, "MAX_UNZIPPED_BYTES", 1000)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "0" * 5000)  # compresses to a few bytes
    assert "unpacks to more than" in _one("bomb.docx", buf.getvalue()).problems[0]


def test_overlong_ads_are_refused(monkeypatch):
    monkeypatch.setattr(ingest_mod, "MAX_CHARS", 50)
    assert "longer than 50 characters" in _one("ad.txt").problems[0]


# -- from document to review -------------------------------------------------------------------

DEFAULTS = AssetDefaults(channel="affiliate", completeness="complete", offer_id="CARD-MAIN",
                         campaign_date=date(2026, 12, 1))


def _review_llm():
    return FakeLLM(segment=[{"paragraphs": [{"first_line": 1, "last_line": 1, "role": "body"}]}],
                   extract=[{"claims": []}], judge=[{"issues": []}])


def test_row_metadata_overrides_the_upload_defaults_and_is_normalized():
    doc = _one("sheet.csv", b"copy,channel,offer\r\nRates from 7.99% APR.,Email,loan-personal\r\n").documents[0]
    run = review_document(doc, DEFAULTS, _review_llm(), load_reference_data())
    assert run.complete
    assert (run.asset.channel.value, run.asset.offer_id) == ("email", "LOAN-PERSONAL")
    assert run.asset.source == "sheet.csv row 2" and run.asset.asset_id == "sheet-csv-row-2"


def test_invalid_row_metadata_is_reported_before_any_model_call():
    doc = _one("sheet.csv", b"copy,channel\r\nHello,billboard\r\n").documents[0]
    llm = FakeLLM()
    run = review_document(doc, DEFAULTS, llm, load_reference_data())
    assert not run.complete and "invalid metadata (channel = 'billboard')" in run.problems[0]
    assert llm.calls == []


def test_transcribed_documents_carry_their_label_and_layout_hints_into_the_review():
    [doc] = _one("ad.png", llm=FakeLLM(transcribe=[TRANSCRIBED])).documents
    llm = FakeLLM(segment=[{"paragraphs": [{"first_line": i, "last_line": i, "role": "body"} for i in (1, 2, 3, 4)]}],
                  extract=[{"claims": []}], judge=[{"issues": []}])
    run = review_document(doc, DEFAULTS, llm, load_reference_data())
    assert run.asset.fidelity is Fidelity.TRANSCRIBED
    assert run.notes == ["Layout hint (model-observed, unverified): The footnote is in small, low-contrast "
                         "text at the bottom."]
