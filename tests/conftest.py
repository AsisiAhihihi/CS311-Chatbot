"""Fixture dùng chung: Qdrant in-memory + embeddings giả, không gọi OpenAI thật."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_qdrant.sparse_embeddings import SparseEmbeddings, SparseVector
from qdrant_client import QdrantClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


class FakeSparseEmbeddings(SparseEmbeddings):
    """Sparse 'BM25' giả: mỗi từ → 1 chỉ số hash, giá trị = tần suất."""

    @staticmethod
    def _vec(text: str) -> SparseVector:
        counts: dict[int, float] = {}
        for tok in re.findall(r"\w+", text.lower()):
            idx = int(hashlib.md5(tok.encode()).hexdigest()[:7], 16)
            counts[idx] = counts.get(idx, 0.0) + 1.0
        if not counts:
            counts = {0: 0.0}
        return SparseVector(indices=list(counts), values=list(counts.values()))

    def embed_documents(self, texts: list[str]) -> list[SparseVector]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> SparseVector:
        return self._vec(text)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        openai_api_key="test-key",
        openai_embedding_model="fake-embedding",
        qdrant_url=":memory:",
        qdrant_collection="test_docs",
        chunk_size=200,
        chunk_overlap=20,
        retrieval_top_k=3,
        log_dir=tmp_path / "logs",
    )


@pytest.fixture
def client() -> QdrantClient:
    return QdrantClient(location=":memory:")


@pytest.fixture
def embeddings() -> DeterministicFakeEmbedding:
    return DeterministicFakeEmbedding(size=32)


@pytest.fixture
def sparse() -> FakeSparseEmbeddings:
    return FakeSparseEmbeddings()


@pytest.fixture
def make_docx():
    def _make(path: Path, paragraphs: list[str]) -> Path:
        from docx import Document

        d = Document()
        for p in paragraphs:
            d.add_paragraph(p)
        d.save(path)
        return path

    return _make


@pytest.fixture
def make_pdf():
    def _make(path: Path, pages: list[str]) -> Path:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        c = canvas.Canvas(str(path), pagesize=A4)
        for text in pages:
            for i, line in enumerate(text.splitlines()):
                c.drawString(72, 750 - 16 * i, line)
            c.showPage()
        c.save()
        return path

    return _make
