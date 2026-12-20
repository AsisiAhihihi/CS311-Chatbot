"""Cấu hình ứng dụng, đọc từ biến môi trường / file .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    # OpenAI
    openai_api_key: str = Field(default="", repr=False, exclude=True)
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    llm_temperature: float = 0
    openai_max_retries: int = Field(default=5, ge=0)

    # Qdrant
    qdrant_url: str = Field(default="http://localhost:6333", repr=False)
    qdrant_api_key: str | None = Field(default=None, repr=False, exclude=True)
    qdrant_collection: str = "internal_docs"
    sparse_model: str = "Qdrant/bm25"

    # Chunking
    chunk_size: int = Field(default=1000, ge=1)
    chunk_overlap: int = Field(default=150, ge=0)

    # Retrieval: số chunk cuối cùng đưa vào prompt
    retrieval_top_k: int = Field(default=5, ge=1)

    # Rerank: hybrid search lấy rerank_candidates ứng viên → cross-encoder chấm lại → giữ
    # retrieval_top_k chunk có điểm >= rerank_score_threshold (điểm 0–1).
    rerank_enabled: bool = True
    rerank_model: str = "BAAI/bge-reranker-v2-m3-int8"
    rerank_candidates: int = Field(default=10, ge=1)
    rerank_score_threshold: float = Field(default=0.05, ge=0, le=1)

    # Conversation
    max_history_turns: int = Field(default=6, ge=0)

    # Logging
    log_level: str = "INFO"
    log_dir: Path = Path("logs")

    @field_validator("openai_api_key", "qdrant_api_key")
    @classmethod
    def strip_key(cls, value: str | None) -> str | None:
        return value.strip() if value else value

    @model_validator(mode="after")
    def validate_chunking(self) -> Settings:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP phải nhỏ hơn CHUNK_SIZE")
        return self

    # Giá tham khảo USD / 1M token, có thể thay bằng MODEL_PRICES.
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
