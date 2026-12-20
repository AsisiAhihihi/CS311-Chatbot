"""Giao diện chat Streamlit.

Chạy: streamlit run app/ui.py
"""

from __future__ import annotations

import logging
import os
import sys
from contextlib import closing
from pathlib import Path

# Cho phép `streamlit run app/ui.py` import package `app`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

from app.chain import RAGPipeline, build_pipeline  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.logging_utils import setup_logging  # noqa: E402
from app.vectorstore import count_chunks, make_client  # noqa: E402

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
LOGO = str(STATIC_DIR / "logo.svg")
LOGO_ICON = str(STATIC_DIR / "logo-icon.svg")
AVATAR_USER = str(STATIC_DIR / "avatar-user.svg")
AVATARS = {"user": AVATAR_USER, "assistant": LOGO_ICON}

st.set_page_config(
    page_title="Trợ lý ảo TeachBank",
    page_icon=LOGO_ICON,
    layout="centered",
    initial_sidebar_state="collapsed",
)

# Câu hỏi gợi ý hiện ở màn hình trống (lấy từ tài liệu câu hỏi thường gặp).
SUGGESTED_QUESTIONS = [
    (":material/savings:", "Lãi suất tiết kiệm 12 tháng hiện nay là bao nhiêu?"),
    (":material/credit_card_off:", "Tôi bị mất thẻ, phải làm gì?"),
    (":material/local_atm:", "Rút tiền ATM ngân hàng khác có mất phí không?"),
    (":material/person_add:", "Mở tài khoản TeachBank có mất phí không?"),
    (":material/sync_alt:", "Chuyển tiền sang ngân hàng khác có mất phí không?"),
    (":material/shield:", "Làm sao nhận biết cuộc gọi lừa đảo?"),
]

# Phong cách "flat ink & block shadow" (docs/prompts/ui-style.md): phẳng, viền mực mảnh,
# bóng khối xanh không blur, cam làm điểm nhấn.
st.markdown(
    """
    <style>
    :root {
      --tb-bg: #F2F9FE; --tb-surface: #FFFFFF; --tb-ink: #16213E; --tb-ink-soft: #5B6785;
      --tb-blue: #0A6BFF; --tb-blue-tint: #E3EEFF; --tb-orange: #FF9A4D; --tb-orange-tint: #FFEBDC;
      --tb-line: 1.5px solid var(--tb-ink);
    }
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stSidebar"] { border-right: var(--tb-line); }

    /* Màn hình chào */
    .tb-hero { text-align: center; padding: 2.5rem 0 1.75rem; }
    .tb-hero svg { width: 76px; height: 76px; }
    .tb-hero h1 { color: var(--tb-ink); font-weight: 700; font-size: 2rem; margin: .75rem 0 .25rem; padding: 0; }
    .tb-hero [data-testid="stHeaderActionElements"] { display: none; }
    .tb-hero p { color: var(--tb-ink-soft); margin: 0; font-size: 1.05rem; }
    .tb-note { text-align: center; color: var(--tb-ink-soft); font-size: .8rem; margin-top: 1.25rem; }
    .tb-note b { color: var(--tb-ink); }

    /* Nút: thẻ trắng viền mực, bóng khối xanh; hover nhấc lên, nhấn ấn xuống */
    [data-testid="stButton"] button {
      height: 100%; min-height: 3.25rem; background: var(--tb-surface); color: var(--tb-ink);
      border: var(--tb-line); border-radius: 12px; box-shadow: 4px 4px 0 var(--tb-blue);
      transition: transform 120ms ease-out, box-shadow 120ms ease-out;
    }
    [data-testid="stButton"] button:hover {
      color: var(--tb-ink); border-color: var(--tb-ink); background: var(--tb-surface);
      transform: translate(-2px, -2px); box-shadow: 6px 6px 0 var(--tb-blue);
    }
    [data-testid="stButton"] button:active, [data-testid="stButton"] button:focus:not(:hover) {
      color: var(--tb-ink); border-color: var(--tb-ink); background: var(--tb-blue-tint);
    }
    [data-testid="stButton"] button:active { transform: translate(3px, 3px); box-shadow: 1px 1px 0 var(--tb-blue); }
    [data-testid="stButton"] button > div { overflow: visible; justify-content: flex-start; width: 100%; }
    [data-testid="stButton"] button > div > span { width: 100%; justify-content: flex-start; gap: .6rem; }
    [data-testid="stButton"] button > div > span > span:last-child { flex: 1; width: auto; }
    [data-testid="stButton"] button [data-testid="stMarkdownContainer"] { text-align: left; }
    [data-testid="stButton"] button p { text-align: left; white-space: normal; overflow: visible; text-overflow: clip; font-weight: 500; }
    [data-testid="stButton"] button [data-testid="stIconMaterial"] { color: var(--tb-blue); }
    .st-key-tb-suggest [data-testid="stHorizontalBlock"] { gap: 1rem; row-gap: 1rem; }
    .st-key-tb-suggest [data-testid="stColumn"] > div { gap: 1rem; }

    /* Header khi đang chat */
    .st-key-tb-header { border-bottom: var(--tb-line); padding-bottom: .75rem; margin-bottom: .5rem; }
    .st-key-tb-header [data-testid="stButton"] button { min-height: 2.5rem; box-shadow: 3px 3px 0 var(--tb-blue); }

    /* Bong bóng chat: trợ lý = thẻ trắng + bóng xanh, người dùng = cam nhạt */
    [data-testid="stChatMessage"] {
      background: var(--tb-surface); border: var(--tb-line); border-radius: 14px;
      box-shadow: 4px 4px 0 var(--tb-blue); padding: 1rem 1.1rem; margin-bottom: 1rem;
    }
    [data-testid="stChatMessage"]:has([class*="st-key-tbmsg-user"]) {
      background: var(--tb-orange-tint); box-shadow: none; width: 88%; margin-left: auto;
    }
    [data-testid="stChatMessage"] img { border-radius: 10px; }

    /* Ô nhập chat */
    [data-testid="stBottom"] > div, [data-testid="stBottomBlockContainer"] { background: var(--tb-bg); }
    [data-testid="stChatInput"] > div {
      background: var(--tb-surface); border: var(--tb-line); border-radius: 14px;
      box-shadow: 4px 4px 0 var(--tb-blue);
    }
    [data-testid="stChatInput"] textarea { color: var(--tb-ink); }
    [data-testid="stChatInputSubmitButton"] {
      background: var(--tb-orange); color: var(--tb-ink); border: var(--tb-line); border-radius: 10px;
    }
    [data-testid="stChatInputSubmitButton"]:disabled { background: var(--tb-orange-tint); opacity: 1; }

    [data-testid="stButton"] button:focus-visible, [data-testid="stChatInput"]:focus-within {
      outline: 2px solid var(--tb-ink); outline-offset: 4px;
    }
    @media (max-width: 640px) {
      .tb-hero { padding: 0 0 .5rem; }
      .tb-hero svg { width: 52px; height: 52px; }
      .tb-hero h1 { font-size: 1.55rem; }
      .st-key-tb-header [data-testid="stHorizontalBlock"] { flex-wrap: nowrap; }
      .st-key-tb-header [data-testid="stColumn"] { min-width: 0; flex: 1; }
    }
    @media (prefers-reduced-motion: reduce) {
      [data-testid="stButton"] button, [data-testid="stButton"] button:hover,
      [data-testid="stButton"] button:active { transition: none; transform: none; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def load_streamlit_secrets() -> None:
    """Đưa secrets của Streamlit Cloud vào biến môi trường để pydantic-settings đọc được.

    Streamlit chỉ nạp secrets khi st.secrets được truy cập. Không có secrets.toml (chạy local
    bằng .env, Docker) thì bỏ qua. Biến môi trường đã có sẵn luôn được ưu tiên.
    """
    try:
        items = dict(st.secrets)
    except Exception:
        return
    for key, value in items.items():
        if isinstance(value, (str, int, float, bool)):
            os.environ.setdefault(key.upper(), str(value))


load_streamlit_secrets()
try:
    settings = get_settings()
    setup_logging(settings)
except (ValueError, OSError):
    st.error("Cấu hình chưa hợp lệ. Kiểm tra lại các giá trị trong .env rồi khởi động lại ứng dụng.")
    st.stop()


@st.cache_resource(show_spinner="Đang khởi tạo chatbot...")
def get_pipeline() -> RAGPipeline:
    return build_pipeline(settings)


@st.cache_data(ttl=30, show_spinner=False)
def qdrant_status() -> tuple[bool, int]:
    try:
        with closing(make_client(settings, timeout=3)) as client:
            return True, count_chunks(client, settings.qdrant_collection)
    except Exception:
        return False, 0


def friendly_error(e: Exception) -> str:
    try:
        import openai

        if isinstance(e, openai.RateLimitError):
            return "OpenAI đang giới hạn tốc độ (rate limit) hoặc hết hạn mức. Vui lòng thử lại sau ít phút."
        if isinstance(e, openai.AuthenticationError):
            return "OPENAI_API_KEY không hợp lệ. Kiểm tra lại file .env."
        if isinstance(e, openai.APIConnectionError):
            return "Không kết nối được tới OpenAI. Kiểm tra mạng."
    except ImportError:
        pass
    return "Chưa thể trả lời lúc này. Vui lòng thử lại hoặc kiểm tra kết nối dịch vụ."


def new_conversation() -> None:
    st.session_state.messages = []
    st.session_state.pop("pending_question", None)


def ask(question: str) -> None:
    """Đặt câu hỏi gợi ý làm câu hỏi tiếp theo (xử lý ở lần chạy lại)."""
    st.session_state.pending_question = question


# ---------------- Sidebar: thông tin hệ thống ----------------
ok, n_chunks = qdrant_status()
st.logo(LOGO, icon_image=LOGO_ICON, size="large")
with st.sidebar:
    st.button(
        "Cuộc hội thoại mới", icon=":material/add_comment:", use_container_width=True,
        on_click=new_conversation,
    )
    with st.expander("Thông tin hệ thống"):
        if ok:
            st.success(f"Qdrant: đã kết nối · `{settings.qdrant_collection}`: **{n_chunks}** chunk")
        else:
            st.error("Chưa kết nối được với Qdrant.")
        st.caption(f"Model: `{settings.openai_chat_model}` · Top-k: {settings.retrieval_top_k}")
        if settings.rerank_enabled:
            st.caption(
                f"Rerank: `{settings.rerank_model}` · {settings.rerank_candidates} ứng viên"
                f" · ngưỡng {settings.rerank_score_threshold}"
            )
        else:
            st.caption("Rerank: tắt")

# ---------------- Kiểm tra điều kiện ----------------
if not settings.openai_api_key:
    st.error("Thiếu `OPENAI_API_KEY`. Hãy copy `.env.example` thành `.env` và điền API key.")
    st.stop()
if not ok:
    st.error(
        "Qdrant chưa chạy. Khởi động bằng `docker compose up -d qdrant` "
        "(hoặc `docker compose up -d` để chạy cả app)."
    )
elif n_chunks == 0:
    st.warning(
        "Chưa có tài liệu nào được nạp. Đặt file PDF/DOCX/TXT vào thư mục `data/` rồi chạy:\n\n"
        "`docker compose run --rm app python -m app.ingest --path data/`"
    )
if not ok or n_chunks == 0:
    st.button("Kiểm tra lại", icon=":material/refresh:", on_click=qdrant_status.clear)
    st.stop()

# ---------------- Chat ----------------
if "messages" not in st.session_state:
    st.session_state.messages = []

typed = st.chat_input("Bạn muốn hỏi gì về TeachBank?")
pending = st.session_state.pop("pending_question", None)
question = (typed or pending or "").strip()

if not st.session_state.messages and not question:
    # Màn hình trống: lời chào + câu hỏi gợi ý.
    # HTML viết liền một dòng: dòng thụt lề sẽ bị Markdown hiểu thành khối code.
    logo_svg = " ".join(Path(LOGO_ICON).read_text(encoding="utf-8").split())
    st.markdown(
        f'<div class="tb-hero">{logo_svg}<h1>Trợ lý ảo TeachBank</h1>'
        "<p>Xin chào! Bạn cần hỗ trợ gì hôm nay?</p></div>",
        unsafe_allow_html=True,
    )
    with st.container(key="tb-suggest"):
        cols = st.columns(2)
        for i, (icon, q) in enumerate(SUGGESTED_QUESTIONS):
            cols[i % 2].button(
                q, icon=icon, key=f"suggest_{i}", use_container_width=True, on_click=ask, args=(q,)
            )
    st.markdown(
        '<p class="tb-note">TeachBank là ngân hàng giả lập. '
        "Vui lòng không nhập thông tin cá nhân, mật khẩu hoặc mã OTP.</p>",
        unsafe_allow_html=True,
    )
else:
    with st.container(key="tb-header"):
        head_l, head_r = st.columns([3, 1], vertical_alignment="center")
        head_l.image(LOGO, width=180)
        head_r.button(
            "Hội thoại mới", icon=":material/add_comment:", use_container_width=True,
            on_click=new_conversation,
        )


def chat_bubble(role: str, key: str):
    """Bong bóng chat có avatar riêng; container có key để CSS phân biệt người dùng/trợ lý."""
    message = st.chat_message(role, avatar=AVATARS[role])
    return message.container(key=f"tbmsg-{role}-{key}")


def show_sources(sources: list[str]) -> None:
    if sources:
        with st.expander("Tài liệu đã tra cứu", icon=":material/menu_book:"):
            for source in sources:
                st.text(source)


def source_labels(pipeline: RAGPipeline) -> list[str]:
    trace = pipeline.last_trace
    labels = []
    for item in trace.selected if trace else []:
        if not item.get("source"):
            continue
        label = Path(item["source"]).name
        if item.get("page"):
            label += f" · Trang {item['page']}"
        if item.get("effective_date"):
            label += f" · Hiệu lực {item['effective_date']}"
        if label not in labels:
            labels.append(label)
    return labels


for i, m in enumerate(st.session_state.messages):
    with chat_bubble(m["role"], str(i)):
        st.markdown(m["content"])
        show_sources(m.get("sources", []))

if question:
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages]
    with chat_bubble("user", "new"):
        st.markdown(question)

    with chat_bubble("assistant", "new"):
        try:
            pipeline = get_pipeline()
            with st.spinner("Đang tra cứu tài liệu TeachBank…"):
                answer = st.write_stream(pipeline.stream(question, history))
            if not answer:
                raise ValueError("Empty response")
            sources = source_labels(pipeline)
            show_sources(sources)
        except Exception as e:  # noqa: BLE001
            logger.error("Lỗi khi trả lời (%s)", type(e).__name__)
            st.error(friendly_error(e))
        else:
            st.session_state.messages.extend([
                {"role": "user", "content": question},
                {"role": "assistant", "content": str(answer), "sources": sources},
            ])
