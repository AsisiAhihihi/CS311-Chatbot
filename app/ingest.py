"""CLI nạp tài liệu vào Qdrant.

Ví dụ:
    python -m app.ingest --path data/
    python -m app.ingest --path data/ --recreate
"""

from __future__ import annotations

import argparse
import logging
import os
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore
from langchain_qdrant.sparse_embeddings import SparseEmbeddings
from qdrant_client import QdrantClient

from app.config import Settings, get_settings
from app.loaders import file_hash, iter_files, load_file, split_documents
from app.logging_utils import count_tokens, estimate_cost, setup_logging
from app.vectorstore import (
    count_chunks,
    ensure_collection,
    make_client,
    make_embeddings,
    make_sparse_embeddings,
    make_vectorstore,
)

logger = logging.getLogger(__name__)

POINT_NAMESPACE = uuid.UUID("6f1c3a52-6d0e-4c1b-9a7e-3b1f2a9d8e10")


@dataclass
class IngestReport:
    added_files: list[str] = field(default_factory=list)
    updated_files: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    removed_files: list[str] = field(default_factory=list)
    failed_files: list[str] = field(default_factory=list)
    chunks_written: int = 0
    embedding_tokens: int = 0


def _path_id(path: Path) -> str:
    """Định danh đường dẫn tuyệt đối mà không ghi đường dẫn máy chủ vào payload."""
    return str(uuid.uuid5(POINT_NAMESPACE, os.path.normcase(str(path))))


@dataclass
class _IndexedFile:
    source: str
    directories: list[str]
    chunk_count: int | None
    doc_ids: set[str] = field(default_factory=set)
    point_ids: set[str | int] = field(default_factory=set)

    @property
    def doc_id(self) -> str | None:
        # Không bỏ qua bản ghi dở dang hoặc còn lẫn hai phiên bản sau khi bị ngắt.
        if self.chunk_count is not None and self.chunk_count != len(self.point_ids):
            return None
        return next(iter(self.doc_ids)) if len(self.doc_ids) == 1 else None


def _indexed_files(client: QdrantClient, collection: str) -> dict[str, _IndexedFile]:
    result: dict[str, _IndexedFile] = {}
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection,
            limit=1000,
            offset=offset,
            with_payload=[
                "metadata.source", "metadata.doc_id", "metadata.source_id",
                "metadata.source_dirs", "metadata.chunk_count",
            ],
            with_vectors=False,
        )
        for p in points:
            meta = (p.payload or {}).get("metadata", {})
            if not (source := meta.get("source")):
                continue
            key = meta.get("source_id") or f"legacy:{source}"
            if key not in result:
                result[key] = _IndexedFile(source, meta.get("source_dirs", []), meta.get("chunk_count"))
            result[key].point_ids.add(p.id)
            result[key].doc_ids.add(meta.get("doc_id", ""))
        if offset is None:
            return result


def existing_doc_ids(client: QdrantClient, collection: str) -> dict[str, str]:
    """Map source → doc_id. Thêm định danh khi trùng tên giữa các thư mục gốc."""
    files = _indexed_files(client, collection)
    counts = Counter(f.source for f in files.values())
    return {
        (f.source if counts[f.source] == 1 else f"{key}/{f.source}"): f.doc_id or ""
        for key, f in files.items()
    }


def _write_chunks(
    store: QdrantVectorStore, chunks: list[Document], old_ids: set[str | int]
) -> None:
    """Ghi đủ phiên bản mới trước khi xóa các điểm cũ của riêng file này."""
    meta = chunks[0].metadata
    version = f"{meta['source_id']}:{meta['doc_id']}"
    ids = [str(uuid.uuid5(POINT_NAMESPACE, f"{version}:{i}")) for i in range(len(chunks))]
    new_ids = set(ids)
    try:
        written = store.add_documents(chunks, ids=ids, batch_size=64)
        if set(written) != new_ids:
            raise RuntimeError("Chưa ghi đủ chunk")
    except Exception:
        # Một số batch có thể đã ghi thành công. Giữ nguyên mọi điểm có từ trước.
        if rollback := new_ids - old_ids:
            store.client.delete(store.collection_name, points_selector=list(rollback), wait=True)
        raise

    # Nếu xóa lỗi, giữ bản mới vì có thể máy chủ đã xóa bản cũ nhưng mất phản hồi.
    # Lần nạp tiếp theo nhận ra hai phiên bản và thử dọn lại.
    if stale := old_ids - new_ids:
        store.client.delete(store.collection_name, points_selector=list(stale), wait=True)


def ingest(
    path: Path,
    settings: Settings,
    client: QdrantClient,
    embeddings: Embeddings,
    sparse_embeddings: SparseEmbeddings,
    recreate: bool = False,
    prune: bool = False,
) -> IngestReport:
    """Nạp tài liệu idempotent: bỏ qua file không đổi, thay chunk của file đã đổi."""
    report = IngestReport()
    # Quét xong trước khi sửa collection. Lỗi đường dẫn không phải là thư mục trống.
    # Giữ đường dẫn trước khi thay bằng liên kết, không đi theo đích của liên kết.
    path = Path(os.path.abspath(path))
    excluded: set[Path] = set()
    files = iter_files(path, excluded=excluded)
    if path in excluded:
        raise ValueError(f"Không nạp trực tiếp liên kết hoặc reparse point: {path}")
    is_directory = path.is_dir()
    root = path if is_directory else path.parent
    ensure_collection(client, settings, embeddings, recreate=recreate)
    store = make_vectorstore(client, settings, embeddings, sparse_embeddings)
    collection = settings.qdrant_collection
    known = _indexed_files(client, collection)
    legacy_sources = {
        os.path.normcase(old.source) for key, old in known.items() if key.startswith("legacy:")
    }
    seen_sources: set[str] = set()

    for file in files:
        source_id = _path_id(file)
        seen_sources.add(source_id)
        previous = known.get(source_id)
        source = previous.source if previous else file.relative_to(root).as_posix()
        try:
            # Tên cũ có thể tương đối với bất cứ thư mục cha nào. Hash trùng cũng
            # không chứng minh file thuộc cùng thư mục gốc.
            if previous is None and legacy_sources and any(
                os.path.normcase(file.relative_to(parent).as_posix()) in legacy_sources
                for parent in file.parents
            ):
                raise ValueError(f"Không xác định được thư mục gốc của dữ liệu cũ: {source}")
            doc_id = file_hash(file)
            if previous and previous.doc_id == doc_id:
                report.skipped_files.append(source)
                logger.info("Bỏ qua (không đổi): %s", source)
                continue

            docs = load_file(file, source=source, expected_hash=doc_id)
            chunks = split_documents(docs, doc_id, settings.chunk_size, settings.chunk_overlap)
            if not chunks:
                logger.warning("Không trích được nội dung: %s", source)
                report.failed_files.append(source)
                continue

            # Cùng file dù quét từ thư mục cha, thư mục con hay đường dẫn file.
            directories = [_path_id(parent) for parent in file.parents]
            for chunk in chunks:
                chunk.metadata.update(
                    source_id=source_id, source_dirs=directories, chunk_count=len(chunks)
                )
            tokens = sum(
                count_tokens(c.page_content, settings.openai_embedding_model) for c in chunks
            )
            _write_chunks(store, chunks, previous.point_ids if previous else set())
            if previous:
                report.updated_files.append(source)
            else:
                report.added_files.append(source)
            report.chunks_written += len(chunks)
            report.embedding_tokens += tokens
            logger.info("Đã nạp %s: %d chunk", source, len(chunks))
        except Exception as exc:
            logger.error("Lỗi khi nạp %s (%s)", source, type(exc).__name__)
            report.failed_files.append(source)

    if prune and is_directory and not report.failed_files:
        scope = _path_id(root)
        excluded_ids = {_path_id(item) for item in excluded}
        for key, old in sorted(known.items(), key=lambda item: item[1].source):
            if key.startswith("legacy:") or key in seen_sources or scope not in old.directories:
                continue
            if key in excluded_ids or excluded_ids.intersection(old.directories):
                continue
            try:
                client.delete(collection, points_selector=list(old.point_ids), wait=True)
                report.removed_files.append(old.source)
                logger.info("Đã xóa tài liệu không còn tồn tại: %s", old.source)
            except Exception as exc:
                logger.error("Lỗi khi xóa %s (%s)", old.source, type(exc).__name__)
                report.failed_files.append(old.source)

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Nạp tài liệu PDF/DOCX/TXT vào Qdrant")
    parser.add_argument("--path", type=Path, default=Path("data"), help="Thư mục hoặc file nguồn")
    parser.add_argument("--recreate", action="store_true", help="Xóa và tạo lại collection")
    parser.add_argument(
        "--prune", action="store_true",
        help="Xóa file không còn trong thư mục sau khi nạp thành công (bỏ qua nếu --path là file)",
    )
    args = parser.parse_args()

    settings = get_settings()
    setup_logging(settings)
    if not settings.openai_api_key:
        raise SystemExit("Thiếu OPENAI_API_KEY trong .env")
    if not args.path.exists():
        raise SystemExit(f"Không tìm thấy đường dẫn: {args.path}")

    client = make_client(settings)
    start = time.perf_counter()
    report = ingest(
        args.path,
        settings,
        client,
        make_embeddings(settings),
        make_sparse_embeddings(settings),
        recreate=args.recreate,
        prune=args.prune,
    )
    elapsed = time.perf_counter() - start
    cost = estimate_cost(settings, settings.openai_embedding_model, report.embedding_tokens, 0)

    logger.info(
        "Hoàn tất trong %.1fs | mới: %d, cập nhật: %d, bỏ qua: %d, xóa: %d, lỗi: %d | "
        "chunk ghi: %d | token embedding ~%d (~$%.4f) | tổng chunk trong collection: %d",
        elapsed,
        len(report.added_files),
        len(report.updated_files),
        len(report.skipped_files),
        len(report.removed_files),
        len(report.failed_files),
        report.chunks_written,
        report.embedding_tokens,
        cost,
        count_chunks(client, settings.qdrant_collection),
    )
    if report.failed_files:
        logger.warning("File lỗi: %s", ", ".join(report.failed_files))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
