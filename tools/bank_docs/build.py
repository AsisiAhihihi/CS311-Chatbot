"""Sinh bộ tài liệu ngân hàng (PDF/DOCX/TXT) cho chatbot từ nội dung Markdown.

Nội dung nằm trong tools/bank_docs/content/*.md, dùng placeholder {BANK}, {BANK_SHORT},
{HOTLINE}... được thay bằng giá trị trong bank_config.json.

Đổi tên ngân hàng:
    1. Sửa tools/bank_docs/bank_config.json
    2. python tools/bank_docs/build.py            (ghi ra data/ngan_hang/)
    3. python -m app.ingest --path data/ --prune  (nạp lại vào Qdrant)

Tùy chọn:
    --out DIR        thư mục đích (mặc định data/ngan_hang)
    --format all     sinh cả 3 định dạng cho mọi tài liệu (mặc định: mỗi tài liệu 1 định dạng
                     theo front-matter `format:` để tránh trùng nội dung khi tìm kiếm)

Markdown hỗ trợ: front-matter (--- ... ---), # / ## / ### tiêu đề, đoạn văn, danh sách "- " và
"1. ", bảng "| a | b |", **đậm**.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FONT_CANDIDATES = [
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
]


# ---------------------------------------------------------------- parsing
def parse(md: str) -> tuple[dict[str, str], list[tuple]]:
    meta: dict[str, str] = {}
    m = re.match(r"^---\n(.*?)\n---\n", md, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        md = md[m.end():]

    blocks: list[tuple] = []
    para: list[str] = []
    lst: list[str] = []
    ordered = False
    table: list[list[str]] = []

    def flush():
        nonlocal para, lst, table
        if para:
            blocks.append(("p", " ".join(para)))
            para = []
        if lst:
            blocks.append(("ol" if ordered else "ul", lst))
            lst = []
        if table:
            rows = [r for r in table if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
            blocks.append(("table", rows))
            table = []

    for raw in md.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            flush()
            continue
        if s.startswith("#"):
            flush()
            level = len(s) - len(s.lstrip("#"))
            blocks.append(("h", min(level, 3), s[level:].strip()))
        elif s.startswith("|"):
            if para or lst:
                p, t = para, table
                table = []
                flush()
                table = t
            table.append([c.strip() for c in s.strip("|").split("|")])
        elif re.match(r"^(- |\* )", s):
            if para or table:
                flush()
            if lst and ordered:
                flush()
            ordered = False
            lst.append(s[2:].strip())
        elif re.match(r"^\d+[.)] ", s):
            if para or table:
                flush()
            if lst and not ordered:
                flush()
            ordered = True
            lst.append(re.sub(r"^\d+[.)] ", "", s))
        else:
            if lst or table:
                flush()
            para.append(s)
    flush()
    return meta, blocks


def strip_md(text: str) -> str:
    return text.replace("**", "")


def table_rows_as_sentences(rows: list[list[str]]) -> list[str]:
    """Bảng ≥3 cột -> mỗi dòng 1 câu "Cột1 – Cột2: giá trị; Cột3: giá trị".

    Khi trích text từ PDF/DOCX, ô của bảng nhiều cột bị tách rời nên LLM không biết giá trị
    thuộc cột nào. Viết thành câu giữ nguyên ngữ cảnh dù chunk bị cắt mất dòng tiêu đề.
    """
    header, *body = rows
    out = []
    for r in body:
        r = r + [""] * (len(header) - len(r))
        pairs = "; ".join(f"{header[i]}: {r[i]}" for i in range(1, len(header)) if r[i])
        out.append(f"**{strip_md(r[0])}** – {pairs}")
    return out


# ---------------------------------------------------------------- writers
def write_txt(meta, blocks, path: Path) -> None:
    out: list[str] = []
    for b in blocks:
        if b[0] == "h":
            title = strip_md(b[2])
            out.append(title.upper() if b[1] == 1 else title)
            if b[1] == 1:
                out.append("=" * min(len(title), 80))
        elif b[0] == "p":
            out.append(strip_md(b[1]))
        elif b[0] in ("ul", "ol"):
            out.extend(
                (f"{i}. " if b[0] == "ol" else "- ") + strip_md(x) for i, x in enumerate(b[1], 1)
            )
        elif b[0] == "table":
            header, *rows = b[1]
            for r in rows:  # mỗi dòng bảng thành 1 câu đầy đủ ngữ cảnh -> chunk dễ hiểu hơn
                out.append("- " + "; ".join(f"{strip_md(h)}: {strip_md(c)}" for h, c in zip(header, r)))
        out.append("")
    path.write_text("\n".join(out).strip() + "\n", encoding="utf-8")


def _docx_runs(par, text: str) -> None:
    for i, part in enumerate(re.split(r"\*\*", text)):
        if part:
            par.add_run(part).bold = i % 2 == 1


def write_docx(meta, blocks, path: Path, cfg: dict) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(11)
    for s in ("Heading 1", "Heading 2", "Heading 3", "Title"):
        doc.styles[s].font.name = "Arial"
        doc.styles[s].font.color.rgb = RGBColor(0x0B, 0x4F, 0x8A)
    doc.core_properties.title = meta.get("title", "")
    doc.core_properties.author = cfg["BANK"]

    header = doc.sections[0].header.paragraphs[0]
    header.text = f"{cfg['BANK']} – Tài liệu công khai dành cho khách hàng"
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = f"Hotline {cfg['HOTLINE']} | {cfg['WEBSITE']} | Hiệu lực từ {cfg['EFFECTIVE_DATE']}"

    for b in blocks:
        if b[0] == "h":
            doc.add_heading(strip_md(b[2]), level=0 if b[1] == 1 else b[1] - 1)
        elif b[0] == "p":
            _docx_runs(doc.add_paragraph(), b[1])
        elif b[0] in ("ul", "ol"):
            for x in b[1]:
                _docx_runs(doc.add_paragraph(style="List Number" if b[0] == "ol" else "List Bullet"), x)
        elif b[0] == "table" and len(b[1][0]) >= 3:
            for line in table_rows_as_sentences(b[1]):
                _docx_runs(doc.add_paragraph(style="List Bullet"), line)
        elif b[0] == "table":
            rows = b[1]
            ncol = max(len(r) for r in rows)
            t = doc.add_table(rows=0, cols=ncol)
            t.style = "Light Grid Accent 1"
            for ri, r in enumerate(rows):
                cells = t.add_row().cells
                for ci in range(ncol):
                    cells[ci].text = ""
                    p = cells[ci].paragraphs[0]
                    txt = r[ci] if ci < len(r) else ""
                    _docx_runs(p, f"**{strip_md(txt)}**" if ri == 0 else txt)
            doc.add_paragraph()
    doc.save(str(path))


def _register_fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for reg, bold in FONT_CANDIDATES:
        if Path(reg).exists() and Path(bold).exists():
            pdfmetrics.registerFont(TTFont("VN", reg))
            pdfmetrics.registerFont(TTFont("VN-Bold", bold))
            from reportlab.lib.fonts import addMapping

            addMapping("VN", 0, 0, "VN")
            addMapping("VN", 1, 0, "VN-Bold")
            return "VN", "VN-Bold"
    raise SystemExit("Không tìm thấy font Unicode (Arial/DejaVu) để xuất PDF tiếng Việt.")


def _pdf_inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)


def write_pdf(meta, blocks, path: Path, cfg: dict, fonts: tuple[str, str]) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_JUSTIFY
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    reg, bold = fonts
    blue = colors.HexColor("#0B4F8A")
    body = ParagraphStyle("body", fontName=reg, fontSize=10.5, leading=15, alignment=TA_JUSTIFY, spaceAfter=6)
    cell = ParagraphStyle("cell", fontName=reg, fontSize=9.5, leading=12.5)
    cellb = ParagraphStyle("cellb", parent=cell, fontName=bold, textColor=colors.white)
    hs = {
        1: ParagraphStyle("h1", fontName=bold, fontSize=17, leading=22, textColor=blue, spaceAfter=10),
        2: ParagraphStyle("h2", fontName=bold, fontSize=13.5, leading=18, textColor=blue, spaceBefore=10, spaceAfter=6),
        3: ParagraphStyle("h3", fontName=bold, fontSize=11.5, leading=15, spaceBefore=6, spaceAfter=4),
    }

    def on_page(c, d):
        c.saveState()
        c.setFont(reg, 8)
        c.setFillColor(colors.grey)
        c.drawString(2 * cm, A4[1] - 1.2 * cm, f"{cfg['BANK']} – Tài liệu công khai dành cho khách hàng")
        c.drawString(2 * cm, 1.1 * cm, f"Hotline {cfg['HOTLINE']} | {cfg['WEBSITE']} | Hiệu lực từ {cfg['EFFECTIVE_DATE']}")
        c.drawRightString(A4[0] - 2 * cm, 1.1 * cm, f"Trang {d.page}")
        c.restoreState()

    story = []
    width = A4[0] - 4 * cm
    for b in blocks:
        if b[0] == "h":
            story.append(Paragraph(_pdf_inline(b[2]), hs[b[1]]))
        elif b[0] == "p":
            story.append(Paragraph(_pdf_inline(b[1]), body))
        elif b[0] in ("ul", "ol"):
            items = [ListItem(Paragraph(_pdf_inline(x), body), leftIndent=14) for x in b[1]]
            story.append(
                ListFlowable(
                    items,
                    bulletType="1" if b[0] == "ol" else "bullet",
                    start="1" if b[0] == "ol" else "•",
                    bulletFontName=reg,
                    leftIndent=14,
                )
            )
        elif b[0] == "table" and len(b[1][0]) >= 3:
            items = [ListItem(Paragraph(_pdf_inline(x), body), leftIndent=14) for x in table_rows_as_sentences(b[1])]
            story.append(ListFlowable(items, bulletType="bullet", start="•", bulletFontName=reg, leftIndent=14))
        elif b[0] == "table":
            rows = b[1]
            ncol = max(len(r) for r in rows)
            data = [
                [Paragraph(_pdf_inline(strip_md(r[i]) if i < len(r) else ""), cellb if ri == 0 else cell) for i in range(ncol)]
                for ri, r in enumerate(rows)
            ]
            t = Table(data, colWidths=[width / ncol] * ncol, repeatRows=1)
            t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), blue),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9DB3C8")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EEF3F8")]),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story += [t, Spacer(1, 8)]
    SimpleDocTemplate(
        str(path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
        title=meta.get("title", ""), author=cfg["BANK"],
    ).build(story, onFirstPage=on_page, onLaterPages=on_page)


# ---------------------------------------------------------------- main
def fill(text: str, cfg: dict) -> str:
    missing = set(re.findall(r"\{([A-Z_]+)\}", text)) - set(cfg)
    if missing:
        raise SystemExit(f"Thiếu khóa trong bank_config.json: {', '.join(sorted(missing))}")
    return re.sub(r"\{([A-Z_]+)\}", lambda m: cfg[m.group(1)], text)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "ngan_hang")
    ap.add_argument("--config", type=Path, default=HERE / "bank_config.json")
    ap.add_argument("--format", choices=["auto", "all", "pdf", "docx", "txt"], default="auto")
    args = ap.parse_args()

    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.glob("*"):
        if old.suffix.lower() in {".pdf", ".docx", ".txt"}:
            old.unlink()

    fonts = None
    for src in sorted((HERE / "content").glob("*.md")):
        meta, blocks = parse(fill(src.read_text(encoding="utf-8"), cfg))
        fmt = args.format if args.format != "auto" else meta.get("format", "txt")
        fmts = ["pdf", "docx", "txt"] if fmt == "all" else [fmt]
        for f in fmts:
            dst = args.out / f"{src.stem}.{f}"
            if f == "txt":
                write_txt(meta, blocks, dst)
            elif f == "docx":
                write_docx(meta, blocks, dst, cfg)
            else:
                fonts = fonts or _register_fonts()
                write_pdf(meta, blocks, dst, cfg, fonts)
            print(f"  ✓ {dst.relative_to(ROOT) if dst.is_relative_to(ROOT) else dst}")
    print(f"Xong. Ngân hàng: {cfg['BANK']} ({cfg['BANK_SHORT']})")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
