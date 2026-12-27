"""Kiểm thử giao diện Streamlit (app/ui.py) bằng AppTest và backend giả."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app.chain import TurnTrace
from app.config import Settings
from app.ui import (
    SUGGESTED_QUESTIONS,
    format_source_label,
    format_sources,
    friendly_error_message,
    sanitize_message,
)

UI_FILE = str(Path(__file__).resolve().parent.parent / "app" / "ui.py")


class FakePipeline:
    """Pipeline giả phát sinh token dạng streaming và ghi lại lịch sử gọi."""

    def __init__(
        self,
        replies: list[tuple[list[str], list[dict]]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._replies = list(replies or [])
        self._error = error
        self.calls: list[tuple[str, list[dict[str, str]]]] = []
        self.last_trace: TurnTrace | None = None

    def stream(self, question: str, history: list[dict[str, str]]) -> Iterator[str]:
        self.calls.append((question, [dict(m) for m in history]))
        if self._error is not None:
            raise self._error
        tokens, selected = self._replies.pop(0)
        trace = TurnTrace(
            question=question,
            rewritten=question,
            candidates=len(selected),
            selected=selected,
            latency_ms={"total": 420.0},
            not_found=not selected,
        )
        self.last_trace = trace
        for tok in tokens:
            yield tok


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        _env_file=None,
        openai_api_key="sk-test-secret-do-not-leak-99999",
        openai_chat_model="gpt-4o-mini",
        openai_embedding_model="text-embedding-3-small",
        qdrant_url="https://user:supersecret@qdrant.internal:6333",
        qdrant_api_key="qdrant-secret-key-88888",
        qdrant_collection="internal_docs",
        rerank_enabled=True,
        rerank_model="BAAI/bge-reranker-v2-m3-int8",
        log_dir=tmp_path / "logs",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _patch_env(monkeypatch, settings: Settings, *, chunk_count: int = 42, qdrant_error: Exception | None = None):
    import app.config as cfg_mod
    import app.vectorstore as vs_mod

    monkeypatch.setattr(cfg_mod, "get_settings", lambda: settings)

    if qdrant_error is not None:
        def _fail_client(*args, **kwargs):
            raise qdrant_error

        monkeypatch.setattr(vs_mod, "make_client", _fail_client)
    else:
        monkeypatch.setattr(vs_mod, "make_client", lambda s, timeout=30: object())
        monkeypatch.setattr(vs_mod, "count_chunks", lambda client, col: chunk_count)


def _all_rendered_text(at: AppTest) -> str:
    parts: list[str] = []
    for coll in (at.markdown, at.error, at.warning, at.info, at.caption, at.text):
        for el in coll:
            parts.append(str(el.value))
    for msg in at.chat_message:
        for coll in (msg.markdown, msg.error, msg.warning, msg.info, msg.caption):
            for el in coll:
                parts.append(str(el.value))
        for exp in msg.expander:
            parts.append(str(exp.label))
            for md in exp.markdown:
                parts.append(str(md.value))
    for coll in (at.sidebar.markdown, at.sidebar.error, at.sidebar.warning, at.sidebar.caption):
        for el in coll:
            parts.append(str(el.value))
    return "\n".join(parts)


# ---------------- Unit tests cho helper ----------------


def test_format_sources_deduplicates_and_preserves_metadata():
    selected = [
        {"source": "06_cho_vay_ca_nhan.pdf", "page": 2, "effective_date": "01/12/2026", "rerank": 0.81},
        {"source": "06_cho_vay_ca_nhan.pdf", "page": 2, "effective_date": "01/12/2026", "rerank": 0.92},
        {"source": "04_bieu_lai_suat.txt", "page": None, "effective_date": "01/12/2026", "hybrid": 0.65},
    ]
    grouped = format_sources(selected)
    assert len(grouped) == 2
    assert grouped[0]["chunks"] == 2
    assert grouped[0]["score"] == 0.92
    label_pdf = format_source_label(grouped[0])
    assert "06_cho_vay_ca_nhan.pdf" in label_pdf
    assert "Trang 2" in label_pdf
    assert "Hiệu lực từ 01/12/2026" in label_pdf
    label_txt = format_source_label(grouped[1])
    assert "04_bieu_lai_suat.txt" in label_txt
    assert "Trang" not in label_txt
    assert "Hiệu lực từ 01/12/2026" in label_txt


def test_sanitize_and_friendly_error_never_leak_secrets(tmp_path):
    s = _make_settings(tmp_path)
    raw = f"Auth failed for {s.openai_api_key} and {s.qdrant_api_key} at {s.qdrant_url}"
    cleaned = sanitize_message(raw, s)
    assert s.openai_api_key not in cleaned
    assert s.qdrant_api_key not in cleaned
    assert s.qdrant_url not in cleaned

    err_auth = friendly_error_message(RuntimeError(f"401 AuthenticationError: {s.openai_api_key}"), s)
    assert s.openai_api_key not in err_auth
    assert "xác thực" in err_auth.lower()

    err_qdrant = friendly_error_message(ConnectionRefusedError("Qdrant connection refused"), s)
    assert "qdrant" in err_qdrant.lower()


# ---------------- AppTest integration flows ----------------


def test_welcome_screen_and_system_status(monkeypatch, tmp_path):
    settings = _make_settings(tmp_path)
    _patch_env(monkeypatch, settings, chunk_count=128)

    at = AppTest.from_file(UI_FILE, default_timeout=10)
    at.run()

    assert not at.exception
    text = _all_rendered_text(at)
    assert "TeachBank" in text
    assert "128 đoạn tri thức" in text
    assert "gpt-4o-mini" in text
    assert settings.openai_api_key not in text
    assert settings.qdrant_api_key not in text
    assert settings.qdrant_url not in text
    # Có đủ các nút câu hỏi gợi ý + 1 nút Hội thoại mới trong sidebar
    assert len(at.button) >= len(SUGGESTED_QUESTIONS)


def test_qa_streaming_and_source_citation_display(monkeypatch, tmp_path):
    settings = _make_settings(tmp_path)
    _patch_env(monkeypatch, settings, chunk_count=80)
    fake = FakePipeline(
        replies=[
            (
                ["Lãi suất tiết kiệm online ", "kỳ hạn 12 tháng là 5,8%/năm."],
                [
                    {
                        "source": "04_bieu_lai_suat.txt",
                        "page": None,
                        "effective_date": "01/12/2026",
                        "rerank": 0.91,
                    },
                    {
                        "source": "03_tien_gui_tiet_kiem.pdf",
                        "page": 3,
                        "effective_date": "01/12/2026",
                        "rerank": 0.77,
                    },
                ],
            )
        ]
    )

    at = AppTest.from_file(UI_FILE, default_timeout=10)
    at.session_state["_pipeline_factory"] = lambda s: fake
    at.run()

    at.chat_input[0].set_value("Lãi suất tiết kiệm online 12 tháng là bao nhiêu?").run()

    assert not at.exception
    assert len(fake.calls) == 1
    assert fake.calls[0][1] == []  # lượt đầu tiên chưa có lịch sử
    text = _all_rendered_text(at)
    assert "5,8%/năm" in text
    assert "04_bieu_lai_suat.txt" in text
    assert "03_tien_gui_tiet_kiem.pdf" in text
    assert "Trang 3" in text
    assert "01/12/2026" in text


def test_suggested_question_and_followup_history_and_new_chat(monkeypatch, tmp_path):
    settings = _make_settings(tmp_path)
    _patch_env(monkeypatch, settings, chunk_count=60)
    fake = FakePipeline(
        replies=[
            (
                ["Tài khoản mở online có hạn mức giao dịch theo quy định."],
                [{"source": "02_tai_khoan_thanh_toan.docx", "page": None, "effective_date": "01/12/2026"}],
            ),
            (
                ["Bạn có thể nâng hạn mức bằng cách xác thực sinh trắc học."],
                [{"source": "07_ngan_hang_so.docx", "page": None, "effective_date": "01/12/2026"}],
            ),
        ]
    )

    at = AppTest.from_file(UI_FILE, default_timeout=10)
    at.session_state["_pipeline_factory"] = lambda s: fake
    at.run()

    # 1. Nhấn câu hỏi gợi ý đầu tiên
    at.button(key="suggested_0").click().run()
    assert not at.exception
    assert len(fake.calls) == 1
    assert fake.calls[0][0] == SUGGESTED_QUESTIONS[0][1]

    # 2. Hỏi nối tiếp
    at.chat_input[0].set_value("Làm sao để nâng hạn mức đó?").run()
    assert not at.exception
    assert len(fake.calls) == 2
    assert len(fake.calls[1][1]) == 2  # gồm 1 lượt user + 1 lượt assistant trước đó
    assert fake.calls[1][1][0]["role"] == "user"
    assert fake.calls[1][1][1]["role"] == "assistant"
    assert len(at.session_state["messages"]) == 4

    # 3. Nhấn "Hội thoại mới" để xóa lịch sử phiên
    at.button(key="new_chat_sidebar").click().run()
    assert not at.exception
    assert at.session_state["messages"] == []
    assert "Câu hỏi gợi ý" in _all_rendered_text(at)


def test_missing_api_key_blocks_chat_and_shows_friendly_error(monkeypatch, tmp_path):
    settings = _make_settings(tmp_path, openai_api_key="")
    _patch_env(monkeypatch, settings, chunk_count=10)

    at = AppTest.from_file(UI_FILE, default_timeout=10)
    at.run()

    assert not at.exception
    assert at.chat_input[0].disabled is True
    text = _all_rendered_text(at)
    assert "OPENAI_API_KEY" in text
    assert "Thiếu khóa" in text


def test_qdrant_error_does_not_leak_connection_secrets(monkeypatch, tmp_path):
    settings = _make_settings(tmp_path)
    _patch_env(
        monkeypatch,
        settings,
        qdrant_error=ConnectionError(f"Cannot reach {settings.qdrant_url} with {settings.qdrant_api_key}"),
    )

    at = AppTest.from_file(UI_FILE, default_timeout=10)
    at.run()

    assert not at.exception
    assert at.chat_input[0].disabled is True
    text = _all_rendered_text(at)
    assert "Qdrant" in text
    assert settings.qdrant_url not in text
    assert settings.qdrant_api_key not in text


def test_pipeline_runtime_error_is_handled_safely(monkeypatch, tmp_path):
    settings = _make_settings(tmp_path)
    _patch_env(monkeypatch, settings, chunk_count=20)
    failing = FakePipeline(
        error=RuntimeError(f"401 AuthenticationError: invalid key {settings.openai_api_key}")
    )

    at = AppTest.from_file(UI_FILE, default_timeout=10)
    at.session_state["_pipeline_factory"] = lambda s: failing
    at.run()

    at.chat_input[0].set_value("Thử hỏi khi lỗi API").run()

    assert not at.exception
    text = _all_rendered_text(at)
    assert "xác thực" in text.lower()
    assert settings.openai_api_key not in text
    assert at.session_state["messages"][-1]["is_error"] is True
