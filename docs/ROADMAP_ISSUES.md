# TeachBank RAG Chatbot và các issue trên GitHub

Mỗi issue bên dưới liên kết đến tiêu chí nghiệm thu và lịch sử thay đổi trên GitHub. Xem [các pull request đã merge](https://github.com/AsisiAhihihi/CS311-Chatbot/pulls?q=is%3Apr+is%3Amerged) để kiểm tra phần triển khai.

| Issue | Nơi kiểm tra |
|---|---|
| [#1 Phạm vi và dữ liệu](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/1) | [Phạm vi hỗ trợ](SCOPE_KNOWLEDGE_BASE.md) |
| [#2 Nạp tài liệu](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/2) | [Kiểm thử bộ nạp](../tests/test_ingest.py) |
| [#3 Qdrant và tìm kiếm kết hợp](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/3) | [Kiểm thử tìm kiếm](../tests/test_retriever.py) |
| [#4 Xếp hạng](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/4) | [Kiểm thử xếp hạng](../tests/test_reranker.py) |
| [#5 Hội thoại](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/5) | [Kiểm thử RAG](../tests/test_chain.py) |
| [#6 Streamlit](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/6) | [Kiểm thử giao diện](../tests/test_ui.py) |
| [#7 Cấu hình và log](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/7) | [Kiểm thử dữ liệu trong log](../tests/test_logging_utils.py) |
| [#8 Đánh giá](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/8) | [Ma trận và kết quả](../eval/TEST_MATRIX.md) |
| [#9 Docker](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/9) | [Cách chạy](../README.md#quick-start) |
| [#10 Demo](https://github.com/AsisiAhihihi/CS311-Chatbot/issues/10) | [Hướng dẫn và video](GUIDE_FOR_LECTURER_VI.md) |

## Epic: Build a document-grounded banking assistant

**Mục tiêu:** xây dựng chatbot hỏi đáp trên bộ tài liệu ngân hàng mẫu, có thể truy xuất nguồn, xử lý hội thoại nối tiếp, từ chối khi thiếu bằng chứng, chạy được bằng Docker và có đánh giá cơ bản.

## Issue 1 — Define the chatbot scope and sample knowledge base

**Mục tiêu:** xác định người dùng, nhóm câu hỏi, định dạng tài liệu và giới hạn của chatbot.

**Công việc:**

- Xác định phạm vi hỏi đáp: tài khoản, thẻ, tiết kiệm, khoản vay, phí và dịch vụ.
- Tạo bộ dữ liệu TeachBank giả lập bằng PDF, DOCX và TXT.
- Lưu nội dung nguồn có thể chỉnh sửa và cấu hình tên ngân hàng riêng với mã nguồn.

**Tiêu chí hoàn thành:**

- Có tài liệu nguồn, dữ liệu mẫu và câu hỏi đại diện cho các nhóm chủ đề.
- Tài liệu ghi rõ dữ liệu là giả lập và chatbot không thực hiện giao dịch.

**Phụ thuộc:** không.

## Issue 2 — Build document loading, normalization, and chunking

**Mục tiêu:** biến các tệp nguồn thành những đoạn văn bản có cấu trúc để truy xuất.

**Công việc:**

- Đọc PDF, DOCX và TXT; chuẩn hóa Unicode và khoảng trắng.
- Chia theo tiêu đề/mục, giữ metadata như nguồn, trang và ngày hiệu lực.
- Nhận diện file đã nạp, file thay đổi và file bị xóa để ingest có thể chạy lại an toàn.

**Tiêu chí hoàn thành:**

- Loader xử lý được các định dạng mẫu và trả về văn bản cùng metadata.
- Chunk giữ được ngữ cảnh tên tài liệu/mục; file không đổi không bị nạp trùng.
- Có unit test cho loader, chunking, metadata và hành vi ingest lặp lại.

**Phụ thuộc:** Issue 1.

## Issue 3 — Set up Qdrant and hybrid retrieval

**Mục tiêu:** lưu và tìm đoạn tài liệu theo ngữ nghĩa lẫn từ khóa.

**Công việc:**

- Khởi tạo Qdrant collection và dense embeddings.
- Bổ sung sparse BM25 và hybrid search.
- Cấu hình URL, collection, embedding model và số kết quả qua biến môi trường.

**Tiêu chí hoàn thành:**

- Có thể ingest bộ tài liệu mẫu vào Qdrant.
- Truy vấn trả về các đoạn phù hợp cùng metadata nguồn.
- Có kiểm thử cho tìm kiếm và trường hợp collection rỗng.

**Phụ thuộc:** Issue 2.

## Issue 4 — Add reranking for retrieved passages

**Mục tiêu:** xếp hạng lại các ứng viên để context đưa vào mô hình liên quan hơn.

**Công việc:**

- Tích hợp cross-encoder đa ngôn ngữ chạy local qua FastEmbed/ONNX.
- Chấm điểm ứng viên, áp dụng ngưỡng và giới hạn số chunk được chọn.
- Cho phép tắt reranker bằng cấu hình để so sánh hoặc chạy trên máy yếu.

**Tiêu chí hoàn thành:**

- Reranker trả kết quả theo thứ tự điểm và loại được ứng viên dưới ngưỡng.
- Pipeline vẫn hoạt động khi reranker tắt hoặc không có kết quả phù hợp.
- Có kiểm thử cho reranking, threshold và chế độ tắt.

**Phụ thuộc:** Issue 3.

## Issue 5 — Implement the conversational RAG pipeline

**Mục tiêu:** xử lý câu hỏi, truy xuất context và tạo câu trả lời có kiểm soát.

**Công việc:**

- Viết lại câu hỏi nối tiếp dựa trên lịch sử hội thoại.
- Kết hợp retrieval và reranking trước khi gửi context cho LLM.
- Viết prompt yêu cầu bám tài liệu, không bịa khi thiếu bằng chứng và xử lý ngoài phạm vi.
- Trả lời streaming và hỗ trợ tiếng Việt/tiếng Anh.

**Tiêu chí hoàn thành:**

- Câu hỏi độc lập và câu hỏi nối tiếp đều chạy qua pipeline.
- Khi không có tài liệu liên quan, bot nói rõ chưa tìm thấy thông tin.
- Có thể xem trace của truy vấn, chunk được chọn, độ trễ và token.
- Có unit test với LLM giả, không cần API key.

**Phụ thuộc:** Issue 3 và Issue 4.

## Issue 6 — Build the Streamlit chat interface

**Mục tiêu:** cho người dùng tương tác với chatbot qua giao diện trình duyệt.

**Công việc:**

- Tạo màn hình chào, câu hỏi gợi ý, khu vực hội thoại và trạng thái streaming.
- Lưu lịch sử hội thoại trong session hiện tại.
- Thêm nhận diện thương hiệu mẫu và thông tin cấu hình hệ thống.

**Tiêu chí hoàn thành:**

- Người dùng gửi câu hỏi và nhận câu trả lời từ pipeline.
- Có thể bắt đầu hội thoại mới; tải lại trang sẽ xóa lịch sử phiên.
- Giao diện hiển thị được lỗi dịch vụ mà không làm lộ API key.

**Phụ thuộc:** Issue 5.

## Issue 7 — Add configuration, logging, and safe secret handling

**Mục tiêu:** cấu hình ứng dụng từ môi trường, theo dõi hoạt động và không commit bí mật.

**Công việc:**

- Đọc cấu hình từ `.env` và cung cấp `.env.example` không chứa secret.
- Ghi log cục bộ về nguồn, điểm truy xuất, độ trễ, token và chi phí ước tính.
- Bỏ qua `.env`, dữ liệu runtime, cache và cấu hình IDE trong Git.

**Tiêu chí hoàn thành:**

- Có thể cấu hình API key, model, Qdrant, retrieval và logging mà không sửa mã nguồn.
- Log được ghi cục bộ theo định dạng có thể kiểm tra.
- Không có API key hoặc file môi trường cá nhân trong danh sách Git được theo dõi.

**Phụ thuộc:** Issue 5.

## Issue 8 — Add tests and retrieval/safety evaluation

**Mục tiêu:** kiểm tra logic và đo chất lượng câu trả lời trên bộ câu hỏi mẫu.

**Công việc:**

- Viết unit test cho loaders, ingestion, retriever, reranker, pipeline và logging.
- Tạo bộ câu hỏi có đáp án chuẩn và ca thử về hallucination, privacy, prompt injection, completeness và scope.
- Tạo script chạy RAGAS và safety; ghi rõ khi nào cần OpenAI API.

**Tiêu chí hoàn thành:**

- Unit test chạy không cần OpenAI.
- Có thể chạy dry-run bộ ca safety.
- Báo cáo đánh giá mô tả dataset, cấu hình, kết quả và giới hạn; không tuyên bố vượt quá bằng chứng.

**Phụ thuộc:** Issue 5; có thể triển khai song song với Issue 6 và Issue 7.

## Issue 9 — Package the app with Docker Compose

**Mục tiêu:** giúp người khác khởi chạy ứng dụng và Qdrant theo quy trình lặp lại được.

**Công việc:**

- Tạo Docker image cho ứng dụng.
- Khai báo Qdrant, health check, volume dữ liệu và cache model trong Compose.
- Ghi lại lệnh khởi động, nạp dữ liệu, xem log và dừng dịch vụ.

**Tiêu chí hoàn thành:**

- Người mới có thể cấu hình `.env`, khởi động Qdrant/app và nạp tài liệu theo README.
- Có health check và dữ liệu runtime không bị commit vào Git.
- Hướng dẫn nêu rõ yêu cầu máy và chi phí API có thể phát sinh.

**Phụ thuộc:** Issue 6 và Issue 7.

## Issue 10 — Prepare documentation and project demo

**Mục tiêu:** giúp giảng viên hiểu, chạy thử và đánh giá chatbot.

**Công việc:**

- Viết README giới thiệu dự án, kiến trúc, công nghệ và quick start.
- Viết hướng dẫn người đánh giá và thêm ảnh giao diện.
- Chuẩn bị slide, video demo, ma trận đánh giá và backlog issue.

**Tiêu chí hoàn thành:**

- README có thể giúp người đọc hiểu mục tiêu và bắt đầu chạy dự án.
- Hướng dẫn nêu rõ giới hạn và các bước demo.
- Tệp video lớn được quản lý bằng Git LFS; secret và file máy cá nhân không được đưa lên repo.

**Phụ thuộc:** Issue 1–9.

## Thứ tự thực hiện gợi ý

```text
1 → 2 → 3 → 4 → 5 → 6 → 9 → 10
                  ├→ 7 ─┘
                  └→ 8
```

Trạng thái hiện tại có thể xem trong [danh sách issue](https://github.com/AsisiAhihihi/CS311-Chatbot/issues?q=is%3Aissue).
