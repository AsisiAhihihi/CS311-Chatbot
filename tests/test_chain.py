import logging
from contextvars import Context

from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage

from app.chain import RAGPipeline, detect_question_language, format_context, to_messages
from app.prompts import ANSWER_PROMPT, NOT_FOUND_EN, NOT_FOUND_VI
from app.retriever import ScoredDoc


class StubRetriever:
    def __init__(self, docs: list[ScoredDoc]):
        self.docs = docs
        self.queries: list[str] = []
        self.ks: list[int | None] = []

    def search(self, query, k=None):
        self.queries.append(query)
        self.ks.append(k)
        return list(self.docs)[: k or len(self.docs)]


def _doc(text, source="a.txt", page=None):
    meta = {"source": source, "chunk_index": 0}
    if page:
        meta["page"] = page
    return ScoredDoc(doc=Document(page_content=text, metadata=meta), hybrid_score=0.5)


def test_detect_question_language():
    assert detect_question_language("Quy trình nghỉ phép thế nào?") == "vi"
    assert detect_question_language("How many days of annual leave do employees get?") == "en"


def test_to_messages_trims_history():
    history = []
    for i in range(10):
        history += [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}]
    msgs = to_messages(history, max_turns=2)
    assert [m.content for m in msgs] == ["q8", "a8", "q9", "a9"]
    assert isinstance(msgs[0], HumanMessage) and isinstance(msgs[1], AIMessage)
    assert to_messages(history, max_turns=0) == []


def test_format_context_includes_source_and_page():
    ctx = format_context([_doc("Nội dung A", "a.pdf", 3), _doc("Nội dung B", "b.txt")])
    assert "[1] (a.pdf, trang 3)" in ctx and "[2] (b.txt)" in ctx


def test_format_context_includes_effective_date():
    doc = _doc("Lãi suất 6,40%", "rates.txt")
    doc.doc.metadata["effective_date"] = "01/12/2026"
    assert "rates.txt, hiệu lực từ 01/12/2026" in format_context([doc])


def test_not_found_answers_in_question_language(settings):
    llm = GenericFakeChatModel(messages=iter([]))  # không được gọi
    p = RAGPipeline(settings, llm, StubRetriever([]))
    assert p.answer("Chính sách bảo hiểm ra sao?", []) == NOT_FOUND_VI
    assert p.last_trace.not_found
    assert p.answer("What is the insurance policy?", []) == NOT_FOUND_EN


def test_stream_with_history_rewrites_then_answers(settings, caplog):
    llm = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(content="Bước 2 của quy trình xin nghỉ phép là gì?"),
                AIMessage(content="Quản lý trực tiếp phê duyệt đơn trong 2 ngày làm việc."),
            ]
        )
    )
    retriever = StubRetriever([_doc("Bước 2: Quản lý trực tiếp phê duyệt đơn trong vòng 2 ngày.")])
    p = RAGPipeline(settings, llm, retriever)
    history = [
        {"role": "user", "content": "Quy trình xin nghỉ phép thế nào?"},
        {"role": "assistant", "content": "Gồm 3 bước..."},
    ]
    with caplog.at_level(logging.INFO, logger="app.chain"):
        tokens = list(p.stream("Thế còn bước 2?", history))

    assert len(tokens) > 1  # stream nhiều mảnh
    assert "".join(tokens) == "Quản lý trực tiếp phê duyệt đơn trong 2 ngày làm việc."
    assert retriever.queries == ["Bước 2 của quy trình xin nghỉ phép là gì?"]
    trace = p.last_trace
    assert trace.rewritten == retriever.queries[0]
    assert {"rewrite", "retrieve", "generate", "total"} <= set(trace.latency_ms)
    assert trace.selected[0]["hybrid"] == 0.5
    assert "rerank" not in trace.latency_ms
    assert any("chat_turn" in r.message for r in caplog.records)


def test_no_history_skips_rewrite(settings):
    llm = GenericFakeChatModel(messages=iter([AIMessage(content="Có 12 ngày phép năm.")]))
    retriever = StubRetriever([_doc("Mỗi nhân viên có 12 ngày phép năm.")])
    p = RAGPipeline(settings, llm, retriever)
    assert p.answer("Có bao nhiêu ngày phép năm?", []) == "Có 12 ngày phép năm."
    assert retriever.queries == ["Có bao nhiêu ngày phép năm?"]
    assert "rewrite" not in p.last_trace.latency_ms


def test_shared_pipeline_keeps_traces_per_session(settings):
    pipeline = RAGPipeline(settings, GenericFakeChatModel(messages=iter([])), StubRetriever([]))
    a, b = Context(), Context()
    assert a.run(pipeline.answer, "Fees?", []) == NOT_FOUND_EN
    assert b.run(pipeline.answer, "Phí thẻ?", []) == NOT_FOUND_VI
    assert a.run(lambda: pipeline.last_trace.question) == "Fees?"
    assert b.run(lambda: pipeline.last_trace.question) == "Phí thẻ?"
    assert pipeline.last_trace is None


def test_context_is_separate_from_system_instructions():
    marker = "untrusted document content"
    messages = ANSWER_PROMPT.format_messages(context=marker, history=[], question="Fees?")
    assert marker not in messages[0].content
    assert marker in messages[-2].content
    assert messages[-1].content == "Fees?"


def test_empty_rewrite_uses_original_question_and_records_tokens(settings):
    llm = GenericFakeChatModel(messages=iter([AIMessage(
        content=" ", usage_metadata={"input_tokens": 10, "output_tokens": 1, "total_tokens": 11}
    )]))
    retriever = StubRetriever([])
    pipeline = RAGPipeline(settings, llm, retriever)
    history = [{"role": "user", "content": "Visa"}, {"role": "assistant", "content": "Yes?"}]
    assert pipeline.answer("What about fees?", history) == NOT_FOUND_EN
    assert retriever.queries == ["What about fees?"]
    assert pipeline.last_trace.usage == {"rewrite": {"input": 10, "output": 1}}
    assert pipeline.last_trace.cost_usd > 0
