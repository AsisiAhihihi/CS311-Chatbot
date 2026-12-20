"""Pipeline RAG có nhớ hội thoại: rewrite câu hỏi → hybrid retrieve → rerank → trả lời (stream)."""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.config import Settings
from app.logging_utils import estimate_cost
from app.prompts import (
    ANSWER_PROMPT,
    NO_RELEVANT_CONTEXT,
    NOT_FOUND_EN,
    NOT_FOUND_VI,
    REWRITE_PROMPT,
)
from app.reranker import Reranker
from app.retriever import HybridRetriever, ScoredDoc

logger = logging.getLogger(__name__)

VI_CHARS = re.compile(
    r"[ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ]", re.IGNORECASE
)


def detect_question_language(text: str) -> str:
    """'vi' hoặc 'en'. Dấu tiếng Việt là tín hiệu tin cậy hơn langdetect với câu ngắn."""
    if VI_CHARS.search(text):
        return "vi"
    try:
        from langdetect import DetectorFactory, detect

        DetectorFactory.seed = 0
        return "en" if detect(text) == "en" else "vi"
    except Exception:
        return "vi"


def to_messages(history: list[dict[str, str]], max_turns: int) -> list[BaseMessage]:
    """Chuyển lịch sử [{role, content}] thành messages, chỉ giữ max_turns lượt gần nhất."""
    recent = history[-max_turns * 2 :] if max_turns > 0 else []
    msgs: list[BaseMessage] = []
    for m in recent:
        cls = HumanMessage if m["role"] == "user" else AIMessage
        msgs.append(cls(content=m["content"]))
    return msgs


def format_context(docs: list[ScoredDoc]) -> str:
    parts = []
    for i, sd in enumerate(docs, 1):
        meta = sd.doc.metadata
        loc = meta.get("source", "?")
        if meta.get("page"):
            loc += f", trang {meta['page']}"
        if meta.get("effective_date"):
            loc += f", hiệu lực từ {meta['effective_date']}"
        parts.append(f"[{i}] ({loc})\n{sd.doc.page_content}")
    return "\n\n---\n\n".join(parts)


@dataclass
class TurnTrace:
    """Thông tin của một lượt chat, dùng để log."""

    question: str
    rewritten: str = ""
    candidates: int = 0  # số chunk hybrid search trả về (trước rerank)
    selected: list[dict[str, Any]] = field(default_factory=list)
    contexts: list[str] = field(default_factory=list)  # nội dung chunk đưa vào prompt (cho eval)
    latency_ms: dict[str, float] = field(default_factory=dict)
    usage: dict[str, dict[str, int]] = field(default_factory=dict)
    cost_usd: float = 0.0
    not_found: bool = False


def _doc_info(sd: ScoredDoc) -> dict[str, Any]:
    info = {
        "source": sd.doc.metadata.get("source"),
        "page": sd.doc.metadata.get("page"),
        "chunk": sd.doc.metadata.get("chunk_index"),
        "hybrid": round(sd.hybrid_score, 4),
    }
    if sd.rerank_score is not None:
        info["rerank"] = round(sd.rerank_score, 4)
    return info


def _usage(msg: Any) -> dict[str, int]:
    um = getattr(msg, "usage_metadata", None) or {}
    return {"input": int(um.get("input_tokens", 0)), "output": int(um.get("output_tokens", 0))}


class RAGPipeline:
    def __init__(
        self,
        settings: Settings,
        llm: BaseChatModel,
        retriever: HybridRetriever,
        reranker: Reranker | None = None,
    ) -> None:
        self.settings = settings
        self.llm = llm
        self.retriever = retriever
        self.reranker = reranker
        self.rewrite_chain = REWRITE_PROMPT | llm
        self.answer_chain = ANSWER_PROMPT | llm
        self.last_trace: TurnTrace | None = None

    def rewrite(self, question: str, history: list[BaseMessage], trace: TurnTrace) -> str:
        if not history:
            return question
        t0 = time.perf_counter()
        msg = self.rewrite_chain.invoke({"history": history, "question": question})
        trace.latency_ms["rewrite"] = (time.perf_counter() - t0) * 1000
        trace.usage["rewrite"] = _usage(msg)
        rewritten = str(msg.content).strip()
        return rewritten or question

    def retrieve(self, query: str, trace: TurnTrace) -> list[ScoredDoc]:
        """Hybrid search; nếu bật rerank thì lấy nhiều ứng viên hơn rồi để cross-encoder lọc."""
        k = self.settings.rerank_candidates if self.reranker else self.settings.retrieval_top_k
        t0 = time.perf_counter()
        docs = self.retriever.search(query, k=k)
        trace.latency_ms["retrieve"] = (time.perf_counter() - t0) * 1000
        trace.candidates = len(docs)
        if self.reranker is None or not docs:
            return docs
        t0 = time.perf_counter()
        docs = self.reranker.rerank(query, docs)
        trace.latency_ms["rerank"] = (time.perf_counter() - t0) * 1000
        return docs

    def stream(self, question: str, history: list[dict[str, str]]) -> Iterator[str]:
        """Sinh câu trả lời theo từng token. Trace lưu ở self.last_trace sau khi chạy xong."""
        trace = TurnTrace(question=question)
        self.last_trace = trace
        t_start = time.perf_counter()
        try:
            msgs = to_messages(history, self.settings.max_history_turns)
            query = self.rewrite(question, msgs, trace)
            trace.rewritten = query

            selected = self.retrieve(query, trace)
            trace.selected = [_doc_info(s) for s in selected]
            trace.contexts = [s.doc.page_content for s in selected]

            if not selected:
                trace.not_found = True
                if trace.candidates == 0:  # collection rỗng: trả câu có sẵn, không gọi LLM
                    lang = detect_question_language(question)
                    yield NOT_FOUND_EN if lang == "en" else NOT_FOUND_VI
                    return
                # Reranker loại hết chunk: vẫn gọi LLM với CONTEXT trống để nó chào hỏi /
                # tự giới thiệu được, còn câu hỏi nghiệp vụ thì từ chối theo quy tắc 2.

            t0 = time.perf_counter()
            final_chunk = None
            for chunk in self.answer_chain.stream(
                {
                    "history": msgs,
                    "question": question,
                    "context": format_context(selected) if selected else NO_RELEVANT_CONTEXT,
                }
            ):
                final_chunk = chunk if final_chunk is None else final_chunk + chunk
                if chunk.content:
                    yield str(chunk.content)
            trace.latency_ms["generate"] = (time.perf_counter() - t0) * 1000
            trace.usage["answer"] = _usage(final_chunk)
        finally:
            trace.latency_ms["total"] = (time.perf_counter() - t_start) * 1000
            model = self.settings.openai_chat_model
            trace.cost_usd = sum(
                estimate_cost(self.settings, model, u["input"], u["output"])
                for u in trace.usage.values()
            )
            self._log(trace)

    def answer(self, question: str, history: list[dict[str, str]]) -> str:
        """Bản không stream (dùng cho eval)."""
        return "".join(self.stream(question, history))

    @staticmethod
    def _log(trace: TurnTrace) -> None:
        payload = {
            "question": trace.question,
            "rewritten": trace.rewritten,
            "not_found": trace.not_found,
            "candidates": trace.candidates,
            "latency_ms": {k: round(v, 1) for k, v in trace.latency_ms.items()},
            "tokens": trace.usage,
            "cost_usd": round(trace.cost_usd, 6),
            "selected": trace.selected,
        }
        logger.info("chat_turn %s", json.dumps(payload, ensure_ascii=False))


def build_pipeline(settings: Settings) -> RAGPipeline:
    """Khởi tạo pipeline thật (OpenAI + Qdrant)."""
    from langchain_openai import ChatOpenAI

    from app.reranker import build_reranker
    from app.vectorstore import (
        ensure_collection,
        make_client,
        make_embeddings,
        make_sparse_embeddings,
        make_vectorstore,
    )

    client = make_client(settings)
    embeddings = make_embeddings(settings)
    ensure_collection(client, settings, embeddings)
    store = make_vectorstore(client, settings, embeddings, make_sparse_embeddings(settings))
    llm = ChatOpenAI(
        model=settings.openai_chat_model,
        temperature=settings.llm_temperature,
        api_key=settings.openai_api_key or None,
        max_retries=settings.openai_max_retries,
        stream_usage=True,
    )
    return RAGPipeline(settings, llm, HybridRetriever(store, settings), build_reranker(settings))
