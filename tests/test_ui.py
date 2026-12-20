"""Exercise Streamlit reruns without credentials, a server or model downloads."""

from pathlib import Path
from unittest.mock import Mock

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app.chain import TurnTrace


@pytest.fixture
def ui(monkeypatch, settings):
    st.cache_resource.clear()
    st.cache_data.clear()
    pipeline = Mock()
    pipeline.stream.side_effect = lambda question, history: iter(["Phí ", "thẻ."])
    pipeline.last_trace = TurnTrace(question="test", selected=[
        {"source": "data/phi.pdf", "page": 2, "effective_date": "01/12/2026"},
    ])
    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    monkeypatch.setattr("app.logging_utils.setup_logging", lambda config: None)
    monkeypatch.setattr("app.vectorstore.make_client", Mock())
    monkeypatch.setattr("app.vectorstore.count_chunks", Mock(return_value=2))
    monkeypatch.setattr("app.chain.build_pipeline", lambda config: pipeline)
    script = Path(__file__).parents[1] / "app/ui.py"
    yield AppTest.from_file(str(script), default_timeout=15), pipeline
    st.cache_resource.clear()
    st.cache_data.clear()


def test_suggestion_followup_reset_and_new_session(ui):
    page, pipeline = ui
    page.run()
    assert not page.exception
    button = page.button(key="suggest_1")
    question = button.label
    button.click().run()
    assert not page.exception
    pipeline.stream.assert_called_once_with(question, [])
    assert page.text[0].value == "phi.pdf · Trang 2 · Hiệu lực 01/12/2026"
    page.chat_input[0].set_value("Còn thẻ phụ?").run()
    pipeline.stream.assert_called_with("Còn thẻ phụ?", [
        {"role": "user", "content": question},
        {"role": "assistant", "content": "Phí thẻ."},
    ])
    assert len(page.chat_message) == 4
    other = AppTest.from_file(str(Path(__file__).parents[1] / "app/ui.py")).run()
    assert not other.exception and not other.session_state["messages"]
    next(b for b in page.button if b.label == "Hội thoại mới").click().run()
    assert not page.session_state["messages"] and not page.chat_message


def test_service_error_does_not_expose_details_or_change_history(ui, caplog):
    page, pipeline = ui
    pipeline.stream.side_effect = RuntimeError("private-value")
    page.run().chat_input[0].set_value("Thẻ?").run()
    assert not page.exception and page.error
    assert "private-value" not in page.error[0].value + caplog.text
    assert not page.session_state["messages"]


def test_database_error_can_retry_without_leaking_url(ui, monkeypatch, settings):
    page, _ = ui
    settings.qdrant_url = "https://private-value@example.invalid"
    monkeypatch.setattr("app.vectorstore.count_chunks", Mock(side_effect=[
        RuntimeError("private-value"), 2,
    ]))
    page.run()
    assert page.error and not page.exception
    assert "private-value" not in str(page)
    next(b for b in page.button if b.label == "Kiểm tra lại").click().run()
    assert not page.error and page.chat_input
