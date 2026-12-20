"""Hybrid search (dense + BM25) trên Qdrant."""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore

from app.config import Settings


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
        limit = self.settings.retrieval_top_k if k is None else k
        if not query.strip() or limit <= 0:
            return []
        results = self.store.similarity_search_with_score(query.strip(), k=limit)
        return [ScoredDoc(doc=d, hybrid_score=float(s)) for d, s in results]
