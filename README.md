# Kiến trúc TeachBank RAG Chatbot

TeachBank RAG Chatbot là hệ thống hỏi đáp dựa trên tài liệu của một ngân hàng giả lập. Hệ thống dùng Retrieval-Augmented Generation (RAG) để tìm các đoạn tài liệu liên quan trước khi tạo câu trả lời. Tài liệu và số liệu TeachBank chỉ phục vụ mục đích học tập.

## Tổng quan

```mermaid
flowchart LR
    subgraph INGEST[Chuẩn bị dữ liệu]
        A[PDF, DOCX, TXT] --> B[Đọc và chuẩn hóa]
        B --> C[Chia đoạn theo mục]
        C --> D[Dense embedding và BM25]
        D --> E[(Qdrant)]
    end
    subgraph CHAT[Trả lời câu hỏi]
        F[Câu hỏi và lịch sử hội thoại] --> G[Viết lại câu hỏi nối tiếp]
        G --> H[Tìm kiếm kết hợp]
        E --> H
        H --> I[Xếp hạng lại]
        I --> J[Tạo ngữ cảnh]
        J --> K[Mô hình ngôn ngữ]
        K --> L[Câu trả lời]
    end
```

## Luồng chuẩn bị dữ liệu

1. **Đọc tài liệu**  `app/loaders.py` trích xuất văn bản từ PDF, DOCX và TXT, chuẩn hóa nội dung và giữ thông tin nguồn.
2. **Chia đoạn**  `app/ingest.py` tách nội dung theo tài liệu và mục, gắn metadata như tên nguồn, trang và ngày hiệu lực khi có.
3. **Lập chỉ mục**  `app/vectorstore.py` tạo dense embedding, biểu diễn từ khóa BM25 và lưu các đoạn trong Qdrant. Quá trình nạp có thể chạy lại khi tài liệu thay đổi.

Bộ dữ liệu mẫu nằm trong [`data/ngan_hang/`](data/ngan_hang/). Nội dung gốc và công cụ tạo tài liệu nằm trong [`tools/bank_docs/`](tools/bank_docs/).

## Luồng trả lời câu hỏi

1. **Xử lý hội thoại**  `app/chain.py` nhận câu hỏi cùng lịch sử và viết lại câu hỏi nối tiếp thành truy vấn rõ nghĩa khi cần.
2. **Tìm tài liệu**  `app/retriever.py` kết hợp tìm kiếm theo ngữ nghĩa và từ khóa trong Qdrant.
3. **Chọn ngữ cảnh**  `app/reranker.py` có thể dùng cross-encoder để xếp hạng lại và lọc các đoạn tìm được.
4. **Tạo câu trả lời**  `app/chain.py` đưa các đoạn đã chọn vào prompt trong `app/prompts.py`, gọi mô hình ngôn ngữ và hỗ trợ trả lời theo luồng. Khi không có đoạn phù hợp, pipeline trả về thông báo thiếu thông tin.
5. **Hiển thị**  `app/ui.py` là điểm tích hợp Streamlit với pipeline. Trace của mỗi lượt hỏi giữ thông tin nguồn, độ trễ và lượng token để giao diện hoặc công cụ đánh giá sử dụng.

## Thành phần chính

| Thành phần | Công nghệ hoặc vị trí trong mã nguồn |
| --- | --- |
| Giao diện | Streamlit, `app/ui.py` |
| Pipeline hội thoại | LangChain, `app/chain.py` |
| Mô hình tạo câu trả lời và dense embedding | OpenAI, cấu hình trong `app/config.py` |
| Tìm kiếm kết hợp và lưu trữ | Qdrant, `app/retriever.py`, `app/vectorstore.py` |
| Xếp hạng lại | FastEmbed và cross-encoder, `app/reranker.py` |
| Nạp tài liệu | `app/loaders.py`, `app/ingest.py` |
| Kiểm thử | `tests/` |
| Đóng gói | `Dockerfile`, `docker-compose.yml` |

Xem [`docs/SCOPE_KNOWLEDGE_BASE.md`](docs/SCOPE_KNOWLEDGE_BASE.md) để biết phạm vi câu hỏi và nguồn dữ liệu mẫu.
