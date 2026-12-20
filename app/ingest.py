"""CLI nạp tài liệu vào Qdrant.

Ví dụ:
    python -m app.ingest --path data/
    python -m app.ingest --path data/ --recreate
"""

from __future__ import annotations

import argparse
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.embeddings import Embeddings
from langchain_qdrant.sparse_embeddings import SparseEmbeddings
from qdrant_client import QdrantClient, models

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


def _source_filter(source: str) -> models.Filter:
    return models.Filter(
        must=[models.FieldCondition(key="metadata.source", match=models.MatchValue(value=source))]
    )


def existing_doc_ids(client: QdrantClient, collection: str) -> dict[str, str]:
    """Map source -> doc_id của các tài liệu đã có trong collection."""
    result: dict[str, str] = {}
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection,
            limit=1000,
            offset=offset,
            with_payload=["metadata.source", "metadata.doc_id"],
            with_vectors=False,
        )
        for p in points:
            meta = (p.payload or {}).get("metadata", {})
            if "source" in meta:
                result[meta["source"]] = meta.get("doc_id", "")
        if offset is None:
            return result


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
    ensure_collection(client, settings, embeddings, recreate=recreate)
    store = make_vectorstore(client, settings, embeddings, sparse_embeddings)
    collection = settings.qdrant_collection
    known = existing_doc_ids(client, collection)

    root = path if path.is_dir() else path.parent
    files = iter_files(path)
    seen_sources: set[str] = set()

    for file in files:
        source = file.relative_to(root).as_posix()
        seen_sources.add(source)
        try:
            doc_id = file_hash(file)
            if known.get(source) == doc_id:
                report.skipped_files.append(source)
                logger.info("Bỏ qua (không đổi): %s", source)
                continue

            docs = load_file(file, source=source)
            chunks = split_documents(docs, doc_id, settings.chunk_size, settings.chunk_overlap)
            if not chunks:
                logger.warning("Không trích được nội dung: %s", source)
                report.failed_files.append(source)
                continue

            if source in known:
                client.delete(collection, points_selector=_source_filter(source))
                report.updated_files.append(source)
            else:
                report.added_files.append(source)

            ids = [str(uuid.uuid5(POINT_NAMESPACE, f"{doc_id}:{c.metadata['chunk_index']}")) for c in chunks]
            store.add_documents(chunks, ids=ids, batch_size=64)
            report.chunks_written += len(chunks)
            report.embedding_tokens += sum(
                count_tokens(c.page_content, settings.openai_embedding_model) for c in chunks
            )
            logger.info("Đã nạp %s: %d chunk", source, len(chunks))
        except Exception:
            logger.exception("Lỗi khi nạp %s", source)
            report.failed_files.append(source)

    if prune:
        for source in sorted(set(known) - seen_sources):
            client.delete(collection, points_selector=_source_filter(source))
            report.removed_files.append(source)
            logger.info("Đã xóa tài liệu không còn tồn tại: %s", source)

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Nạp tài liệu PDF/DOCX/TXT vào Qdrant")
    parser.add_argument("--path", type=Path, default=Path("data"), help="Thư mục hoặc file nguồn")
    parser.add_argument("--recreate", action="store_true", help="Xóa và tạo lại collection")
    parser.add_argument(
        "--prune", action="store_true", help="Xóa chunk của các file không còn trong thư mục"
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


if __name__ == "__main__":
    main()
