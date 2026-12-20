"""Logging local (console + file xoay vòng) và ước tính token / chi phí."""

from __future__ import annotations

import logging
from functools import lru_cache
from logging.handlers import RotatingFileHandler

from app.config import Settings

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


class RedactingFormatter(logging.Formatter):
    """Lọc giá trị bí mật sau khi ghép cả tham số log và traceback."""

    def __init__(self, settings: Settings):
        super().__init__(LOG_FORMAT)
        self._secrets = sorted(
            (v for v in (settings.openai_api_key, settings.qdrant_api_key, settings.qdrant_url) if v),
            key=len, reverse=True,
        )

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        for secret in self._secrets:
            line = line.replace(secret, "[REDACTED]")
        return line


def setup_logging(settings: Settings) -> None:
    """Cấu hình root logger một lần (an toàn khi Streamlit chạy lại script)."""
    root = logging.getLogger()
    if getattr(root, "_rag_configured", False):
        return
    root.setLevel(settings.log_level.upper())
    formatter = RedactingFormatter(settings)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)

    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            settings.log_dir / "app.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        root.warning("Không ghi được file log vào %s, chỉ log ra console", settings.log_dir)

    for noisy in ("httpx", "httpcore", "openai", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    root._rag_configured = True  # type: ignore[attr-defined]


@lru_cache(maxsize=8)
def _encoding(model: str):
    import tiktoken

    try:
        return tiktoken.encoding_for_model(model)
    except KeyError:
        return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str, model: str) -> int:
    try:
        return len(_encoding(model).encode(text))
    except Exception:
        return len(text) // 4  # ước lượng thô khi không có tiktoken / không tải được bảng mã


def estimate_cost(settings: Settings, model: str, input_tokens: int, output_tokens: int) -> float:
    """Chi phí ước tính (USD) theo bảng giá trong config. Model lạ → 0."""
    price = settings.model_prices.get(model)
    if price is None:
        # thử khớp tiền tố, ví dụ "gpt-4o-mini-2024-07-18"
        price = next(
            (v for k, v in sorted(settings.model_prices.items(), key=lambda kv: -len(kv[0]))
             if model.startswith(k)),
            None,
        )
    if price is None:
        return 0.0
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000
