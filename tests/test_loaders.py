import unicodedata
from pathlib import Path

import pytest

from langchain_core.documents import Document

from app.loaders import clean_text, detect_language, iter_files, load_file, split_documents
from tests.conftest import FIXTURES


def test_clean_text_normalizes_nfc_and_whitespace():
    decomposed = unicodedata.normalize("NFD", "Nghỉ   phép\n\n\n\nnăm ")
    out = clean_text(decomposed)
    assert out == "Nghỉ phép\n\nnăm"
    assert unicodedata.is_normalized("NFC", out)


def test_load_txt_utf8():
    docs = load_file(FIXTURES / "quy_trinh_nghi_phep.txt")
    assert len(docs) == 1
    assert "Bước 1" in docs[0].page_content
    assert docs[0].metadata == {"source": "quy_trinh_nghi_phep.txt"}


def test_load_docx(tmp_path: Path, make_docx):
    path = make_docx(tmp_path / "chinh_sach.docx", ["Chính sách làm việc từ xa", "Tối đa 2 ngày/tuần."])
    docs = load_file(path, source="hr/chinh_sach.docx")
    assert len(docs) == 1
    assert "Tối đa 2 ngày/tuần." in docs[0].page_content
    assert docs[0].metadata["source"] == "hr/chinh_sach.docx"


def test_load_pdf_pages_start_at_one(tmp_path: Path, make_pdf):
    path = make_pdf(tmp_path / "handbook.pdf", ["Remote work policy page", "Expense policy page"])
    docs = load_file(path)
    assert [d.metadata["page"] for d in docs] == [1, 2]
    assert "Expense policy" in docs[1].page_content


def test_unsupported_extension(tmp_path: Path):
    p = tmp_path / "a.xlsx"
    p.write_bytes(b"x")
    with pytest.raises(ValueError):
        load_file(p)


def test_split_documents_metadata():
    docs = load_file(FIXTURES / "quy_trinh_nghi_phep.txt")
    chunks = split_documents(docs, doc_id="abc", chunk_size=120, chunk_overlap=10)
    assert len(chunks) > 1
    assert [c.metadata["chunk_index"] for c in chunks] == list(range(len(chunks)))
    for c in chunks:
        assert c.metadata["doc_id"] == "abc"
        assert c.metadata["source"] == "quy_trinh_nghi_phep.txt"
        assert c.metadata["language"] in {"vi", "en", "other"}
        assert len(c.page_content) <= 120


def test_effective_date_is_carried_to_rate_chunks():
    text = (
        "BIỂU LÃI SUẤT\n\nÁp dụng từ ngày 01/12/2026 cho khách hàng cá nhân.\n\n"
        "1. Tiết kiệm thường\n\n- Kỳ hạn: 12 tháng; Lãi suất: 6,20%"
    )
    docs = [Document(page_content=text, metadata={"source": "rates.txt"})]
    chunks = split_documents(docs, doc_id="rates", chunk_size=300, chunk_overlap=0)
    rate_chunk = next(c for c in chunks if c.metadata.get("section") == "1. Tiết kiệm thường")
    assert rate_chunk.metadata["effective_date"] == "01/12/2026"


def test_detect_language():
    assert detect_language("Nhân viên tạo đơn xin nghỉ phép trên hệ thống trước ba ngày làm việc") == "vi"
    assert detect_language("Employees must submit the leave request three working days in advance") == "en"


def test_iter_files_filters_extensions(tmp_path: Path):
    (tmp_path / "sub").mkdir()
    for name in ["a.txt", "b.pdf", "sub/c.docx", "d.png", "e.md"]:
        (tmp_path / name).write_bytes(b"x")
    names = [p.relative_to(tmp_path).as_posix() for p in iter_files(tmp_path)]
    assert names == ["a.txt", "b.pdf", "sub/c.docx"]


def test_split_documents_adds_section_headers():
    text = (
        "BIỂU LÃI SUẤT\n=====\n\n1. Tiết kiệm thường\n\n- Kỳ hạn: 12 tháng; Lãi suất: 6,20\n\n"
        "2. Chứng chỉ tiền gửi\n\n- Kỳ hạn: 12 tháng; Lãi suất: 6,80\n\n"
        "3. Bước làm\n\n1. Đăng nhập ứng dụng.\n2. Chọn Tiết kiệm."
    )
    docs = [Document(page_content=text, metadata={"source": "lai_suat.txt"})]
    chunks = split_documents(docs, doc_id="x", chunk_size=500, chunk_overlap=0)
    assert [c.metadata["section"] for c in chunks] == [
        "1. Tiết kiệm thường",
        "2. Chứng chỉ tiền gửi",
        "3. Bước làm",  # bước đánh số kết thúc bằng dấu chấm không bị nhận là tiêu đề
    ]
    assert chunks[1].page_content.startswith("BIỂU LÃI SUẤT › 2. Chứng chỉ tiền gửi\n\n")
    assert "6,80" in chunks[1].page_content and "6,20" not in chunks[1].page_content


def test_split_documents_faq_one_pair_per_chunk():
    text = "FAQ\n\nTiết kiệm\n\nHỏi: A? Đáp: một.\n\nHỏi: B? Đáp: hai.\n\nThẻ\n\nHỏi: C? Đáp: ba."
    docs = [Document(page_content=text, metadata={"source": "faq.txt"})]
    chunks = split_documents(docs, doc_id="x", chunk_size=500, chunk_overlap=0)
    assert [c.page_content for c in chunks] == [
        "FAQ › Tiết kiệm\n\nHỏi: A? Đáp: một.",
        "FAQ › Tiết kiệm\n\nHỏi: B? Đáp: hai.",
        "FAQ › Thẻ\n\nHỏi: C? Đáp: ba.",
    ]


def test_split_documents_strips_repeated_pdf_headers():
    pages = [
        Document(page_content=f"Công ty X – Tài liệu nội bộ\nTrang {i}\n{body}", metadata={"source": "a.pdf", "page": i})
        for i, body in [(1, "Sổ tay\n1. Giới thiệu\nNội dung một"), (2, "2. Quy định\nNội dung hai")]
    ]
    chunks = split_documents(pages, doc_id="x", chunk_size=500, chunk_overlap=0)
    assert [(c.metadata["section"], c.metadata["page"]) for c in chunks] == [
        ("1. Giới thiệu", 1),
        ("2. Quy định", 2),
    ]
    assert all("Trang" not in c.page_content for c in chunks)
