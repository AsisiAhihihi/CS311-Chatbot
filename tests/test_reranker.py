"""Rerank: dùng cross-encoder giả (chấm theo số từ trùng), không tải model thật."""

import re
from unittest.mock import Mock

import pytest
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from app.chain import RAGPipeline
from app.prompts import NO_RELEVANT_CONTEXT, NOT_FOUND_VI
from app.reranker import FastEmbedCrossEncoder, Reranker, build_reranker
from app.retriever import ScoredDoc
from tests.test_chain import StubRetriever


class OverlapEncoder:
    """Điểm = tỉ lệ từ của câu hỏi xuất hiện trong chunk."""

    def __init__(self):
        self.calls = 0

    def score(self, query, texts):
        self.calls += 1
        q = set(re.findall(r"\w+", query.lower()))
        return [len(q & set(re.findall(r"\w+", t.lower()))) / len(q) for t in texts]


def _sd(text, hybrid, idx):
    meta = {"source": "lai_suat.txt", "chunk_index": idx}
    return ScoredDoc(doc=Document(page_content=text, metadata=meta), hybrid_score=hybrid)


CANDIDATES = [
    _sd("Chứng chỉ tiền gửi 12 tháng: 6,0%/năm", 0.9, 0),  # hybrid xếp đầu nhưng sai sản phẩm
    _sd("Thẻ Visa Platinum hạn mức 200 triệu", 0.8, 1),
    _sd("Tiết kiệm thường kỳ hạn 12 tháng lãi suất 5,2%/năm", 0.7, 2),
    _sd("Tiết kiệm online kỳ hạn 12 tháng lãi suất 5,5%/năm", 0.6, 3),
]
QUERY = "lãi suất tiết kiệm thường kỳ hạn 12 tháng"


def test_rerank_reorders_and_keeps_top_n():
    out = Reranker(OverlapEncoder(), top_n=2, score_threshold=0.0).rerank(QUERY, CANDIDATES)
    assert [d.doc.metadata["chunk_index"] for d in out] == [2, 3]
    assert out[0].rerank_score == 1.0
    assert out[0].hybrid_score == 0.7  # giữ nguyên điểm hybrid để log
    assert CANDIDATES[2].rerank_score is None  # không sửa danh sách đầu vào


def test_rerank_threshold_drops_irrelevant_chunks():
    out = Reranker(OverlapEncoder(), top_n=5, score_threshold=0.5).rerank(QUERY, CANDIDATES)
    assert [d.doc.metadata["chunk_index"] for d in out] == [2, 3]  # 0 và 1 dưới ngưỡng
    assert all(d.rerank_score >= 0.5 for d in out)


def test_build_reranker_disabled_returns_none(settings):
    settings.rerank_enabled = False
    assert build_reranker(settings) is None
    retriever = StubRetriever(CANDIDATES)
    llm = GenericFakeChatModel(messages=iter([AIMessage(content="Đã tìm thấy.")]))
    pipeline = RAGPipeline(settings, llm, retriever, build_reranker(settings))
    assert pipeline.answer(QUERY, []) == "Đã tìm thấy."
    assert retriever.ks == [settings.retrieval_top_k]
    assert [d["chunk"] for d in pipeline.last_trace.selected] == [0, 1, 2]
    assert "rerank" not in pipeline.last_trace.latency_ms


def test_fastembed_scores_and_threshold_ties():
    encoder = FastEmbedCrossEncoder.__new__(FastEmbedCrossEncoder)
    encoder.model = Mock()
    encoder.model.rerank.return_value = iter([0, -1000, 1000, 0])
    reranker = Reranker(encoder, top_n=3, score_threshold=0.5)
    assert reranker.rerank(QUERY, []) == []
    encoder.model.rerank.assert_not_called()
    docs = reranker.rerank(QUERY, CANDIDATES)
    assert [d.rerank_score for d in docs] == [1.0, 0.5, 0.5]
    assert [d.doc.metadata["chunk_index"] for d in docs] == [2, 0, 3]
    encoder.model.rerank.return_value = iter([float("nan")])
    with pytest.raises(ValueError, match="logit"):
        encoder.score(QUERY, ["test"])


def test_pipeline_fetches_candidates_then_reranks(settings):
    settings.rerank_candidates = 4
    encoder = OverlapEncoder()
    retriever = StubRetriever(CANDIDATES)
    llm = GenericFakeChatModel(messages=iter([AIMessage(content="Lãi suất là 5,2%/năm.")]))
    reranker = Reranker(encoder, top_n=settings.retrieval_top_k, score_threshold=0.5)
    p = RAGPipeline(settings, llm, retriever, reranker)

    assert p.answer(QUERY, []) == "Lãi suất là 5,2%/năm."
    assert retriever.ks == [4]  # lấy rerank_candidates ứng viên, không phải top_k
    trace = p.last_trace
    assert trace.candidates == 4
    assert [d["chunk"] for d in trace.selected] == [2, 3]
    assert trace.selected[0]["rerank"] == 1.0 and trace.selected[0]["hybrid"] == 0.7
    assert trace.contexts[0].startswith("Tiết kiệm thường")
    assert {"retrieve", "rerank", "generate"} <= set(trace.latency_ms)


class RecordingLLM(GenericFakeChatModel):
    """LLM giả ghi lại system prompt của lần gọi cuối."""

    last_system: str = ""

    def _stream(self, messages, *args, **kwargs):
        self.last_system = messages[0].content
        yield from super()._stream(messages, *args, **kwargs)


def test_all_candidates_below_threshold_answers_with_empty_context(settings):
    llm = RecordingLLM(messages=iter([AIMessage(content="Xin lỗi, mình chưa có thông tin này.")]))
    reranker = Reranker(OverlapEncoder(), top_n=3, score_threshold=0.5)
    p = RAGPipeline(settings, llm, StubRetriever(CANDIDATES), reranker)
    assert p.answer("Giá vàng SJC hôm nay bao nhiêu?", []) == "Xin lỗi, mình chưa có thông tin này."
    assert p.last_trace.not_found and p.last_trace.candidates == 4
    assert p.last_trace.contexts == []
    assert NO_RELEVANT_CONTEXT in llm.last_system
    assert "Visa Platinum" not in llm.last_system  # chunk dưới ngưỡng không lọt vào prompt


def test_no_candidates_skips_reranker(settings):
    encoder = OverlapEncoder()
    p = RAGPipeline(
        settings, GenericFakeChatModel(messages=iter([])), StubRetriever([]),
        Reranker(encoder, top_n=3, score_threshold=0.0),
    )
    assert p.answer("Câu hỏi bất kỳ?", []) == NOT_FOUND_VI
    assert encoder.calls == 0 and "rerank" not in p.last_trace.latency_ms
