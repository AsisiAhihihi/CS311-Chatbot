"""Hybrid search (dense + BM25) trên Qdrant."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore

from app.config import Settings

logger = logging.getLogger(__name__)


@dataclass
class ScoredDoc:
    doc: Document
    hybrid_score: float
    rerank_score: float | None = None  # chỉ có khi bật rerank


class HybridRetriever:
    def __init__(self, store: QdrantVectorStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings

    def search(self, query: str, k: int | None = None) -> list[ScoredDoc]:
        """Hybrid search, trả về k chunk (mặc định top_k) kèm điểm fusion RRF, cao nhất trước."""
        results = self.store.similarity_search_with_score(
            query, k=k or self.settings.retrieval_top_k
        )
        return [ScoredDoc(doc=d, hybrid_score=float(s)) for d, s in results]
