"""Generate the sample uploads in this folder (run once; the outputs are committed).

    python samples/make_samples.py

Most files carry the same card ad, so every format can be compared:
a headline that implies balance transfers, a purchases-only 0% intro APR,
and the follow-on APR only in a footnote. The email is a separate card ad
with a "2% cash back" line, and the spreadsheets hold ad variations across
products (one ad per row). Everything is synthetic.
"""

from __future__ import annotations

import csv
import io
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).parent
HEADLINE = "Move your existing card debt to ClearPath"
BODY = "Pay 0% intro APR on new purchases for 12 months.* No annual fee."
FOOTNOTE = "*After the intro period, a 19.99%–27.99% variable purchase APR applies."

ROWS = [
    ("asset_id", "channel", "offer_id", "campaign_date", "copy"),
    ("aff-01", "affiliate", "CARD-MAIN", "2026-12-01",
     "ClearPath Everyday | 0% intro APR 12 mo on purchases | then 19.99-27.99% var. | $0 annual fee | Apply now"),
    ("aff-02", "affiliate", "CARD-MAIN", "2026-12-01", "Transfer your balance and pay 0% intro APR for 12 months."),
    ("soc-01", "social", "CARD-MAIN", "2026-12-01", "0% intro APR for 12 months. Apply today!"),
    ("em-01", "email", "LOAN-PERSONAL", "2026-12-01", "Rates from 7.99% APR. No application fee."),
    ("em-02", "email", "LOAN-PERSONAL", "2026-12-01", "Rates from 5.99% APR, no fees, ever."),
    ("dis-01", "display", "LOAN-PERSONAL", "2026-12-01", "Get funded by tomorrow."),
    ("lp-01", "landing_page", "MORTGAGE-PREQUAL", "2026-12-01", "See what you may qualify for in minutes."),
    ("lp-02", "landing_page", "MORTGAGE-PREQUAL", "2026-12-01", "You're already approved for your new home loan."),
    ("aff-03", "affiliate", "LOAN-PERSONAL", "2026-12-01", "Borrow up to $40,000 for 24 to 60 months."),
    ("soc-02", "social", "CARD-MAIN", "2027-02-01",
     "Move your card debt to ClearPath: 0% intro APR for 12 months on transfers. "
     "After that, 19.99%–27.99% variable APR."),
]


def text_files():
    (HERE / "ad.txt").write_text(f"{HEADLINE}\n\n{BODY}\n\n{FOOTNOTE}\n", encoding="utf-8")
    (HERE / "ad.md").write_text(f"# {HEADLINE}\n\n{BODY}\n\n{FOOTNOTE}\n", encoding="utf-8")
    (HERE / "ad.html").write_text(f"""<!doctype html>
<html><head><title>ClearPath Everyday Card</title><style>small {{ color: #777; }}</style>
<script>window.analytics = {{}};</script></head>
<body>
  <nav><a href="/">ClearPath</a></nav>
  <main>
    <h1>{HEADLINE}</h1>
    <p>Pay <strong>0% intro APR</strong> on new purchases for 12 months.* No annual fee.</p>
    <a class="button" href="/apply">Apply now</a>
  </main>
  <footer><p><small>{FOOTNOTE}</small></p></footer>
</body></html>
""", encoding="utf-8")


def docx_file():
    import docx
    from docx.shared import Pt

    d = docx.Document()
    d.add_heading(HEADLINE, level=1)
    d.add_paragraph(BODY)
    d.add_paragraph().add_run(FOOTNOTE).font.size = Pt(8)
    d.save(HERE / "ad.docx")


def pptx_file():
    from pptx import Presentation
    from pptx.util import Inches, Pt

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])  # blank
    for top, size, text in ((0.8, 36, HEADLINE), (2.4, 24, BODY), (6.6, 10, FOOTNOTE)):
        box = slide.shapes.add_textbox(Inches(0.6), Inches(top), Inches(8.8), Inches(1))
        box.text_frame.word_wrap = True
        run = box.text_frame.paragraphs[0].add_run()
        run.text, run.font.size = text, Pt(size)
    deck.save(HERE / "ad.pptx")


def banner_png() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    def font(size: int):
        # Arial has the en dash; Pillow's built-in font draws it as a box.
        for path in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf"):
            if Path(path).exists():
                return ImageFont.truetype(path, size)
        return ImageFont.load_default(size=size)

    img = Image.new("RGB", (1200, 628), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 1200, 628), fill="#0b3d5c")
    draw.text((60, 90), HEADLINE, fill="white", font=font(52))
    draw.text((60, 260), BODY, fill="white", font=font(33))
    draw.rounded_rectangle((60, 380, 330, 450), radius=12, fill="#f2b705")
    draw.text((95, 395), "Apply now", fill="#0b3d5c", font=font(34))
    draw.text((60, 560), FOOTNOTE, fill="#9fb8c8", font=font(20))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def pdf_files(png: bytes):
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(HERE / "ad.pdf"), pagesize=letter)
    c.setFont("Helvetica-Bold", 22)
    c.drawString(60, 700, HEADLINE)
    c.setFont("Helvetica", 14)
    c.drawString(60, 650, BODY)
    c.setFont("Helvetica", 8)
    c.drawString(60, 80, FOOTNOTE)
    c.save()

    # A "scanned" PDF: the same ad as a picture, with no text layer.
    c = canvas.Canvas(str(HERE / "ad-scanned.pdf"), pagesize=letter)
    c.drawImage(ImageReader(io.BytesIO(png)), 36, 400, width=540, height=540 * 628 / 1200)
    c.save()


def email_file():
    msg = EmailMessage()
    msg["From"] = "ClearPath <offers@clearpath.example>"
    msg["To"] = "you@example.com"
    msg["Subject"] = "Your 0% intro APR is waiting"
    msg.set_content(
        "Pay 0% intro APR on new purchases for 12 months. After that, a 19.99%–27.99% variable "
        "purchase APR applies. No annual fee.\n\nEarn 2% cash back on every purchase.\n\nApply today.\n")
    msg.add_attachment((HERE / "ad.docx").read_bytes(), maintype="application",
                       subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
                       filename="landing-page-copy.docx")
    (HERE / "campaign.eml").write_bytes(bytes(msg))


def sheets():
    from openpyxl import Workbook

    book = Workbook()
    for row in ROWS:
        book.active.append(row)
    book.save(HERE / "variations.xlsx")
    with (HERE / "variations.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(ROWS[:4])


if __name__ == "__main__":
    text_files()
    docx_file()
    pptx_file()
    png = banner_png()
    (HERE / "ad.png").write_bytes(png)
    pdf_files(png)
    email_file()
    sheets()
    print("\n".join(sorted(p.name for p in HERE.iterdir() if p.name != "make_samples.py")))
