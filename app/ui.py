"""Giao diện chatbot Streamlit cho trợ lý ảo TeachBank RAG."""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.chain import RAGPipeline, build_pipeline  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.logging_utils import setup_logging  # noqa: E402
from app.prompts import BANK_NAME, HOTLINE  # noqa: E402
from app.vectorstore import count_chunks, make_client  # noqa: E402

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
LOGO_PATH = STATIC_DIR / "logo.svg"
LOGO_ICON_PATH = STATIC_DIR / "logo-icon.svg"
USER_AVATAR_PATH = STATIC_DIR / "avatar-user.svg"

SUGGESTED_QUESTIONS: list[tuple[str, str]] = [
    ("Tài khoản", "Mở tài khoản online bị giới hạn giao dịch bao nhiêu?"),
    ("Lãi suất", "Lãi suất tiết kiệm online kỳ hạn 12 tháng là bao nhiêu?"),
    ("Thẻ", "Tôi bị mất thẻ thì phải làm gì?"),
    ("Khoản vay", "Vay mua nhà được vay tối đa bao nhiêu và trong bao lâu?"),
    ("Phí dịch vụ", "Chuyển tiền trong ứng dụng có mất phí không?"),
    ("English", "How can a foreign customer open an account at TeachBank?"),
]

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)api[_\- ]?key\s*[:=]\s*\S+"),
    re.compile(r"https?://[^/\s:@]+:[^/\s@]+@[^\s]+"),
)


@dataclass(frozen=True)
class SystemStatus:
    """Trạng thái kết nối và cấu hình hiển thị an toàn trên giao diện."""

    api_key_configured: bool
    qdrant_ok: bool
    chunk_count: int | None
    qdrant_message: str
    chat_model: str
    embedding_model: str
    collection: str
    rerank_enabled: bool
    rerank_model: str
    retrieval_top_k: int
    max_history_turns: int


def sanitize_message(text: str, settings: Settings | None = None) -> str:
    """Loại bỏ API key và thông tin kết nối nhạy cảm khỏi thông báo."""
    cleaned = text
    if settings is not None:
        secrets = sorted(
            (v for v in (settings.openai_api_key, settings.qdrant_api_key, settings.qdrant_url) if v),
            key=len,
            reverse=True,
        )
        for secret in secrets:
            cleaned = cleaned.replace(secret, "[ĐÃ ẨN]")
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[ĐÃ ẨN]", cleaned)
    return cleaned


def friendly_error_message(exc: Exception, settings: Settings | None = None) -> str:
    """Chuyển ngoại lệ thành thông báo tiếng Việt thân thiện, không lộ thông tin nhạy cảm."""
    raw = f"{type(exc).__name__}: {exc}".lower()
    if isinstance(exc, ValueError) and ("collection" in raw or "bm25" in raw or "cosine" in raw):
        return (
            "Cấu hình collection Qdrant không khớp với mô hình embedding hiện tại. "
            "Vui lòng kiểm tra cấu hình hoặc nạp lại dữ liệu vào collection mới."
        )
    if any(k in raw for k in ("authenticationerror", "invalid_api_key", "incorrect api key", "401")):
        return (
            "Không thể xác thực với dịch vụ mô hình AI. "
            "Vui lòng kiểm tra lại cấu hình khóa API trong tệp `.env`."
        )
    if any(k in raw for k in ("ratelimiterror", "insufficient_quota", "rate limit", "429")):
        return (
            "Dịch vụ mô hình AI đang tạm quá tải hoặc đã hết hạn mức sử dụng. "
            "Vui lòng thử lại sau ít phút."
        )
    if any(
        k in raw
        for k in (
            "qdrant",
            "unexpectedresponse",
            "connection refused",
            "connecterror",
            "failed to establish a new connection",
            "name or service not known",
            "nodename nor servname",
        )
    ):
        return (
            "Không thể kết nối tới cơ sở dữ liệu tri thức Qdrant. "
            "Vui lòng kiểm tra dịch vụ Qdrant đã khởi chạy và sẵn sàng chưa."
        )
    if any(k in raw for k in ("timeout", "timed out", "apitimeouterror", "apiconnectionerror")):
        return (
            "Kết nối tới dịch vụ AI bị gián đoạn hoặc quá thời gian chờ. "
            "Vui lòng thử gửi lại câu hỏi."
        )
    return (
        "Đã xảy ra sự cố khi xử lý yêu cầu. "
        "Vui lòng thử lại sau hoặc kiểm tra nhật ký hệ thống."
    )


def format_sources(selected: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Gom nhóm và chuẩn hóa nguồn trích dẫn từ trace.selected (giữ tên tài liệu, trang, ngày hiệu lực)."""
    if not selected:
        return []
    grouped: dict[tuple[str, Any, Any], dict[str, Any]] = {}
    for item in selected:
        source = str(item.get("source") or "").strip()
        if not source:
            continue
        page = item.get("page")
        effective_date = item.get("effective_date")
        key = (source, page, effective_date)
        score = item.get("rerank") if item.get("rerank") is not None else item.get("hybrid")
        if key not in grouped:
            grouped[key] = {
                "source": source,
                "page": page,
                "effective_date": effective_date,
                "chunks": 1,
                "score": score,
            }
        else:
            grouped[key]["chunks"] += 1
            prev_score = grouped[key]["score"]
            if score is not None and (prev_score is None or score > prev_score):
                grouped[key]["score"] = score
    return list(grouped.values())


def format_source_label(src: dict[str, Any]) -> str:
    """Định dạng một dòng hiển thị nguồn kèm số trang và ngày hiệu lực khi có."""
    parts = [f"**{src['source']}**"]
    if src.get("page") is not None:
        parts.append(f"Trang {src['page']}")
    if src.get("effective_date"):
        parts.append(f"Hiệu lực từ {src['effective_date']}")
    if src.get("chunks", 1) > 1:
        parts.append(f"{src['chunks']} đoạn trích")
    return " · ".join(parts)


def check_system_status(settings: Settings) -> SystemStatus:
    """Kiểm tra trạng thái cấu hình OpenAI và kết nối Qdrant an toàn."""
    api_ok = bool(settings.openai_api_key)
    qdrant_ok = False
    chunk_count: int | None = None
    qdrant_msg = "Chưa kiểm tra"
    try:
        client = make_client(settings, timeout=5)
        chunk_count = count_chunks(client, settings.qdrant_collection)
        qdrant_ok = True
        if chunk_count > 0:
            qdrant_msg = f"Đã kết nối ({chunk_count} đoạn tri thức)"
        else:
            qdrant_msg = "Đã kết nối nhưng collection đang trống"
    except Exception as exc:
        logger.warning("Không kiểm tra được trạng thái Qdrant (%s)", type(exc).__name__)
        qdrant_msg = "Không kết nối được tới Qdrant"

    return SystemStatus(
        api_key_configured=api_ok,
        qdrant_ok=qdrant_ok,
        chunk_count=chunk_count,
        qdrant_message=qdrant_msg,
        chat_model=settings.openai_chat_model,
        embedding_model=settings.openai_embedding_model,
        collection=settings.qdrant_collection,
        rerank_enabled=settings.rerank_enabled,
        rerank_model=settings.rerank_model,
        retrieval_top_k=settings.retrieval_top_k,
        max_history_turns=settings.max_history_turns,
    )


@st.cache_resource(show_spinner="Đang khởi tạo trợ lý ảo TeachBank...")
def _cached_pipeline() -> RAGPipeline:
    settings = get_settings()
    setup_logging(settings)
    return build_pipeline(settings)


def _get_pipeline(settings: Settings) -> RAGPipeline:
    """Lấy pipeline RAG; hỗ trợ ghi đè trong session_state khi chạy kiểm thử."""
    custom_factory = st.session_state.get("_pipeline_factory")
    if callable(custom_factory):
        return custom_factory(settings)
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY chưa được cấu hình")
    return _cached_pipeline()


def _load_settings() -> tuple[Settings | None, str | None]:
    """Đọc cấu hình ứng dụng an toàn; trả về thông báo thân thiện nếu lỗi."""
    try:
        settings = get_settings()
        setup_logging(settings)
        return settings, None
    except Exception as exc:
        logger.error("Lỗi đọc cấu hình (%s)", type(exc).__name__)
        return (
            None,
            "Cấu hình môi trường chưa hợp lệ. Vui lòng kiểm tra lại tệp `.env` "
            "(ví dụ CHUNK_OVERLAP phải nhỏ hơn CHUNK_SIZE và các giá trị số hợp lệ).",
        )


def _inject_styles() -> None:
    st.markdown(
        """
        <style>
        .block-container {
            max-width: 920px;
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
        }
        .tb-hero {
            background: linear-gradient(135deg, #F3F8FF 0%, #FFFFFF 65%, #FFF6EE 100%);
            border: 1px solid #DCE8FF;
            border-radius: 16px;
            padding: 1.25rem 1.4rem;
            margin-bottom: 1rem;
        }
        .tb-hero h1 {
            color: #16213E;
            font-size: 1.55rem;
            margin: 0 0 0.35rem 0;
            line-height: 1.3;
        }
        .tb-hero p {
            color: #364152;
            font-size: 0.96rem;
            margin: 0;
            line-height: 1.55;
        }
        .tb-badge {
            display: inline-block;
            background: #E8F1FF;
            color: #0A6BFF;
            font-weight: 600;
            font-size: 0.78rem;
            padding: 0.2rem 0.6rem;
            border-radius: 999px;
            margin-bottom: 0.55rem;
        }
        .tb-notice {
            background: #FFF8F1;
            border-left: 4px solid #FF9A4D;
            border-radius: 8px;
            padding: 0.75rem 0.95rem;
            color: #4A3728;
            font-size: 0.88rem;
            margin-bottom: 1rem;
        }
        .tb-status-pill {
            display: inline-block;
            padding: 0.18rem 0.55rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
        }
        .tb-ok { background: #E6F6EC; color: #137333; }
        .tb-warn { background: #FEF3C7; color: #92400E; }
        .tb-err { background: #FEE2E2; color: #B91C1C; }
        @media (max-width: 768px) {
            .block-container {
                padding-top: 0.85rem;
                padding-left: 0.85rem;
                padding-right: 0.85rem;
            }
            .tb-hero {
                padding: 1rem;
            }
            .tb-hero h1 {
                font-size: 1.3rem;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _init_session() -> None:
    if "messages" not in st.session_state:
        st.session_state["messages"] = []
    if "pending_prompt" not in st.session_state:
        st.session_state["pending_prompt"] = None


def _reset_conversation() -> None:
    st.session_state["messages"] = []
    st.session_state["pending_prompt"] = None


def _avatar_for(role: str) -> str:
    if role == "assistant" and LOGO_ICON_PATH.exists():
        return str(LOGO_ICON_PATH)
    if role == "user" and USER_AVATAR_PATH.exists():
        return str(USER_AVATAR_PATH)
    return "🤖" if role == "assistant" else "🧑"


def _render_sources(sources: list[dict[str, Any]], meta: dict[str, Any] | None = None) -> None:
    if not sources:
        return
    with st.expander(f"Nguồn tham khảo ({len(sources)})", expanded=False):
        for src in sources:
            st.markdown(f"- {format_source_label(src)}")
        if meta and meta.get("total_ms"):
            st.caption(f"Thời gian phản hồi: {meta['total_ms'] / 1000:.2f}s")


def _render_sidebar(status: SystemStatus | None, config_error: str | None) -> None:
    with st.sidebar:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), width=190)
        else:
            st.subheader(BANK_NAME)
        st.caption("Trợ lý ảo tra cứu tài liệu ngân hàng (dữ liệu học thuật giả lập)")

        if st.button("Hội thoại mới", key="new_chat_sidebar", use_container_width=True, type="primary"):
            _reset_conversation()
            st.rerun()

        st.markdown("### Trạng thái hệ thống")
        if config_error:
            st.error(config_error)
            return
        assert status is not None

        if status.qdrant_ok and (status.chunk_count or 0) > 0:
            st.markdown(
                f'<span class="tb-status-pill tb-ok">Qdrant: Sẵn sàng</span>',
                unsafe_allow_html=True,
            )
            st.caption(status.qdrant_message)
        elif status.qdrant_ok:
            st.markdown(
                f'<span class="tb-status-pill tb-warn">Qdrant: Chưa có dữ liệu</span>',
                unsafe_allow_html=True,
            )
            st.caption(status.qdrant_message)
        else:
            st.markdown(
                f'<span class="tb-status-pill tb-err">Qdrant: Lỗi kết nối</span>',
                unsafe_allow_html=True,
            )
            st.caption(status.qdrant_message)

        if status.api_key_configured:
            st.markdown(
                f'<span class="tb-status-pill tb-ok">OpenAI API: Đã cấu hình</span>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f'<span class="tb-status-pill tb-err">OpenAI API: Thiếu khóa</span>',
                unsafe_allow_html=True,
            )

        st.markdown("### Cấu hình hiện tại")
        st.markdown(
            f"- **Mô hình trả lời:** `{status.chat_model}`\n"
            f"- **Mô hình embedding:** `{status.embedding_model}`\n"
            f"- **Collection Qdrant:** `{status.collection}`\n"
            f"- **Rerank:** {'Bật (`' + status.rerank_model + '`)' if status.rerank_enabled else 'Tắt'}\n"
            f"- **Top-K / Lịch sử:** `{status.retrieval_top_k}` đoạn · `{status.max_history_turns}` lượt"
        )

        st.markdown("### Lưu ý sử dụng")
        st.caption(
            f"Lịch sử chỉ lưu trong phiên trình duyệt hiện tại (tải lại trang sẽ xóa). "
            f"Không cung cấp mật khẩu, mã PIN, OTP hay số thẻ. Hotline giả lập: {HOTLINE}."
        )


def _render_welcome(disabled: bool) -> None:
    st.markdown(
        f"""
        <div class="tb-hero">
            <span class="tb-badge">Trợ lý ảo {BANK_NAME} · RAG Hybrid + Rerank</span>
            <h1>Xin chào! Mình có thể hỗ trợ gì cho bạn?</h1>
            <p>
                Hỏi đáp nhanh về tài khoản thanh toán, thẻ ngân hàng, biểu lãi suất tiết kiệm,
                khoản vay cá nhân, biểu phí, chuyển tiền và ngân hàng số dựa trên bộ tài liệu mẫu
                của {BANK_NAME} (hỗ trợ cả tiếng Việt và tiếng Anh).
            </p>
        </div>
        <div class="tb-notice">
            <strong>Lưu ý:</strong> {BANK_NAME} là dữ liệu ngân hàng giả lập cho mục đích học tập.
            Chatbot chỉ tra cứu thông tin, không thực hiện giao dịch và <strong>không bao giờ</strong>
            yêu cầu mật khẩu, mã PIN, OTP hay mã CVV.
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown("**Câu hỏi gợi ý**")
    cols = st.columns(2)
    for idx, (category, question) in enumerate(SUGGESTED_QUESTIONS):
        with cols[idx % 2]:
            if st.button(
                f"{category}: {question}",
                key=f"suggested_{idx}",
                use_container_width=True,
                disabled=disabled,
            ):
                st.session_state["pending_prompt"] = question
                st.rerun()


def _handle_question(question: str, settings: Settings) -> None:
    """Chạy pipeline dạng streaming, lưu lịch sử và nguồn trích dẫn vào session_state."""
    clean_q = question.strip()
    if not clean_q:
        return

    # Lịch sử gửi sang pipeline chỉ gồm các lượt hợp lệ trước câu hỏi hiện tại.
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in st.session_state["messages"]
        if m.get("role") in {"user", "assistant"} and not m.get("is_error")
    ]

    st.session_state["messages"].append({"role": "user", "content": clean_q})
    with st.chat_message("user", avatar=_avatar_for("user")):
        st.markdown(clean_q)

    with st.chat_message("assistant", avatar=_avatar_for("assistant")):
        try:
            pipeline = _get_pipeline(settings)
            streamed = st.write_stream(pipeline.stream(clean_q, history))
            answer_text = streamed if isinstance(streamed, str) else "".join(str(x) for x in streamed)
            if not answer_text.strip():
                answer_text = (
                    f"Xin lỗi, mình chưa nhận được nội dung phản hồi. "
                    f"Vui lòng thử lại hoặc liên hệ tổng đài {BANK_NAME} {HOTLINE}."
                )
                st.markdown(answer_text)
            trace = getattr(pipeline, "last_trace", None)
            sources = format_sources(getattr(trace, "selected", None))
            meta: dict[str, Any] = {}
            if trace is not None:
                latency = getattr(trace, "latency_ms", None) or {}
                if "total" in latency:
                    meta["total_ms"] = latency["total"]
                meta["not_found"] = bool(getattr(trace, "not_found", False))
            _render_sources(sources, meta)
            st.session_state["messages"].append(
                {
                    "role": "assistant",
                    "content": answer_text,
                    "sources": sources,
                    "meta": meta,
                }
            )
        except Exception as exc:
            logger.error("Lỗi khi trả lời câu hỏi (%s)", type(exc).__name__)
            err_msg = sanitize_message(friendly_error_message(exc, settings), settings)
            st.error(err_msg)
            st.session_state["messages"].append(
                {
                    "role": "assistant",
                    "content": err_msg,
                    "sources": [],
                    "is_error": True,
                }
            )


def main() -> None:
    page_icon = str(LOGO_ICON_PATH) if LOGO_ICON_PATH.exists() else "🏦"
    st.set_page_config(
        page_title=f"{BANK_NAME} — Trợ lý ảo RAG",
        page_icon=page_icon,
        layout="centered",
        initial_sidebar_state="auto",
    )
    _inject_styles()
    _init_session()

    settings, config_error = _load_settings()
    status = check_system_status(settings) if settings is not None else None
    _render_sidebar(status, config_error)

    # Thanh tiêu đề gọn khi đã có hội thoại (thuận tiện bấm Hội thoại mới trên điện thoại).
    if st.session_state["messages"]:
        header_col, action_col = st.columns([4, 1.6])
        with header_col:
            st.markdown(f"### Trợ lý ảo {BANK_NAME}")
        with action_col:
            if st.button("Hội thoại mới", key="new_chat_top", use_container_width=True):
                _reset_conversation()
                st.rerun()

    # Hiển thị cảnh báo cấu hình hoặc dịch vụ rõ ràng ở vùng chính.
    service_blocked = False
    if config_error:
        st.error(config_error)
        service_blocked = True
    elif status is not None:
        if not status.api_key_configured:
            st.error(
                "Chưa cấu hình khóa API OpenAI (`OPENAI_API_KEY`). "
                "Vui lòng bổ sung vào tệp `.env` rồi khởi động lại ứng dụng."
            )
            service_blocked = True
        if not status.qdrant_ok:
            st.error(
                "Không thể kết nối tới dịch vụ Qdrant. "
                "Vui lòng đảm bảo Qdrant đang chạy trước khi đặt câu hỏi."
            )
            service_blocked = True
        elif (status.chunk_count or 0) == 0:
            st.warning(
                f"Collection `{status.collection}` trên Qdrant hiện chưa có dữ liệu. "
                "Hãy chạy lệnh nạp tài liệu `python -m app.ingest --path data/` trước khi hỏi đáp."
            )

    if not st.session_state["messages"]:
        _render_welcome(disabled=service_blocked)
    else:
        for msg in st.session_state["messages"]:
            with st.chat_message(msg["role"], avatar=_avatar_for(msg["role"])):
                if msg.get("is_error"):
                    st.error(msg["content"])
                else:
                    st.markdown(msg["content"])
                if msg["role"] == "assistant" and msg.get("sources"):
                    _render_sources(msg["sources"], msg.get("meta"))

    pending = st.session_state.pop("pending_prompt", None)
    user_input = st.chat_input(
        "Nhập câu hỏi về sản phẩm, lãi suất, phí hoặc thủ tục của TeachBank...",
        disabled=service_blocked,
    )
    prompt_to_run = pending or user_input
    if prompt_to_run and settings is not None and not service_blocked:
        _handle_question(prompt_to_run, settings)


if __name__ == "__main__":
    main()
