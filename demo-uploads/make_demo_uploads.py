"""Build the demo upload pack: realistic-looking files, one per format.

    python demo-uploads/make_demo_uploads.py

Each file looks like what a marketing team or affiliate would actually send
(a styled landing page, an HTML email with a Word attachment, a social banner,
a designed brochure, a scanned flyer, a partner slide, a campaign tracker),
and each carries a deliberate compliance problem (see README.md).

All single files are card ads, so they work with the app's default settings
(CARD-MAIN, affiliate, whole ad, 2026-12-01); the tracker carries loan and
mortgage ads with each row's offer. Everything is synthetic: ClearPath
Financial is fictional and clearpath.example can never be a real address.
Reviews of these exact files are recorded (tests/test_demo_uploads.py), so the
deployed app answers them instantly from its cache.
"""

from __future__ import annotations

import io
import random
from datetime import date
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAVY, TEAL, MINT, INK, PAPER = (11, 37, 69), (0, 128, 128), (94, 234, 212), (24, 32, 44), (248, 250, 252)
FICTIONAL = "Demo material for ClearPath Financial, a fictional company."


# -- shared drawing helpers (Pillow) ------------------------------------------------------


def font(size: int, bold: bool = False):
    from PIL import ImageFont

    name = "Arial Bold.ttf" if bold else "Arial.ttf"
    for folder in ("/System/Library/Fonts/Supplemental", "/usr/share/fonts/truetype/msttcorefonts"):
        if (Path(folder) / name).exists():
            return ImageFont.truetype(str(Path(folder) / name), size)
    return ImageFont.load_default(size=size)


def gradient(size: tuple[int, int], start: tuple, end: tuple, diagonal: bool = True):
    import numpy as np
    from PIL import Image

    w, h = size
    x, y = np.meshgrid(np.linspace(0, 1, w), np.linspace(0, 1, h))
    t = (x + y) / 2 if diagonal else y
    rgb = [(start[i] + (end[i] - start[i]) * t) for i in range(3)]
    return Image.fromarray(np.dstack(rgb).astype("uint8"), "RGB")


def rounded_mask(size: tuple[int, int], radius: int):
    from PIL import Image, ImageDraw

    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def draw_logo(img, x: int, y: int, scale: float = 1.0, color=(255, 255, 255)) -> None:
    """A rounded tile with a path running up through it, and the ClearPath wordmark."""
    from PIL import ImageDraw

    d = ImageDraw.Draw(img)
    s = int(56 * scale)
    d.rounded_rectangle((x, y, x + s, y + s), radius=int(14 * scale), fill=TEAL)
    pts = [(x + s * 0.30, y + s * 0.80), (x + s * 0.50, y + s * 0.22), (x + s * 0.70, y + s * 0.80),
           (x + s * 0.58, y + s * 0.80), (x + s * 0.50, y + s * 0.50), (x + s * 0.42, y + s * 0.80)]
    d.polygon(pts, fill=MINT)
    d.text((x + s + int(14 * scale), y + s * 0.5), "ClearPath", font=font(int(38 * scale), bold=True),
           fill=color, anchor="lm")


def draw_card(img, x: int, y: int, w: int, rotate: float = -8) -> None:
    """A credit card illustration with a soft shadow."""
    from PIL import Image, ImageDraw, ImageFilter

    h = int(w * 0.63)
    card = gradient((w, h), (20, 70, 110), (0, 150, 140))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((int(w * .08), int(h * .34), int(w * .21), int(h * .54)), radius=8, fill=(222, 190, 110))
    for i in range(3):  # contactless waves
        r = int(w * (0.03 + i * 0.025))
        cx, cy = int(w * .30), int(h * .44)
        d.arc((cx - r, cy - r, cx + r, cy + r), start=-55, end=55, fill=(230, 245, 245), width=max(2, w // 160))
    d.text((int(w * .08), int(h * .14)), "ClearPath", font=font(int(h * .11), bold=True), fill="white")
    d.text((int(w * .92), int(h * .14)), "EVERYDAY", font=font(int(h * .065), bold=True), fill=MINT, anchor="ra")
    d.text((int(w * .08), int(h * .66)), "•••• •••• •••• 4821", font=font(int(h * .085)), fill=(235, 245, 245))
    card.putalpha(rounded_mask((w, h), int(w * .06)))
    card = card.rotate(rotate, expand=True, resample=Image.BICUBIC)
    shadow = Image.new("RGBA", card.size, (0, 0, 0, 0))
    shadow.putalpha(card.getchannel("A").point(lambda a: int(a * .45)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img.paste(shadow, (x + 14, y + 22), shadow)
    img.paste(card, (x, y), card)


def wrap(text: str, fnt, width: int) -> list[str]:
    from PIL import Image, ImageDraw

    d, lines, line = ImageDraw.Draw(Image.new("RGB", (1, 1))), [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if d.textlength(trial, font=fnt) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line]


# -- 01: landing page (HTML) ------------------------------------------------------------------

CARD_SVG = """<svg viewBox="0 0 340 214" width="340" height="214" role="img" aria-label="ClearPath Everyday card">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#14466e"/>
  <stop offset="1" stop-color="#00968c"/></linearGradient></defs>
  <rect width="340" height="214" rx="18" fill="url(#g)"/>
  <rect x="28" y="74" width="46" height="36" rx="7" fill="#debe6e"/>
  <text x="28" y="44" fill="#fff" font-family="Arial" font-weight="700" font-size="24">ClearPath</text>
  <text x="312" y="42" fill="#5eead4" font-family="Arial" font-weight="700" font-size="13" text-anchor="end">EVERYDAY</text>
  <text x="28" y="160" fill="#eaf6f6" font-family="Arial" font-size="18" letter-spacing="2">&#8226;&#8226;&#8226;&#8226; 4821</text>
</svg>"""

LOGO_SVG = """<svg viewBox="0 0 56 56" width="34" height="34" aria-hidden="true"><rect width="56" height="56" rx="14"
fill="#008080"/><path d="M17 45 L28 12 L39 45 L32 45 L28 28 L24 45 Z" fill="#5eead4"/></svg>"""

LANDING_PAGE = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ClearPath Everyday Card | Move your balances</title>
<style>
  * {{ box-sizing: border-box; }} body {{ margin: 0; font-family: Arial, Helvetica, sans-serif; color: #18202c; }}
  header {{ display: flex; justify-content: space-between; align-items: center; padding: 18px 48px;
           border-bottom: 1px solid #e5e9f0; }}
  .logo {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 22px; color: #0b2545; }}
  nav ul {{ display: flex; gap: 28px; list-style: none; margin: 0; padding: 0; font-size: 15px; }}
  nav li:last-child {{ font-weight: 700; color: #008080; }}
  .hero {{ display: flex; align-items: center; justify-content: space-between; gap: 40px; padding: 64px 48px;
          background: linear-gradient(120deg, #0b2545, #0d4f6c); color: #fff; }}
  .eyebrow {{ text-transform: uppercase; letter-spacing: .12em; font-size: 13px; color: #5eead4; margin: 0; }}
  h1 {{ font-size: 46px; line-height: 1.1; margin: 12px 0 16px; max-width: 620px; }}
  .lede {{ font-size: 20px; line-height: 1.5; max-width: 560px; margin: 0 0 28px; }}
  .btn {{ display: inline-block; padding: 14px 26px; border-radius: 999px; background: #5eead4; color: #0b2545;
         font-weight: 700; text-decoration: none; margin-right: 12px; }}
  .btn.secondary {{ background: transparent; color: #fff; border: 1px solid #5eead4; }}
  .features {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 24px; padding: 48px; background: #f8fafc; }}
  .feature {{ background: #fff; border-radius: 14px; padding: 24px; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
  .feature h3 {{ margin: 0 0 8px; color: #0b2545; }} .feature p {{ margin: 0; color: #4a5568; line-height: 1.5; }}
  footer {{ padding: 28px 48px; font-size: 12px; color: #64748b; border-top: 1px solid #e5e9f0; }}
  footer ul {{ display: flex; gap: 18px; list-style: none; padding: 0; }}
</style></head>
<body>
<header>
  <div class="logo">{LOGO_SVG}ClearPath</div>
  <nav><ul><li>Credit cards</li><li>Personal loans</li><li>Mortgages</li><li>Sign in</li></ul></nav>
</header>
<main>
  <section class="hero">
    <div>
      <p class="eyebrow">ClearPath Everyday Card</p>
      <h1>Say goodbye to high-interest card debt</h1>
      <p class="lede">Move your balances to the ClearPath Everyday Card and pay 0% intro APR for 12 months.*</p>
      <a class="btn" href="https://clearpath.example/apply">Apply now</a>
    </div>
    {CARD_SVG}
  </section>
  <section class="features">
    <div class="feature"><h3>2% cash back</h3><p>Earn 2% cash back on every purchase, with no categories to track.</p></div>
    <div class="feature"><h3>$0 annual fee</h3><p>No annual fee, this year or any year.</p></div>
    <div class="feature"><h3>Built for everyday</h3><p>Use it anywhere cards are accepted.</p></div>
  </section>
</main>
<footer>
  <p>*After the intro period, a 19.99%–27.99% variable purchase APR applies.</p>
  <ul><li>Privacy</li><li>Terms of use</li><li>Contact us</li></ul>
  <p>&copy; 2026 ClearPath Financial. {FICTIONAL}</p>
</footer>
</body></html>
"""


# -- 02: HTML email with a Word attachment ---------------------------------------------------

EMAIL_SUBJECT = "You're pre-approved for the ClearPath Everyday Card"
EMAIL_TEXT = """View this email in your browser.

ClearPath

Enjoy 0% intro APR on purchases for 12 months. After that, a 19.99%–27.99% variable purchase APR applies. No annual fee.

Apply today at clearpath.example/apply.

You're receiving this email because you signed up for offers from ClearPath Financial. Unsubscribe.
ClearPath Financial, 100 Example Street, Suite 200. """ + FICTIONAL + "\n"

EMAIL_HTML = f"""<!doctype html><html><body style="margin:0;background:#eef2f6;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px 12px">
<p style="font-size:12px;color:#64748b;margin:0 0 12px">View this email in your browser.</p>
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="background:#fff;border-radius:12px;overflow:hidden">
<tr><td style="background:#0b2545;padding:20px 32px;color:#fff;font-size:22px;font-weight:700">ClearPath</td></tr>
<tr><td style="padding:36px 32px 8px;font-size:30px;font-weight:700;color:#0b2545;line-height:1.2">
You're pre-approved for the ClearPath Everyday Card</td></tr>
<tr><td style="padding:12px 32px;font-size:17px;line-height:1.6;color:#18202c">Enjoy 0% intro APR on purchases for 12
months. After that, a 19.99%–27.99% variable purchase APR applies. No annual fee.</td></tr>
<tr><td style="padding:20px 32px 36px"><a href="https://clearpath.example/apply" style="background:#008080;color:#fff;
text-decoration:none;padding:14px 28px;border-radius:999px;font-weight:700;display:inline-block">Apply today</a></td></tr>
</table>
<p style="font-size:11px;color:#64748b;max-width:600px;line-height:1.5">You're receiving this email because you signed up
for offers from ClearPath Financial. <u>Unsubscribe</u>.<br>ClearPath Financial, 100 Example Street, Suite 200.
{FICTIONAL}</p>
</td></tr></table></body></html>"""

TERMS = [("Term", "Details"), ("Purchase APR", "19.99%–27.99% variable"),
         ("Balance transfer APR", "19.99%–27.99% variable"), ("Balance transfer fee", "3% of each transfer"),
         ("Cash advance APR", "29.99%"), ("Annual fee", "$0")]


def terms_docx() -> bytes:
    import docx
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    d = docx.Document()
    style = d.styles["Normal"]
    style.font.name, style.font.size = "Arial", Pt(11)
    brand = d.add_paragraph()
    run = brand.add_run("ClearPath")
    run.bold, run.font.size, run.font.color.rgb = True, Pt(14), RGBColor(0, 128, 128)
    title = d.add_paragraph()
    run = title.add_run("ClearPath Everyday Card: key terms")
    run.bold, run.font.size, run.font.color.rgb = True, Pt(22), RGBColor(*NAVY)
    d.add_paragraph("A summary of the rates and fees for the ClearPath Everyday Card.")
    table = d.add_table(rows=len(TERMS), cols=2)
    table.style, table.alignment = "Table Grid", WD_TABLE_ALIGNMENT.CENTER
    for r, (term, detail) in enumerate(TERMS):
        for c, text in enumerate((term, detail)):
            cell = table.cell(r, c)
            cell.text = text
            if r == 0:
                cell.paragraphs[0].runs[0].bold = True
                cell.paragraphs[0].runs[0].font.color.rgb = RGBColor(255, 255, 255)
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "0B2545")
                cell._tc.get_or_add_tcPr().append(shade)
    note = d.add_paragraph()
    note.add_run(FICTIONAL).font.size = Pt(8)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def write_email(path: Path) -> None:
    msg = EmailMessage()
    msg["From"] = "ClearPath <offers@clearpath.example>"
    msg["To"] = "customer@example.com"
    msg["Subject"] = EMAIL_SUBJECT
    msg.set_content(EMAIL_TEXT)
    msg.add_alternative(EMAIL_HTML, subtype="html")
    msg.add_attachment(terms_docx(), maintype="application",
                       subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
                       filename="key-terms.docx")
    path.write_bytes(bytes(msg))


# -- 03: social banner (PNG) ------------------------------------------------------------------


def write_banner(path: Path) -> None:
    from PIL import ImageDraw

    from PIL import Image

    img = gradient((1080, 1080), (11, 37, 69), (0, 110, 120)).convert("RGBA")
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((640, -300, 1380, 440), fill=(94, 234, 212, 28))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img)
    draw_logo(img, 72, 72, 1.0)
    y = 220
    for line in wrap("0% APR for 15 months on purchases", font(88, bold=True), 760):
        d.text((72, y), line, font=font(88, bold=True), fill="white")
        y += 100
    d.text((72, y + 24), "No annual fee. Apply in minutes.", font=font(40), fill=MINT)
    draw_card(img, 470, 610, 520)
    d.rounded_rectangle((72, 860, 372, 952), radius=46, fill=MINT)
    d.text((222, 906), "Apply now", font=font(38, bold=True), fill=NAVY, anchor="mm")
    d.text((72, 1010), "Terms apply. " + FICTIONAL, font=font(20), fill=(190, 210, 220))
    img.convert("RGB").save(path, optimize=True)


# -- 04: brochure (PDF) -----------------------------------------------------------------------


def write_brochure(path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Frame, Paragraph, Spacer, Table, TableStyle

    navy, teal = colors.Color(*(c / 255 for c in NAVY)), colors.Color(*(c / 255 for c in TEAL))
    c = __import__("reportlab.pdfgen.canvas", fromlist=["Canvas"]).Canvas(str(path), pagesize=letter)
    W, H = letter
    c.setFillColor(navy)
    c.rect(0, H - 120, W, 120, fill=1, stroke=0)
    c.setFillColor(teal)
    c.roundRect(48, H - 88, 40, 40, 10, fill=1, stroke=0)
    c.setFillColor(colors.Color(*(v / 255 for v in MINT)))
    path_mark = c.beginPath()
    for i, (px, py) in enumerate([(.30, .20), (.50, .78), (.70, .20), (.58, .20), (.50, .50), (.42, .20)]):
        (path_mark.moveTo if i == 0 else path_mark.lineTo)(48 + 40 * px, H - 88 + 40 * py)
    path_mark.close()
    c.drawPath(path_mark, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 24)
    c.drawString(98, H - 76, "ClearPath")
    c.setFont("Helvetica", 11)
    c.drawRightString(W - 48, H - 72, "Credit cards  ·  clearpath.example")
    # the card illustration
    c.setFillColor(teal)
    c.roundRect(W - 248, H - 330, 200, 126, 12, fill=1, stroke=0)
    c.setFillColor(colors.Color(0.87, 0.75, 0.43))
    c.roundRect(W - 230, H - 285, 30, 22, 4, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(W - 232, H - 236, "ClearPath")
    c.setFillColor(colors.Color(*(v / 255 for v in MINT)))
    c.setFont("Helvetica-Bold", 8)
    c.drawRightString(W - 60, H - 234, "EVERYDAY")
    c.setFillColor(colors.Color(.92, .96, .96))
    c.setFont("Helvetica", 11)
    c.drawString(W - 232, H - 312, "•••• •••• •••• 4821")

    def style(size, bold=False, color=colors.black, leading=None):
        return ParagraphStyle("s", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                              leading=leading or size * 1.3, textColor=color)

    blocks = [
        (Frame(48, H - 330, W - 330, 190, showBoundary=0), [
            Paragraph("The ClearPath Everyday Card", style(30, True, navy, 34)),
            Spacer(1, 14),
            Paragraph("0% intro APR on purchases for 12 months. After that, a 19.99%–27.99% variable purchase "
                      "APR applies.", style(13, color=colors.Color(.1, .13, .17), leading=19)),
        ]),
        (Frame(48, H - 600, (W - 120) / 2, 250, showBoundary=0), [
            Paragraph("Why cardholders choose it", style(15, True, navy)),
            Paragraph("No annual fee.", style(11, leading=18)),
            Paragraph("Balance transfers: 19.99%–27.99% variable APR, 3% fee.", style(11, leading=18)),
        ]),
        (Frame(W / 2 + 12, H - 600, (W - 120) / 2, 250, showBoundary=0), [
            Paragraph("Rates and fees", style(15, True, navy)),
            Table([["Purchase APR", "19.99%–27.99% variable"], ["Cash advance APR", "29.99%"],
                   ["Annual fee", "$0"]], colWidths=[110, 140],
                  style=TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 10),
                                    ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.lightgrey),
                                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7)])),
        ]),
        (Frame(48, 36, W - 96, 60, showBoundary=0), [
            Paragraph(FICTIONAL, style(8, color=colors.grey)),
        ]),
    ]
    *content, footer = blocks
    for frame, flowables in content:  # drawing order is reading order for text extraction
        frame.addFromList(flowables, c)
    c.setFillColor(navy)  # call-to-action band, after the content and before the footer
    c.roundRect(48, 150, W - 96, 70, 14, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(W / 2, 178, "Apply online at clearpath.example")
    footer[0].addFromList(footer[1], c)
    c.save()


# -- 05: scanned flyer (image-only PDF) -------------------------------------------------------


def flyer_image():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (1275, 1650), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1275, 260), fill=NAVY)
    draw_logo(img, 90, 100, 1.2)
    y = 340
    for line in wrap("Transfer your balances to ClearPath", font(84, bold=True), 1090):
        d.text((90, y), line, font=font(84, bold=True), fill=NAVY)
        y += 96
    y += 30
    for line in wrap("0% intro APR for 12 months on balance transfers. After that, a 19.99%–27.99% variable APR "
                     "applies.", font(44), 1090):
        d.text((90, y), line, font=font(44), fill=INK)
        y += 60
    draw_card(img, 330, y + 80, 620, rotate=-6)
    d.rounded_rectangle((90, 1400, 1185, 1500), radius=50, fill=TEAL)
    d.text((637, 1450), "Apply at clearpath.example", font=font(44, bold=True), fill="white", anchor="mm")
    d.text((90, 1560), FICTIONAL, font=font(24), fill=(110, 120, 130))
    return img.convert("RGB")


def scanned(img):
    """Make a clean image look like a page run through an office scanner."""
    import numpy as np
    from PIL import Image, ImageEnhance, ImageFilter

    gray = ImageEnhance.Contrast(img.convert("L")).enhance(0.85)
    paper = Image.new("L", (gray.width + 120, gray.height + 120), 236)
    paper.paste(gray.rotate(0.9, expand=False, fillcolor=236, resample=Image.BICUBIC), (60, 52))
    arr = np.asarray(paper.filter(ImageFilter.GaussianBlur(0.9)), dtype=np.float32)
    rng = np.random.default_rng(7)
    arr += rng.normal(0, 7, arr.shape)
    yy, xx = np.mgrid[0:arr.shape[0], 0:arr.shape[1]]
    shade = 1 - 0.10 * (((xx - arr.shape[1] / 2) / arr.shape[1]) ** 2 + ((yy - arr.shape[0] / 2) / arr.shape[0]) ** 2)
    arr = np.clip(arr * shade * 0.97, 0, 255)
    return Image.fromarray(arr.astype("uint8"), "L")


def write_scanned_flyer(path: Path) -> None:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    page = scanned(flyer_image())
    buf = io.BytesIO()
    page.save(buf, format="JPEG", quality=72)  # scanners save JPEG
    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawImage(ImageReader(io.BytesIO(buf.getvalue())), 0, 0, width=letter[0], height=letter[1])
    c.save()


# -- 06: partner slide (PPTX) ------------------------------------------------------------------


def write_slide(path: Path) -> None:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    slide = deck.slides.add_slide(deck.slide_layouts[6])

    def box(x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE):
        s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        s.fill.solid()
        s.fill.fore_color.rgb = RGBColor(*color)
        s.line.fill.background()
        return s

    def text(x, y, w, h, words, size, color=INK, bold=False):
        t = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
        t.word_wrap = True
        run = t.paragraphs[0].add_run()
        run.text, run.font.size, run.font.bold, run.font.name = words, Pt(size), bold, "Arial"
        run.font.color.rgb = RGBColor(*color)

    box(0, 0, 5.2, 7.5, NAVY)
    box(0.7, 0.6, 0.55, 0.55, TEAL, MSO_SHAPE.ROUNDED_RECTANGLE)
    text(1.35, 0.55, 3.5, 0.7, "ClearPath", 24, (255, 255, 255), True)
    card = box(0.9, 2.6, 3.6, 2.27, (0, 120, 125), MSO_SHAPE.ROUNDED_RECTANGLE)
    card.rotation = -8
    face = card.text_frame
    face.word_wrap = True
    run = face.paragraphs[0].add_run()
    run.text, run.font.size, run.font.bold, run.font.name = "ClearPath", Pt(20), True, "Arial"
    run.font.color.rgb = RGBColor(255, 255, 255)
    box(1.3, 3.5, 0.55, 0.42, (222, 190, 110), MSO_SHAPE.ROUNDED_RECTANGLE).rotation = -8
    text(5.9, 0.9, 6.8, 0.5, "PARTNER BRIEFING", 14, TEAL, True)
    text(5.9, 1.4, 6.8, 1.2, "ClearPath Everyday Card", 40, NAVY, True)
    text(5.9, 3.0, 6.8, 1.1, "0% intro APR on purchases for 12 months, then a 19.99%–27.99% variable APR", 22)
    text(5.9, 4.4, 6.8, 0.7, "No fees, ever", 22, INK, True)
    text(5.9, 6.7, 7.0, 0.4, FICTIONAL, 10, (110, 120, 130))
    deck.save(path)


# -- 07: campaign tracker (XLSX) ---------------------------------------------------------------

TRACKER = [
    ("card-01", "Comparison site partner", "Affiliate", "CARD-MAIN", date(2026, 12, 1),
     "ClearPath Everyday | 0% intro APR on purchases for 12 months, then 19.99%–27.99% variable APR | $0 annual fee"),
    ("card-02", "Social team", "Social", "CARD-MAIN", date(2026, 12, 1), "0% intro APR for 18 months. Apply now!"),
    ("loan-01", "Email team", "Email", "LOAN-PERSONAL", date(2026, 12, 1), "Personal loans with APRs from 5.99%."),
    ("loan-02", "Display network", "Display", "LOAN-PERSONAL", date(2026, 12, 1), "Borrow up to $40,000. No fees."),
    ("loan-03", "Web team", "Landing page", "LOAN-PERSONAL", date(2026, 12, 1),
     "Get your money the same day you apply."),
    ("loan-04", "Deals blog partner", "Affiliate", "LOAN-PERSONAL", date(2026, 12, 1),
     "Borrow $2,000 to $40,000 with APRs from 7.99% to 29.99%. No application fee."),
    ("mort-01", "Email team", "Email", "MORTGAGE-PREQUAL", date(2026, 12, 1),
     "Congratulations, you're approved for a home loan!"),
    ("mort-02", "Web team", "Landing page", "MORTGAGE-PREQUAL", date(2026, 12, 1),
     "See if you prequalify for a ClearPath mortgage. It's an estimate, not an offer or approval, and it uses a "
     "soft credit check."),
]


def write_tracker(path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    book = Workbook()
    sheet = book.active
    sheet.title = "Q4 creative"
    header = ["Asset ID", "Partner", "Channel", "Offer", "Launch date", "Ad copy", "Status", "Reviewer notes"]
    sheet.append(header)
    for row in TRACKER:
        sheet.append([*row, "Submitted", ""])
    thin = Side(style="thin", color="D5DCE4")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0B2545")
        cell.alignment = Alignment(vertical="center")
    for r, row in enumerate(sheet.iter_rows(min_row=2), start=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            cell.border = Border(bottom=thin)
            if r % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F3F6F9")
        row[4].number_format = "mmm d, yyyy"
    for col, width in zip("ABCDEFGH", (11, 26, 14, 20, 14, 70, 12, 30)):
        sheet.column_dimensions[col].width = width
    sheet.row_dimensions[1].height = 22
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = sheet.dimensions
    book.save(path)


if __name__ == "__main__":
    random.seed(7)
    (HERE / "01-landing-page.html").write_text(LANDING_PAGE, encoding="utf-8")
    write_email(HERE / "02-email-with-attachment.eml")
    write_banner(HERE / "03-social-banner.png")
    write_brochure(HERE / "04-brochure.pdf")
    write_scanned_flyer(HERE / "05-scanned-flyer.pdf")
    write_slide(HERE / "06-partner-slide.pptx")
    write_tracker(HERE / "07-campaign-variations.xlsx")
    print("\n".join(sorted(p.name for p in HERE.iterdir() if p.suffix not in (".py", ".md", ".zip"))))
