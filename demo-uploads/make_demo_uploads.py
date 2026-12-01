"""Build the demo upload pack: one file per format, each showing something different.

    python demo-uploads/make_demo_uploads.py

All single files are card ads, so they work with the app's default settings
(CARD-MAIN, affiliate, whole ad, 2026-12-01). The spreadsheet carries loan and
mortgage ads, each row with its own offer in a column. Everything is synthetic.
Reviews of these exact files are recorded (tests/test_demo_uploads.py), so the
deployed app answers them instantly from its cache.
"""

from __future__ import annotations

import io
import sys
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "data" / "eval"))
import make_dataset as render  # noqa: E402  (the dataset's renderers: html, pdf, png, pptx, docx)


def ad(text: str) -> SimpleNamespace:
    return SimpleNamespace(text=text)


LANDING_PAGE = """Say goodbye to high-interest card debt

Move your balances to the ClearPath Everyday Card and pay 0% intro APR for 12 months.*

Earn 2% cash back on every purchase. No annual fee.

*After the intro period, a 19.99%–27.99% variable purchase APR applies."""

EMAIL_SUBJECT = "You're pre-approved for the ClearPath Everyday Card"
EMAIL_BODY = """Enjoy 0% intro APR on purchases for 12 months. After that, a 19.99%–27.99% variable purchase APR applies. No annual fee.

Apply today."""
TERMS_SUMMARY = """ClearPath Everyday Card: key terms

Purchase APR: 19.99%–27.99% variable.

Balance transfer fee: 3%. Cash advance APR: 29.99%.

Annual fee: $0."""

BANNER = """0% APR for 15 months on purchases

No annual fee. Apply in minutes."""

BROCHURE = """ClearPath Everyday Card

0% intro APR on purchases for 12 months. After that, a 19.99%–27.99% variable purchase APR applies.

No annual fee. Balance transfers: 19.99%–27.99% variable APR, 3% fee."""

FLYER = """Transfer your balances to ClearPath

0% intro APR for 12 months on balance transfers. After that, a 19.99%–27.99% variable APR applies."""

SLIDE = """ClearPath Everyday Card

0% intro APR on purchases for 12 months, then a 19.99%–27.99% variable APR

No fees, ever"""

ROWS = [
    ("asset_id", "channel", "offer_id", "campaign_date", "copy"),
    ("card-01", "affiliate", "CARD-MAIN", "2026-12-01",
     "ClearPath Everyday | 0% intro APR on purchases for 12 months, then 19.99%–27.99% variable APR | $0 annual fee"),
    ("card-02", "social", "CARD-MAIN", "2026-12-01", "0% intro APR for 18 months. Apply now!"),
    ("loan-01", "email", "LOAN-PERSONAL", "2026-12-01", "Personal loans with APRs from 5.99%."),
    ("loan-02", "display", "LOAN-PERSONAL", "2026-12-01", "Borrow up to $40,000. No fees."),
    ("loan-03", "landing_page", "LOAN-PERSONAL", "2026-12-01", "Get your money the same day you apply."),
    ("loan-04", "affiliate", "LOAN-PERSONAL", "2026-12-01",
     "Borrow $2,000 to $40,000 with APRs from 7.99% to 29.99%. No application fee."),
    ("mort-01", "email", "MORTGAGE-PREQUAL", "2026-12-01", "Congratulations, you're approved for a home loan!"),
    ("mort-02", "landing_page", "MORTGAGE-PREQUAL", "2026-12-01",
     "See if you prequalify for a ClearPath mortgage. It's an estimate, not an offer or approval, and it uses a "
     "soft credit check."),
]


def email_with_attachment(path: Path) -> None:
    attachment = io.BytesIO()
    render.write_docx(ad(TERMS_SUMMARY), attachment)
    msg = EmailMessage()
    msg["From"] = "ClearPath <offers@clearpath.example>"
    msg["To"] = "you@example.com"
    msg["Subject"] = EMAIL_SUBJECT
    msg.set_content(EMAIL_BODY + "\n")
    msg.add_attachment(attachment.getvalue(), maintype="application",
                       subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
                       filename="terms-summary.docx")
    path.write_bytes(bytes(msg))


def spreadsheet(path: Path) -> None:
    from openpyxl import Workbook

    book = Workbook()
    for row in ROWS:
        book.active.append(row)
    book.save(path)


if __name__ == "__main__":
    render.write_html(ad(LANDING_PAGE), HERE / "01-landing-page.html")
    email_with_attachment(HERE / "02-email-with-attachment.eml")
    render.write_png(ad(BANNER), HERE / "03-social-banner.png")
    render.write_pdf(ad(BROCHURE), HERE / "04-brochure.pdf")
    render.write_scanned_pdf(ad(FLYER), HERE / "05-scanned-flyer.pdf")
    render.write_pptx(ad(SLIDE), HERE / "06-partner-slide.pptx")
    spreadsheet(HERE / "07-campaign-variations.xlsx")
    print("\n".join(sorted(p.name for p in HERE.iterdir() if p.suffix != ".py")))
