"""Cấu hình ứng dụng, đọc từ biến môi trường / file .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # OpenAI
    openai_api_key: str = ""
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    llm_temperature: float = 0
    openai_max_retries: int = 5

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "internal_docs"
    sparse_model: str = "Qdrant/bm25"

    # Chunking
    chunk_size: int = 1000
    chunk_overlap: int = 150

    # Retrieval: số chunk cuối cùng đưa vào prompt
    retrieval_top_k: int = Field(default=5, ge=1)

    # Rerank: hybrid search lấy rerank_candidates ứng viên → cross-encoder chấm lại → giữ
    # retrieval_top_k chunk có điểm >= rerank_score_threshold (điểm 0–1).
    rerank_enabled: bool = True
    rerank_model: str = "BAAI/bge-reranker-v2-m3-int8"
    rerank_candidates: int = Field(default=10, ge=1)
    rerank_score_threshold: float = Field(default=0.05, ge=0, le=1)

    # Conversation
    max_history_turns: int = 6

    # Logging
    log_level: str = "INFO"
    log_dir: Path = Path("logs")

    # Bảng giá USD / 1M token (cập nhật theo bảng giá OpenAI hiện hành)
    model_prices: dict[str, dict[str, float]] = Field(
        default_factory=lambda: {
            "gpt-4o-mini": {"input": 0.15, "output": 0.60},
            "gpt-4o": {"input": 2.50, "output": 10.00},
            "text-embedding-3-small": {"input": 0.02, "output": 0.0},
            "text-embedding-3-large": {"input": 0.13, "output": 0.0},
        }
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
