"""RAG chatbot hỏi đáp về sản phẩm, dịch vụ ngân hàng."""

import os

# Không gửi trace ra dịch vụ bên ngoài (LangSmith).
os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")
os.environ.setdefault("LANGSMITH_TRACING", "false")
