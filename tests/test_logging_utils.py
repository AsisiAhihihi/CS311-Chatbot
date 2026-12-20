import json
import logging

import pytest
from pydantic import ValidationError

from app.chain import RAGPipeline, TurnTrace
from app.config import Settings
from app.logging_utils import RedactingFormatter, count_tokens, estimate_cost


def test_estimate_cost_known_and_prefix(settings):
    assert estimate_cost(settings, "gpt-4o-mini", 1_000_000, 1_000_000) == 0.75
    assert estimate_cost(settings, "gpt-4o-mini-2024-07-18", 1_000_000, 0) == 0.15
    assert estimate_cost(settings, "unknown-model", 1000, 1000) == 0.0


def test_count_tokens_positive():
    assert count_tokens("Quy trình xin nghỉ phép", "text-embedding-3-small") > 0


def test_env_overrides_dotenv_without_printing_keys(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=local-value\nRETRIEVAL_TOP_K=4\nLOG_DIR=mylogs\n", "utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "external-value")
    monkeypatch.setenv("QDRANT_API_KEY", "database-value")
    monkeypatch.delenv("RETRIEVAL_TOP_K", raising=False)
    monkeypatch.delenv("LOG_DIR", raising=False)
    cfg = Settings(_env_file=env)
    assert cfg.openai_api_key == "external-value"
    assert cfg.retrieval_top_k == 4 and cfg.log_dir.name == "mylogs"
    for value in (cfg.openai_api_key, cfg.qdrant_api_key):
        assert value not in repr(cfg) + cfg.model_dump_json()


@pytest.mark.parametrize("bad", [
    {"chunk_overlap": 200, "chunk_size": 200}, {"retrieval_top_k": 0},
    {"rerank_candidates": 0}, {"rerank_score_threshold": 1.5}, {"max_history_turns": -1},
])
def test_bad_config_does_not_echo_keys(bad):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, openai_api_key="private-value", **bad)
    assert "private-value" not in str(error.value)


def test_redaction_including_exception(settings, tmp_path):
    settings.qdrant_api_key = "database-value"
    settings.qdrant_url = "https://internal.example"
    path = tmp_path / "app.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(RedactingFormatter(settings))
    log = logging.Logger("test")
    log.addHandler(handler)
    try:
        raise RuntimeError(settings.qdrant_api_key)
    except RuntimeError:
        log.exception("Failed %s %s", settings.qdrant_url, settings.openai_api_key)
    finally:
        handler.close()
    line = path.read_text("utf-8")
    assert "[REDACTED]" in line
    for value in (settings.openai_api_key, settings.qdrant_api_key, settings.qdrant_url):
        assert value not in line


def test_turn_log_contains_metrics_without_user_text(caplog):
    trace = TurnTrace(
        question="private-question", rewritten="private-rewrite", contexts=["private-chunk"],
        selected=[{"source": "fees.pdf", "hybrid": 0.82, "rerank": 0.91}],
        latency_ms={"total": 45.0}, usage={"answer": {"input": 50, "output": 10}},
        cost_usd=0.0001,
    )
    with caplog.at_level(logging.INFO, logger="app.chain"):
        RAGPipeline._log(trace)
    assert "private-" not in caplog.text
    payload = json.loads(caplog.records[-1].message.removeprefix("chat_turn "))
    assert payload["selected"] == trace.selected and payload["tokens"] == trace.usage
    assert payload["latency_ms"] == trace.latency_ms and payload["cost_usd"] == trace.cost_usd
