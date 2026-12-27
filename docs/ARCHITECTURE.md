# Kiến trúc hệ thống TeachBank RAG Chatbot

Tài liệu này mô tả chi tiết hai luồng xử lý cốt lõi của hệ thống (**Nạp tài liệu** và **Trả lời câu hỏi**) và đối chiếu từng bước với các tệp mã nguồn thực tế trong `app/`.

![Sơ đồ kiến trúc tổng quan TeachBank RAG](images/architecture-overview.png)

## 1. Luồng nạp tài liệu (Document Ingestion Flow)

```mermaid
flowchart LR
    A["Tài liệu nguồn<br/>data/ngan_hang/<br/>PDF, DOCX, TXT"] --> B["Quét tệp an toàn<br/>app/loaders.py: iter_files()"]
    B --> C["Tính hash SHA-256 & kiểm tra trùng<br/>app/loaders.py: file_hash()<br/>app/ingest.py: _indexed_files()"]
    C -->|"Không đổi"| S["Bỏ qua (skipped_files)"]
    C -->|"Mới hoặc đã sửa"| D["Trích xuất & làm sạch NFC<br/>app/loaders.py: load_file(), clean_text()<br/>_effective_date()"]
    D --> E["Tách đoạn theo mục & FAQ<br/>app/loaders.py: split_documents()"]
    E --> F["Tạo Dense + Sparse BM25<br/>app/vectorstore.py: make_embeddings()<br/>make_sparse_embeddings()"]
    F --> G["Ghi nguyên tử & dọn bản cũ<br/>app/ingest.py: _write_chunks()<br/>app/vectorstore.py: ensure_collection()"]
    G --> H[("Qdrant Collection<br/>internal_docs<br/>dense cosine + sparse IDF")]
```

### Đối chiếu từng bước với mã nguồn (Luồng nạp)

| Bước | Thành phần / Hàm thực tế | Nhiệm vụ kỹ thuật |
| --- | --- | --- |
| 1. Quét thư mục | `app/loaders.py` → `iter_files()` | Quét đệ quy các tệp `.pdf`, `.docx`, `.txt`; chặn symlink và Windows reparse point để tránh đọc/xóa nhầm ngoài phạm vi. |
| 2. Nhận diện thay đổi | `app/loaders.py` → `file_hash()`<br/>`app/ingest.py` → `_indexed_files()`, `_path_id()` | Tính SHA-256 nội dung (`doc_id`) và UUID5 của đường dẫn (`source_id`). Tệp không đổi được bỏ qua (idempotent). |
| 3. Đọc & chuẩn hóa | `app/loaders.py` → `load_file()`, `clean_text()`, `_effective_date()` | Dùng `pypdf` (giữ số trang bắt đầu từ 1), `docx2txt`, UTF-8; chuẩn hóa Unicode NFC tiếng Việt; trích xuất ngày hiệu lực ở đầu/chân trang. |
| 4. Chia chunk theo cấu trúc | `app/loaders.py` → `split_documents()`, `_sections()` | Gắn tiền tố `"Tên tài liệu › Mục"` vào đầu mỗi chunk; tách riêng từng cặp Hỏi–Đáp trong FAQ; giữ metadata `source`, `page`, `effective_date`, `section`, `chunk_index`, `language`. |
| 5. Tạo vector & lưu Qdrant | `app/vectorstore.py` → `ensure_collection()`, `make_vectorstore()`<br/>`app/ingest.py` → `_write_chunks()` | Tạo collection gồm vector `dense` (Cosine, `text-embedding-3-small`, 1536 chiều) và `sparse` (`Qdrant/bm25` với `Modifier.IDF`). Ghi đủ batch mới rồi mới xóa điểm cũ; rollback nếu ghi dở dang. |
| 6. Dọn tệp đã xóa | `app/ingest.py` → `ingest(prune=True)` | Khi bật `--prune` và không có tệp lỗi, xóa các điểm thuộc tệp không còn nằm trong thư mục nguồn. |

---

## 2. Luồng trả lời câu hỏi (Question Answering Flow)

```mermaid
flowchart TD
    U["Người dùng nhập câu hỏi<br/>hoặc chọn câu gợi ý<br/>app/ui.py"] --> H["Lấy lịch sử phiên<br/>st.session_state['messages']<br/>app/chain.py: to_messages()"]
    H --> R{"Có lịch sử<br/>hội thoại?"}
    R -->|"Có"| RW["Viết lại câu hỏi độc lập<br/>app/chain.py: RAGPipeline.rewrite()<br/>app/prompts.py: REWRITE_PROMPT"]
    R -->|"Không"| RET
    RW --> RET["Hybrid Search trên Qdrant<br/>app/retriever.py: HybridRetriever.search()"]
    RET --> RR{"Bật Reranker?<br/>RERANK_ENABLED"}
    RR -->|"Có"| CE["Chấm điểm Cross-Encoder & lọc ngưỡng<br/>app/reranker.py: Reranker.rerank()<br/>FastEmbedCrossEncoder"]
    RR -->|"Không"| CHK
    CE --> CHK{"Có đoạn ngữ cảnh<br/>được chọn?"}
    CHK -->|"Không"| NF["Trả lời thiếu thông tin / xã giao<br/>app/chain.py: no_context_reply()<br/>NOT_FOUND_VI / NOT_FOUND_EN"]
    CHK -->|"Có"| GEN["Tạo CONTEXT & gọi LLM streaming<br/>app/chain.py: format_context(), stream()<br/>app/prompts.py: ANSWER_PROMPT"]
    GEN --> UI["Hiển thị token streaming + nguồn<br/>(tài liệu, trang, ngày hiệu lực)<br/>app/ui.py: st.write_stream(), format_sources()"]
    NF --> UI
    UI --> LOG["Ghi TurnTrace & ẩn bí mật<br/>app/chain.py: _log()<br/>app/logging_utils.py: RedactingFormatter"]
```

### Đối chiếu từng bước với mã nguồn (Luồng hỏi đáp)

| Bước | Thành phần / Hàm thực tế | Nhiệm vụ kỹ thuật |
| --- | --- | --- |
| 1. Khởi tạo pipeline | `app/chain.py` → `build_pipeline(settings)`<br/>`app/ui.py` → `_cached_pipeline()` | Tạo `QdrantClient`, `OpenAIEmbeddings`, `FastEmbedSparse`, `QdrantVectorStore`, `ChatOpenAI(stream_usage=True)`, `HybridRetriever` và `Reranker`, cache dùng chung qua `@st.cache_resource`. |
| 2. Cắt lịch sử hội thoại | `app/chain.py` → `to_messages(history, max_history_turns)` | Giữ tối đa `MAX_HISTORY_TURNS` lượt gần nhất (mặc định 6 lượt = 12 message) để tiết kiệm token và tránh loãng ngữ cảnh. |
| 3. Viết lại câu hỏi | `app/chain.py` → `RAGPipeline.rewrite()`<br/>`app/prompts.py` → `REWRITE_PROMPT` | Chỉ chạy khi có lịch sử; thay thế đại từ ("nó", "bước 2", "that") thành đối tượng cụ thể, giữ đúng ngôn ngữ câu hỏi mới nhất. |
| 4. Truy xuất lai | `app/retriever.py` → `HybridRetriever.search(query, k)` | Truy vấn Qdrant ở chế độ `RetrievalMode.HYBRID` (RRF fusion giữa dense cosine và sparse BM25). Lấy `rerank_candidates` (10) khi bật rerank, hoặc `retrieval_top_k` (5) khi tắt. |
| 5. Xếp hạng lại & lọc ngưỡng | `app/reranker.py` → `Reranker.rerank()`, `FastEmbedCrossEncoder` | Chấm điểm từng cặp `(query, chunk)` bằng `BAAI/bge-reranker-v2-m3-int8` (ONNX), chuẩn hóa sigmoid về `[0, 1]`, loại chunk `< rerank_score_threshold` (0.05) và giữ tối đa `top_k` (5). |
| 6. Xử lý khi không có bằng chứng | `app/chain.py` → `no_context_reply()`, `detect_question_language()` | Khi không có chunk nào vượt ngưỡng, không gọi LLM sinh câu trả lời nghiệp vụ; xử lý chào hỏi/cảm ơn đơn giản hoặc trả về `NOT_FOUND_VI` / `NOT_FOUND_EN`. |
| 7. Sinh câu trả lời streaming | `app/chain.py` → `RAGPipeline.stream()`, `format_context()`<br/>`app/prompts.py` → `ANSWER_PROMPT` | Đưa ngữ cảnh vào message `human` riêng biệt (tách khỏi `system` để giảm rủi ro prompt injection); stream từng token về `st.write_stream()`. |
| 8. Trace & bảo vệ dữ liệu | `app/chain.py` → `TurnTrace`, `ContextVar`, `_log()`<br/>`app/logging_utils.py` → `RedactingFormatter` | Tách biệt `last_trace` giữa các phiên Streamlit dùng chung pipeline; log chỉ ghi độ dài câu hỏi, độ trễ, token, chi phí và nguồn — không log nội dung nhạy cảm của người dùng và tự động che `OPENAI_API_KEY`, `QDRANT_API_KEY`, `QDRANT_URL`. |
