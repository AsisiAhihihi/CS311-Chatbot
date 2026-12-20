# Prompt: Build RAG Chatbot hỏi đáp tài liệu nội bộ

Bạn là senior Python engineer. Hãy xây dựng từ đầu một repo chatbot **RAG** hoàn chỉnh, chạy được ngay, theo các yêu cầu dưới đây. Viết code sạch, có type hints, docstring ngắn, tách module rõ ràng.

## 1. Mục tiêu

Chatbot giúp nhân viên **hỏi đáp trên tài liệu nội bộ** (quy trình, chính sách, hướng dẫn). Chatbot chỉ trả lời dựa trên tài liệu đã index; nếu không tìm thấy thông tin liên quan thì nói rõ là không biết, **không bịa**.

## 2. Tech stack

| Thành phần | Lựa chọn |
|---|---|
| Ngôn ngữ | Python 3.11 |
| Framework RAG | LangChain (dùng LCEL, các package mới: `langchain-core`, `langchain-openai`, `langchain-qdrant`, `langchain-community`, `langchain-text-splitters`) |
| LLM | OpenAI, mặc định `gpt-4o-mini` |
| Embedding | OpenAI, mặc định `text-embedding-3-small` |
| Vector DB | Qdrant (chạy bằng Docker) |
| Giao diện | Streamlit |
| Cấu hình | `pydantic-settings` đọc từ `.env` |
| Test / Eval | `pytest` + `ragas` |
| Triển khai | Docker Compose |

Tất cả tên model, tham số retrieval, URL Qdrant phải cấu hình được qua `.env`, không hard-code.

## 3. Ingestion (nạp tài liệu)

- Nguồn: file **PDF, DOCX, TXT** đặt trong thư mục `data/`.
- Script CLI: `python -m app.ingest --path data/` (có option `--recreate` để xóa và tạo lại collection).
- Loader: `PyPDFLoader` (PDF), `Docx2txtLoader` (DOCX), `TextLoader` với `encoding="utf-8"` (TXT).
- Làm sạch text cơ bản (chuẩn hóa Unicode NFC cho tiếng Việt, bỏ khoảng trắng thừa).
- Chunking: `RecursiveCharacterTextSplitter`, mặc định `chunk_size=1000`, `chunk_overlap=150` (cấu hình được).
- Metadata mỗi chunk: `source` (tên file), `page` (nếu có), `doc_id` (hash nội dung file), `chunk_index`, `language` (vi/en, detect bằng `langdetect` hoặc tương đương).
- **Idempotent**: chạy lại không tạo chunk trùng — dùng `doc_id` để bỏ qua file chưa thay đổi và xóa chunk cũ khi file thay đổi.
- Log số file, số chunk, thời gian, số token embedding ước tính.

## 4. Retrieval: Hybrid search + Rerank

- Dùng `QdrantVectorStore` với `retrieval_mode=RetrievalMode.HYBRID`:
  - Dense vector: OpenAI embeddings.
  - Sparse vector: BM25 qua `FastEmbedSparse` (model mặc định `Qdrant/bm25`, cấu hình được).
- Lấy `RETRIEVAL_TOP_K` (mặc định 20) ứng viên → **rerank** bằng cross-encoder đa ngôn ngữ chạy local: `BAAI/bge-reranker-v2-m3` (qua `sentence-transformers` / `HuggingFaceCrossEncoder` + `CrossEncoderReranker` của LangChain) → giữ `RERANK_TOP_N` (mặc định 5).
- Có ngưỡng điểm rerank tối thiểu (`RERANK_SCORE_THRESHOLD`); nếu không chunk nào vượt ngưỡng thì trả lời "không tìm thấy thông tin trong tài liệu".
- Cho phép tắt rerank qua `.env` (`RERANK_ENABLED=false`) để so sánh.
- Load model reranker một lần (cache), dùng torch bản CPU trong Docker.

## 5. Hội thoại & Memory

- **Nhớ trong phiên**: lưu lịch sử chat trong `st.session_state`, mất khi reload trang.
- Chỉ giữ `MAX_HISTORY_TURNS` lượt gần nhất (mặc định 6) để giới hạn token.
- Dùng bước **history-aware query rewriting** (`create_history_aware_retriever` hoặc chain LCEL tương đương): viết lại câu hỏi follow-up thành câu hỏi độc lập trước khi retrieve.
- Có nút "Cuộc hội thoại mới" để xóa lịch sử.

## 6. Ngôn ngữ (Việt + Anh)

- Tài liệu có thể là tiếng Việt, tiếng Anh hoặc lẫn lộn.
- Chatbot **trả lời bằng ngôn ngữ của câu hỏi** người dùng (hỏi tiếng Việt → trả lời tiếng Việt, kể cả khi tài liệu nguồn là tiếng Anh, và ngược lại).
- Query rewriting giữ nguyên ngôn ngữ câu hỏi; chấp nhận retrieve xuyên ngôn ngữ nhờ dense embedding đa ngôn ngữ.

## 7. System prompt cho LLM

Đặt trong `app/prompts.py`, nội dung tinh thần:
- Bạn là trợ lý tra cứu tài liệu nội bộ của công ty.
- Chỉ dùng thông tin trong phần CONTEXT; không dùng kiến thức bên ngoài cho nội dung nghiệp vụ.
- Nếu CONTEXT không đủ, nói rõ không tìm thấy và gợi ý người dùng hỏi cụ thể hơn hoặc liên hệ bộ phận phụ trách.
- Trả lời ngắn gọn, có cấu trúc (gạch đầu dòng khi liệt kê bước/quy trình).
- Trả lời bằng ngôn ngữ của câu hỏi.
- `temperature` mặc định 0.1.

## 8. Giao diện Streamlit

- Trang chat dùng `st.chat_message` / `st.chat_input`, **streaming** câu trả lời token-by-token.
- Sidebar: nút "Cuộc hội thoại mới", hiển thị trạng thái kết nối Qdrant và số chunk trong collection.
- Xử lý lỗi thân thiện: thiếu `OPENAI_API_KEY`, Qdrant chưa chạy, collection rỗng (hướng dẫn chạy ingest), lỗi rate limit OpenAI (retry có backoff).

## 9. Logging (local, không gửi dữ liệu ra ngoài)

- Dùng `logging` chuẩn, ghi ra console + file xoay vòng `logs/app.log` (`RotatingFileHandler`).
- Mỗi lượt chat log: câu hỏi gốc, câu hỏi sau rewrite, danh sách chunk retrieve (source, page, điểm hybrid), điểm rerank, độ trễ từng bước, số token prompt/completion và **chi phí ước tính** (bảng giá đặt trong config).
- Không dùng LangSmith hay dịch vụ tracing bên ngoài; tắt `LANGCHAIN_TRACING_V2`.

## 10. Test & Evaluation

- `tests/` với `pytest`:
  - Loader đọc đúng PDF/DOCX/TXT (dùng file mẫu nhỏ trong `tests/fixtures/`).
  - Chunking & metadata đúng.
  - Ingest idempotent (chạy 2 lần không nhân đôi chunk) — dùng Qdrant in-memory (`location=":memory:"`) và mock embeddings.
  - Logic ngưỡng rerank / trường hợp không tìm thấy.
  - Không gọi OpenAI thật trong unit test.
- `eval/`:
  - `eval/dataset.jsonl`: mẫu ~5 cặp `{question, ground_truth}` (Việt + Anh) để người dùng tự bổ sung lên 20–50.
  - `python -m eval.run_ragas`: chạy pipeline trên dataset, chấm bằng RAGAS các metric `faithfulness`, `answer_relevancy`, `context_precision`, `context_recall`; in bảng kết quả và lưu `eval/results/<timestamp>.csv`.
  - Ghi chú trong README rằng chạy eval tốn token OpenAI.

## 11. Docker Compose

- `docker-compose.yml` gồm 2 service:
  - `qdrant`: image `qdrant/qdrant`, volume lưu dữ liệu `./qdrant_storage`, expose 6333.
  - `app`: build từ `Dockerfile`, chạy Streamlit port 8501, `depends_on` qdrant (có healthcheck), đọc `.env`, mount `./data` và `./logs`; mount source code ở chế độ dev để hot-reload.
- Cache model HuggingFace (reranker, fastembed) vào volume để không tải lại mỗi lần build.
- Lệnh ingest chạy được trong container: `docker compose run --rm app python -m app.ingest --path data/`.
- `Dockerfile` dùng `python:3.11-slim`, cài torch CPU, multi-stage nếu hợp lý, user non-root.

## 12. Cấu trúc repo đề xuất

```
.
├── app/
│   ├── __init__.py
│   ├── config.py          # pydantic-settings
│   ├── ingest.py          # CLI nạp tài liệu
│   ├── loaders.py         # load + clean PDF/DOCX/TXT
│   ├── vectorstore.py     # kết nối Qdrant, hybrid store
│   ├── retriever.py       # hybrid + rerank + threshold
│   ├── chain.py           # history-aware RAG chain (LCEL)
│   ├── prompts.py
│   ├── logging_utils.py   # logging + token/cost tracking
│   └── ui.py              # Streamlit app
├── data/                  # tài liệu nguồn (gitignore, có .gitkeep)
├── eval/
│   ├── dataset.jsonl
│   └── run_ragas.py
├── tests/
│   ├── fixtures/
│   └── test_*.py
├── logs/                  # gitignore
├── .env.example
├── .gitignore
├── Dockerfile
├── docker-compose.yml
├── requirements.txt       # pin version
├── Makefile               # up, down, ingest, test, eval
└── README.md
```

## 13. `.env.example`

```
OPENAI_API_KEY=
OPENAI_CHAT_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
LLM_TEMPERATURE=0.1

QDRANT_URL=http://qdrant:6333
QDRANT_COLLECTION=internal_docs
SPARSE_MODEL=Qdrant/bm25

CHUNK_SIZE=1000
CHUNK_OVERLAP=150
RETRIEVAL_TOP_K=20

RERANK_ENABLED=true
RERANK_MODEL=BAAI/bge-reranker-v2-m3
RERANK_TOP_N=5
RERANK_SCORE_THRESHOLD=0.1

MAX_HISTORY_TURNS=6
LOG_LEVEL=INFO
LANGCHAIN_TRACING_V2=false
```

## 14. README

Viết README tiếng Việt gồm: giới thiệu, sơ đồ luồng (ingest → Qdrant hybrid → rerank → LLM), yêu cầu hệ thống, quick start bằng Docker Compose (copy `.env`, `docker compose up -d`, chạy ingest, mở `http://localhost:8501`), giải thích các biến `.env`, cách chạy test, cách chạy eval và đọc kết quả, cách tinh chỉnh (chunk size, top_k, threshold), và troubleshooting thường gặp.

## 15. Tiêu chí hoàn thành

- `docker compose up -d` + lệnh ingest + mở Streamlit là chat được với tài liệu trong `data/`.
- Hỏi follow-up ("thế còn bước 2?") được hiểu đúng ngữ cảnh.
- Hỏi ngoài phạm vi tài liệu → chatbot từ chối lịch sự, không bịa.
- Hỏi tiếng Anh trên tài liệu tiếng Việt (và ngược lại) → trả lời đúng ngôn ngữ câu hỏi.
- `pytest` pass, không cần API key thật.
- `python -m eval.run_ragas` chạy ra bảng điểm.
- Log mỗi lượt chat có đủ thông tin retrieve, rerank, token và chi phí.
