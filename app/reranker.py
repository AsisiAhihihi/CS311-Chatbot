"""Rerank: chấm lại các chunk ứng viên bằng cross-encoder rồi giữ những chunk liên quan nhất.

Hybrid search (dense + BM25) mã hóa câu hỏi và chunk RIÊNG RẼ nên chỉ xếp hạng thô. Cross-encoder
đọc cặp (câu hỏi, chunk) CÙNG LÚC nên phân biệt sắc thái tốt hơn, ví dụ "tiết kiệm thường"
và "chứng chỉ tiền gửi" cùng kỳ hạn 12 tháng.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from app.config import Settings
from app.retriever import ScoredDoc

logger = logging.getLogger(__name__)


def _sigmoid(logit: float) -> float:
    """Điểm liên quan 0–1, tránh tràn exp ngay cả với logit âm rất lớn."""
    if not math.isfinite(logit):
        raise ValueError("Model rerank trả về logit không hữu hạn")
    z = math.exp(-abs(logit))
    return 1 / (1 + z) if logit >= 0 else z / (1 + z)


class CrossEncoder(Protocol):
    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """Điểm liên quan 0–1 cho từng (query, text), cùng thứ tự với texts."""
        ...


class FastEmbedCrossEncoder:
    """Cross-encoder chạy local bằng ONNX (FastEmbed), không cần torch hay GPU."""

    def __init__(self, model_name: str) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        logger.info("Đang tải model rerank %s", model_name)
        self.model = TextCrossEncoder(model_name=model_name)

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        logits = self.model.rerank(query, list(texts))
        return [_sigmoid(float(x)) for x in logits]


class Reranker:
    def __init__(self, encoder: CrossEncoder, top_n: int, score_threshold: float) -> None:
        self.encoder = encoder
        self.top_n = top_n
        self.score_threshold = score_threshold

    def rerank(self, query: str, docs: list[ScoredDoc]) -> list[ScoredDoc]:
        """Sắp xếp lại theo điểm rerank, bỏ chunk dưới ngưỡng, giữ tối đa top_n chunk."""
        if not docs:
            return []
        scores = self.encoder.score(query, [d.doc.page_content for d in docs])
        scored = [
            replace(d, rerank_score=s) for d, s in zip(docs, scores, strict=True)
            if self.score_threshold <= s <= 1.0
        ]
        scored.sort(key=lambda d: d.rerank_score, reverse=True)
        return scored[: self.top_n]


def build_reranker(settings: Settings) -> Reranker | None:
    if not settings.rerank_enabled:
        return None
    return Reranker(
        FastEmbedCrossEncoder(settings.rerank_model),
        top_n=settings.retrieval_top_k,
        score_threshold=settings.rerank_score_threshold,
    )
