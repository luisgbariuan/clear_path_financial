"""Render every ad in data/eval/ads.yaml in its delivery format (run once; outputs are committed).

    python data/eval/make_dataset.py          the main set
    python data/eval/make_dataset.py hard     the hard set (data/eval/hard/files/)

Writes data/eval/files/ (and refreshes nothing else). Re-rendering the images and PDFs of the
main set changes their bytes, so their recorded transcriptions would have to be made again. Spreadsheet-row ads go
into one sheet per split, with the ad's metadata as columns. Images use Arial
when available so symbols like the en dash render; everything is synthetic.
"""

from __future__ import annotations

import html
import io
import sys
import textwrap
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from clearpath.dataset import EVAL_DIR, HARD_DIR, EvalAd, load  # noqa: E402

OUT = EVAL_DIR / "files"


def paragraphs(ad: EvalAd) -> list[str]:
    return [p.strip() for p in ad.text.split("\n\n") if p.strip()]


def write_txt(ad: EvalAd, path: Path) -> None:
    path.write_text(ad.text + "\n", encoding="utf-8")


def write_html(ad: EvalAd, path: Path) -> None:
    first, *rest = paragraphs(ad)
    body = f"<h1>{html.escape(first)}</h1>\n" + "\n".join(f"<p>{html.escape(p)}</p>" for p in rest)
    path.write_text(f"<!doctype html>\n<html><head><title>ClearPath</title><style>body{{font-family:sans-serif}}</style>"
                    f"</head>\n<body>\n<nav>ClearPath</nav>\n<main>\n{body}\n</main>\n</body></html>\n", encoding="utf-8")


def write_docx(ad: EvalAd, path: Path) -> None:
    import docx

    d = docx.Document()
    for p in paragraphs(ad):
        d.add_paragraph(p)
    d.save(path)


def write_pptx(ad: EvalAd, path: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    for n, p in enumerate(paragraphs(ad)):
        box = slide.shapes.add_textbox(Inches(0.6), Inches(0.8 + 1.6 * n), Inches(8.8), Inches(1.2))
        box.text_frame.word_wrap = True
        run = box.text_frame.paragraphs[0].add_run()
        run.text, run.font.size = p, Pt(32 if n == 0 else 20)
    deck.save(path)


def write_pdf(ad: EvalAd, path: Path) -> None:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = []
    for n, p in enumerate(paragraphs(ad)):
        story += [Paragraph(html.escape(p), styles["Heading2" if n == 0 else "BodyText"]), Spacer(1, 10)]
    SimpleDocTemplate(str(path), pagesize=letter).build(story)


def render_png(ad: EvalAd) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    def font(size: int):
        for f in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf"):
            if Path(f).exists():
                return ImageFont.truetype(f, size)
        return ImageFont.load_default(size=size)

    img = Image.new("RGB", (1080, 1080), "#123b57")
    draw = ImageDraw.Draw(img)
    y = 140
    for n, p in enumerate(paragraphs(ad)):
        size = 60 if n == 0 else 40
        for line in textwrap.wrap(p, width=30 if n == 0 else 44):
            draw.text((80, y), line, fill="white", font=font(size))
            y += int(size * 1.3)
        y += 40
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def write_png(ad: EvalAd, path: Path) -> None:
    path.write_bytes(render_png(ad))


def write_scanned_pdf(ad: EvalAd, path: Path) -> None:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawImage(ImageReader(io.BytesIO(render_png(ad))), 66, 250, width=480, height=480)
    c.save()


def write_eml(ad: EvalAd, path: Path) -> None:
    first, *rest = paragraphs(ad)
    msg = EmailMessage()
    msg["From"] = "ClearPath <offers@clearpath.example>"
    msg["To"] = "you@example.com"
    msg["Subject"] = first.removeprefix("Subject: ")
    msg.set_content("\n\n".join(rest) + "\n")
    path.write_bytes(bytes(msg))


def write_sheets(rows: dict[str, list[EvalAd]]) -> None:
    from openpyxl import Workbook

    for split, ads in rows.items():
        book = Workbook()
        book.active.append(["asset_id", "channel", "offer_id", "campaign_date", "copy"])
        for ad in ads:
            book.active.append([ad.id, ad.channel.value, ad.offer_id, ad.campaign_date.isoformat(), ad.text])
        book.save(OUT / f"{split}-rows.xlsx")


WRITERS = {"txt": write_txt, "html": write_html, "docx": write_docx, "pptx": write_pptx, "pdf": write_pdf,
           "pdf-scanned": write_scanned_pdf, "png": write_png, "eml": write_eml}


if __name__ == "__main__" and sys.argv[1:] == ["hard"]:
    # python data/eval/make_dataset.py hard   -> only the hard set (text and web pages)
    data = load(HARD_DIR)
    (HARD_DIR / "files").mkdir(exist_ok=True)
    for ad in data.ads:
        WRITERS[ad.format](ad, HARD_DIR / "files" / data.file_for(ad))
    print(f"{len(list((HARD_DIR / 'files').iterdir()))} files in {HARD_DIR / 'files'}")
elif __name__ == "__main__":
    data = load()
    OUT.mkdir(exist_ok=True)
    rows: dict[str, list[EvalAd]] = {}
    for ad in data.ads:
        if ad.format == "xlsx-row":
            rows.setdefault(data.families[ad.family].split, []).append(ad)
        else:
            WRITERS[ad.format](ad, OUT / data.file_for(ad))
    write_sheets(rows)
    print(f"{len(list(OUT.iterdir()))} files in {OUT}")
