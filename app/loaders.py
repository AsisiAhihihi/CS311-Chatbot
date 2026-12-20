"""Đọc, làm sạch và chia nhỏ tài liệu PDF / DOCX / TXT."""

from __future__ import annotations

import hashlib
import re
import stat
import unicodedata
from datetime import datetime
from io import BytesIO
from os import stat_result
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}
EFFECTIVE_DATE = re.compile(
    r"(?:^|\|)[ \t]*(?:áp dụng từ(?: ngày)?|(?:có )?hiệu lực từ(?: ngày)?|ngày hiệu lực"
    r"|effective (?:date|from))\s*:?\s+(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE | re.MULTILINE,
)


def file_hash(path: Path) -> str:
    """Hash SHA-256 nội dung file, dùng làm doc_id."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def clean_text(text: str) -> str:
    """Chuẩn hóa Unicode NFC (quan trọng với tiếng Việt) và bỏ khoảng trắng thừa."""
    text = unicodedata.normalize("NFC", text.removeprefix("\ufeff").replace("\x00", ""))
    text = re.sub(r"\r\n?|\u2028|\u2029", "\n", text)
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def detect_language(text: str) -> str:
    """Trả về 'vi', 'en' hoặc 'other'."""
    try:
        from langdetect import DetectorFactory, detect

        DetectorFactory.seed = 0
        lang = detect(text[:2000])
    except Exception:
        return "other"
    return lang if lang in {"vi", "en"} else "other"


def load_file(
    path: Path, source: str | None = None, *, expected_hash: str | None = None
) -> list[Document]:
    """Đọc 1 file thành danh sách Document (PDF: mỗi trang 1 Document).

    `source` là tên hiển thị khi trích dẫn (mặc định: tên file).
    """
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Định dạng không hỗ trợ: {path.name}")
    # Kiểm tra và phân tích cùng một bản dữ liệu, không mở lại file sau khi kiểm tra.
    data = path.read_bytes()
    if expected_hash is not None and hashlib.sha256(data).hexdigest() != expected_hash:
        raise ValueError(f"File đã thay đổi trong khi đọc: {path.name}")
    pages: list[tuple[str, int | None]]  # (nội dung, số trang bắt đầu từ 1)
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(data))
        pages = [(page.extract_text() or "", i) for i, page in enumerate(reader.pages, 1)]
    elif ext == ".docx":
        import docx2txt

        pages = [(docx2txt.process(BytesIO(data)) or "", None)]
    else:
        pages = [(data.decode("utf-8-sig"), None)]

    docs: list[Document] = []
    for text, page in pages:
        content = clean_text(text)
        if not content:
            continue
        meta: dict[str, object] = {"source": source or path.name}
        if page is not None:
            meta["page"] = page
        docs.append(Document(page_content=content, metadata=meta))
    if date := _effective_date(docs):
        for doc in docs:
            doc.metadata["effective_date"] = date
    return docs


# ---------------- Chunking theo cấu trúc ----------------
# Dòng đầu trang lặp lại trong tài liệu công khai (PDF/DOCX) — không phải nội dung.
BOILERPLATE_PATTERNS = [
    re.compile(r"^Ngân hàng TMCP .+Tài liệu công khai", re.IGNORECASE),
    re.compile(r"^Hotline .+(?:Trang \d+|Hiệu lực từ \d{2}/\d{2}/\d{4})$", re.IGNORECASE),
]
PAGE_NUMBER = re.compile(r"^(?:Trang|Page) \d+(?:\s*(?:/|of)\s*\d+)?$", re.IGNORECASE)
UNDERLINE = re.compile(r"^[=\-_~*]{3,}$")
NUMBERED_HEADING = re.compile(r"^(?P<num>\d{1,2}|[A-ZĐ])\.\s+(?P<text>\S.{0,90})$")
QA_PARAGRAPH = re.compile(r"^(Hỏi|Q)\s*:", re.IGNORECASE)
END_PUNCT = ".;,:!"
PATH_SEP = " › "


def _is_boilerplate(line: str) -> bool:
    return any(p.search(line) for p in BOILERPLATE_PATTERNS)


def _is_title(line: str) -> bool:
    return (
        0 < len(line) <= 150 and line[-1] not in END_PUNCT
        and not NUMBERED_HEADING.match(line) and not EFFECTIVE_DATE.match(line)
    )


def _effective_date(docs: list[Document]) -> str | None:
    """Chỉ dùng ngày ở đầu tài liệu (có thể sau tiêu đề) hoặc chân trang mẫu."""
    dates: set[str] = set()
    for index, doc in enumerate(docs):
        in_intro = index == 0
        first_line = True
        for line in doc.page_content.splitlines():
            line = line.strip()
            if _is_boilerplate(line):
                dates.update(EFFECTIVE_DATE.findall(line))
                continue
            if not in_intro or not line or UNDERLINE.fullmatch(line) or PAGE_NUMBER.fullmatch(line):
                continue
            if match := EFFECTIVE_DATE.match(line):
                dates.add(match.group(1))
            elif not first_line or not _is_title(line):
                in_intro = False
            first_line = False
    if len(dates) != 1:
        return None
    value = dates.pop()
    try:
        datetime.strptime(value, "%d/%m/%Y" if "/" in value else "%Y-%m-%d")
    except ValueError:
        return None
    return value


def _strip_page_headers(pages: list[list[str]]) -> list[list[str]]:
    """Chỉ bỏ tiêu đề lặp cạnh số trang, không so khớp các dòng trong thân bài."""
    repeated_header = len(pages) > 1 and all(
        len(lines) > 2 and lines[0] == pages[0][0] and PAGE_NUMBER.fullmatch(lines[1])
        for lines in pages
    )
    out = []
    for lines in pages:
        kept = [
            line for i, line in enumerate(lines)
            if not (i == 0 and repeated_header)
            and not (i in (0, 1, 2, len(lines) - 1) and PAGE_NUMBER.fullmatch(line))
            and not _is_boilerplate(line)
        ]
        out.append(kept)
    return out


def _numbered_heading(line: str, last: dict[str, int]) -> tuple[str, str] | None:
    """Nhận diện "1. Tiêu đề" / "C. Tiêu đề". Trả về (cấp, số thứ tự) hoặc None.

    Để không nhầm với bước đánh số ("1. Đăng nhập ứng dụng."), tiêu đề không được kết
    thúc bằng dấu câu và phải đúng thứ tự (số sau = số trước + 1).
    """
    m = NUMBERED_HEADING.match(line)
    if not m or line.rstrip()[-1] in END_PUNCT:
        return None
    num = m.group("num")
    if num.isdigit():
        level, value = "number", int(num)
    else:
        level, value = "letter", ord(num) - ord("A") + 1
    if value != last.get(level, 0) + 1:
        return None
    last[level] = value
    if level == "letter":
        last["number"] = 0  # mục chữ mới → đánh số lại từ 1
    return level, line.strip()


def _plain_heading(lines: list[str], i: int) -> bool:
    """Tiêu đề không đánh số: một dòng ngắn đứng riêng thành đoạn (vd "Tiết kiệm" trong FAQ)."""
    line = lines[i].strip()
    alone = (i == 0 or not lines[i - 1].strip()) and (i + 1 >= len(lines) or not lines[i + 1].strip())
    return (
        alone
        and 0 < len(line) <= 60
        and line[0].isupper()
        and line[-1] not in END_PUNCT + "?"
        and not re.search(r"[\d:;•]", line)
        and not line.startswith(("-", "•"))
    )


def _sections(docs: list[Document]) -> tuple[str, list[dict]]:
    """Tách theo mục và trang. Trả về (tên tài liệu, [{path, page, text}]).

    Tiêu đề không đánh số chỉ nhận ở file .txt: với DOCX/PDF, mỗi ô bảng cũng thành một
    dòng ngắn đứng riêng ("Miễn phí", "Thời gian"...) nên dễ nhận nhầm.
    """
    allow_plain = str(docs[0].metadata.get("source", "")).lower().endswith(".txt")
    pages = _strip_page_headers([d.page_content.split("\n") for d in docs])
    lines: list[tuple[str, int | None]] = [
        (ln, d.metadata.get("page")) for d, page_lines in zip(docs, pages) for ln in page_lines
    ]
    # Tên tài liệu = dòng có nội dung đầu tiên, nếu nó trông như tiêu đề và còn nội dung phía sau.
    title = ""
    while lines and not lines[0][0].strip():
        lines.pop(0)
    first = lines[0][0].strip() if lines else ""
    has_body = any(
        page == lines[0][1] and ln.strip() and not UNDERLINE.match(ln.strip())
        for ln, page in lines[1:]
    )
    if has_body and _is_title(first):
        title = lines.pop(0)[0].strip()
        while lines and (not lines[0][0].strip() or UNDERLINE.match(lines[0][0].strip())):
            lines.pop(0)

    texts = [ln for ln, _ in lines]
    sections: list[dict] = []
    path: dict[str, str] = {}
    last: dict[str, int] = {}
    current = {"path": "", "page": lines[0][1] if lines else None, "lines": []}

    def flush() -> None:
        text = "\n".join(current["lines"]).strip()
        if text:
            sections.append({"path": current["path"], "page": current["page"], "text": text})

    for i, (line, page) in enumerate(lines):
        # Sang trang mới vẫn giữ đường dẫn mục, nhưng không trộn nội dung hai trang.
        if page != current["page"]:
            flush()
            current = {"path": current["path"], "page": page, "lines": []}
        heading = _numbered_heading(line, last)
        if heading is None and allow_plain and i + 1 < len(lines) and _plain_heading(texts, i):
            heading = ("plain", line.strip())
            last.clear()
        if heading is None:
            current["lines"].append(line)
            continue
        flush()
        level, text = heading
        if level in ("plain", "letter"):
            path = {level: text}
        else:
            path = {k: v for k, v in path.items() if k != "number"} | {"number": text}
        current = {"path": PATH_SEP.join(path.values()), "page": page, "lines": []}
    flush()
    return title, sections


def split_documents(
    docs: list[Document], doc_id: str, chunk_size: int, chunk_overlap: int
) -> list[Document]:
    """Chia tài liệu (các Document của CÙNG một file) theo mục, gắn tiêu đề vào mỗi chunk.

    Mỗi chunk mở đầu bằng "Tên tài liệu › Mục" để chunk tự mô tả được nội dung (vd. bảng
    "Chứng chỉ tiền gửi" không bị nhầm với bảng tiết kiệm thường). Mục dài mới cắt nhỏ tiếp;
    mục dạng hỏi–đáp (FAQ) thì mỗi cặp hỏi–đáp là một chunk.
    Metadata: source, page (trang chứa nội dung, nếu có), section, doc_id, chunk_index, language.
    """
    if not docs:
        return []
    base_meta = {k: v for k, v in docs[0].metadata.items() if k != "page"}
    # Ngày hiệu lực thường nằm ở phần mở đầu, còn bảng lãi suất/phí ở các mục sau.
    # Gắn ngày cho từng chunk để câu trả lời không biến số liệu tham khảo thành mức "hiện tại".
    if "effective_date" not in base_meta and (date := _effective_date(docs)):
        base_meta["effective_date"] = date
    title, sections = _sections(docs)

    chunks: list[Document] = []
    for sec in sections:
        header = PATH_SEP.join(x for x in (title, sec["path"]) if x)
        header = header[: min(chunk_size // 2, max(0, chunk_size - 3))].rstrip()
        prefix = f"{header}\n\n" if header else ""
        body_size = chunk_size - len(prefix)
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=body_size,
            chunk_overlap=min(chunk_overlap, body_size // 4),
            separators=["\n\n", "\n", ". ", "; ", ", ", " ", ""],
        )
        paragraphs = [p.strip() for p in sec["text"].split("\n\n") if p.strip()]
        if paragraphs and sum(bool(QA_PARAGRAPH.match(p)) for p in paragraphs) >= len(paragraphs) / 2:
            pieces = [piece for p in paragraphs for piece in splitter.split_text(p)]
        else:
            pieces = splitter.split_text(sec["text"])
        for piece in pieces:
            meta = dict(base_meta)
            if sec["page"] is not None:
                meta["page"] = sec["page"]
            if sec["path"]:
                meta["section"] = sec["path"]
            chunks.append(Document(page_content=prefix + piece, metadata=meta))

    for i, chunk in enumerate(chunks):
        chunk.metadata.update(
            {"doc_id": doc_id, "chunk_index": i, "language": detect_language(chunk.page_content)}
        )
    return chunks


def _is_link_or_reparse_point(info: stat_result) -> bool:
    # Junction và các reparse point khác trên Windows không nhất thiết là symlink.
    attrs = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def iter_files(root: Path, *, excluded: set[Path] | None = None) -> list[Path]:
    """Quét đệ quy, báo lỗi đọc và giữ đường dẫn gốc của liên kết để tránh xóa nhầm."""
    # lstat chỉ kiểm tra thành phần cuối. Kiểm tra từ gốc trước khi truy cập con.
    for parent in reversed(root.absolute().parents):
        if _is_link_or_reparse_point(parent.lstat()):
            raise ValueError(f"Không nạp qua liên kết hoặc reparse point: {parent}")

    files: list[Path] = []

    def visit(path: Path) -> None:
        info = path.lstat()
        if _is_link_or_reparse_point(info):
            if excluded is not None:
                excluded.add(path)
            return
        if stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                visit(child)
        elif stat.S_ISREG(info.st_mode) and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            files.append(path)

    visit(root)
    return sorted(files)
