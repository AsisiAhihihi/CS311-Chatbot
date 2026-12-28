# TeachBank RAG Chatbot

TeachBank RAG Chatbot là trợ lý ảo hỏi đáp dựa trên tài liệu (Retrieval-Augmented Generation) cho một ngân hàng giả lập phục vụ môn học **CS311**. Hệ thống kết hợp tìm kiếm lai (**Hybrid Search**: Dense Embeddings + Sparse BM25 trên Qdrant), xếp hạng lại bằng **Cross-Encoder Reranker** chạy cục bộ, ghi nhớ hội thoại có viết lại câu hỏi và giao diện **Streamlit** tiếng Việt.

> **Lưu ý:** TeachBank và toàn bộ 22 tài liệu trong `data/ngan_hang/` là dữ liệu giả lập phục vụ học tập, không đại diện cho bất kỳ ngân hàng thực tế nào. Chatbot chỉ tra cứu thông tin, không thực hiện giao dịch và không yêu cầu mật khẩu, mã PIN hay OTP.

## Kiến trúc tổng quan

![Sơ đồ kiến trúc TeachBank RAG](docs/images/architecture-overview.png)

Xem đối chiếu chi tiết hai luồng **Nạp tài liệu** và **Trả lời câu hỏi** với từng tệp mã nguồn trong [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Tính năng chính

- **Nạp tài liệu thông minh & idempotent (`app/loaders.py`, `app/ingest.py`, `app/vectorstore.py`):** Hỗ trợ PDF, DOCX, TXT; chuẩn hóa Unicode NFC cho tiếng Việt; tách đoạn theo cấu trúc tiêu đề/FAQ; tự động trích xuất ngày hiệu lực (`effective_date`); bỏ qua tệp chưa đổi theo SHA-256 và hỗ trợ `--prune` / `--recreate`.
- **Truy xuất lai + Rerank (`app/retriever.py`, `app/reranker.py`):** Kết hợp vector dày (`text-embedding-3-small`) và vector thưa (`Qdrant/bm25` với IDF) trong Qdrant, sau đó lọc và xếp hạng lại bằng `BAAI/bge-reranker-v2-m3-int8` qua FastEmbed ONNX (không cần GPU).
- **Hội thoại nhiều lượt & kiểm soát an toàn (`app/chain.py`, `app/prompts.py`):** Viết lại câu hỏi nối tiếp thành truy vấn độc lập; phát hiện ngôn ngữ Việt/Anh; tách biệt `CONTEXT` khỏi `system prompt`; từ chối bịa đặt khi thiếu bằng chứng (`NOT_FOUND_VI` / `NOT_FOUND_EN`); lưu `TurnTrace` theo từng phiên qua `ContextVar` và che thông tin bí mật trong log (`app/logging_utils.py`).
- **Giao diện Streamlit tiếng Việt (`app/ui.py`, triển khai tại Issue #6):** Hỗ trợ máy tính và điện thoại, màn hình chào kèm câu hỏi gợi ý, trả lời dạng streaming, lịch sử lưu trong `st.session_state`, nút tạo hội thoại mới, hiển thị nguồn trích dẫn (tên tệp, số trang, ngày hiệu lực), bảng trạng thái Qdrant/model và thông báo lỗi thân thiện không lộ API key.
- **Bộ kiểm thử & đánh giá (`eval/`, `tests/`, triển khai tại Issue #8):** Bộ 20 câu hỏi tham chiếu song ngữ Việt–Anh (`eval/dataset_qa.json`), 18 ca kiểm thử an toàn trên 7 nhóm (`eval/dataset_safety.json`), công cụ `eval/run_eval.py` hỗ trợ `--dry-run`, `--limit`, tương thích `ragas==0.4.4` và xuất biểu mẫu CSV chấm `Pass` / `Fail` / `Review`.

## Cấu trúc dự án

| Đường dẫn | Vai trò |
| --- | --- |
| `app/ui.py`, `app/static/` | Giao diện Streamlit tiếng Việt và bộ nhận diện SVG của TeachBank |
| `app/chain.py`, `app/prompts.py` | Pipeline RAG hội thoại (`rewrite → retrieve → rerank → generate/stream`) và prompt hệ thống |
| `app/loaders.py`, `app/ingest.py` | Đọc PDF/DOCX/TXT, làm sạch NFC, tách chunk theo mục/FAQ, nạp idempotent vào Qdrant |
| `app/retriever.py`, `app/reranker.py`, `app/vectorstore.py` | Hybrid Search Qdrant (dense + BM25/IDF) và Cross-Encoder Reranker cục bộ |
| `app/config.py`, `app/logging_utils.py` | Cấu hình Pydantic Settings và logging xoay vòng có lọc bí mật (`RedactingFormatter`) |
| `data/ngan_hang/`, `tools/bank_docs/` | 22 tài liệu ngân hàng giả lập và bộ sinh tài liệu từ Markdown |
| `eval/` | Bộ dữ liệu QA/Safety, runner `run_eval.py` và ma trận đánh giá `TEST_MATRIX.md` (Issue #8) |
| `tests/` | Kiểm thử tự động backend, giao diện AppTest và bộ đánh giá |
| `docker/` | `Dockerfile` multi-stage và `compose.yml` chạy Qdrant + Streamlit |
| `docs/` | Phạm vi tri thức, kiến trúc, hướng dẫn giảng viên, kịch bản demo và slide thuyết trình |

## Tài liệu liên quan

- [`docs/SCOPE_KNOWLEDGE_BASE.md`](docs/SCOPE_KNOWLEDGE_BASE.md) — Phạm vi chatbot và danh mục bộ tri thức mẫu TeachBank.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Sơ đồ kiến trúc chi tiết hai luồng nạp tài liệu & hỏi đáp đối chiếu với source code.
- [`docs/HUONG_DAN_GIANG_VIEN.md`](docs/HUONG_DAN_GIANG_VIEN.md) — Hướng dẫn giảng viên chạy thử, nạp dữ liệu, kiểm tra kết quả đánh giá và xử lý lỗi thường gặp.
- [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) — Kịch bản thuyết trình 15–20 phút và kịch bản demo 5 tình huống trọng tâm.
- [`docs/TeachBank_RAG_Presentation.pptx`](docs/TeachBank_RAG_Presentation.pptx) — Bộ slide thuyết trình dự án.
- `eval/TEST_MATRIX.md` *(trên nhánh Issue #8)* — Ma trận kiểm thử, kết quả thực tế và giới hạn đánh giá.
