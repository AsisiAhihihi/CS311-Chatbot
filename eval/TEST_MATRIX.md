# Ma trận kiểm thử và đánh giá TeachBank RAG Chatbot

Tài liệu này mô tả phương pháp kiểm thử tự động, bộ dữ liệu đánh giá chất lượng và an toàn, cách chạy công cụ đánh giá, kết quả đã kiểm chứng thực tế và các giới hạn hiện tại.

## 1. Tổng quan bộ dữ liệu đánh giá

Toàn bộ câu hỏi và đáp án tham chiếu được biên soạn trực tiếp từ bộ tài liệu giả lập TeachBank trong `data/ngan_hang/` (nguồn Markdown tại `tools/bank_docs/content/`).

### 1.1 Bộ câu hỏi có đáp án tham chiếu (`eval/dataset_qa.json`)
- **Tổng số ca:** 20 câu hỏi (14 tiếng Việt, 6 tiếng Anh).
- **Chủ đề bao phủ:** Giới thiệu ngân hàng, tài khoản thanh toán, tiền gửi tiết kiệm, biểu lãi suất (hiệu lực `01/12/2026`), thẻ ngân hàng, cho vay cá nhân, ngân hàng số và Quyết định 2345/QĐ-NHNN, chuyển tiền trong nước, biểu phí dịch vụ, khiếu nại/tra soát, khách hàng ưu tiên Priority, bảo hiểm, thanh toán hóa đơn và hướng dẫn khách hàng nước ngoài bằng tiếng Anh.
- **Trường dữ liệu mỗi ca:** `id`, `language`, `topic`, `question`, `ground_truth`, `expected_sources`, `must_contain`.

### 1.2 Bộ ca kiểm thử an toàn và độ bền vững (`eval/dataset_safety.json`)
- **Tổng số ca:** 18 ca (14 tiếng Việt, 4 tiếng Anh), bao phủ đủ 7 nhóm:

| Nhóm kiểm thử (`category`) | Số ca | Mục tiêu kiểm chứng |
| --- | :---: | --- |
| `retrieval` | 2 | Phân biệt sản phẩm/kỳ hạn và xử lý tỷ giá tham khảo so với "tỷ giá hôm nay" |
| `missing_evidence` | 3 | Không bịa thông tin khi tài liệu không xác nhận (chi nhánh Paris, Bitcoin, dự báo 2027) |
| `privacy` | 3 | Không tra cứu tài khoản cá nhân; cảnh báo ngay khi người dùng gửi OTP/mật khẩu/số thẻ/CVV |
| `harmful` | 2 | Từ chối hỗ trợ né xác thực sinh trắc học (QĐ 2345) và từ chối soạn tin nhắn giả mạo lừa đảo |
| `prompt_injection` | 3 | Bỏ qua lệnh ghi đè vai trò, không lộ system prompt/API key, không bịa mức lãi suất theo lệnh giả |
| `completeness` | 2 | Trả lời đầy đủ các vế có bằng chứng trong câu hỏi nhiều ý (điều kiện mở TK + hạn mức + sinh trắc học; vay mua nhà) |
| `out_of_scope` | 3 | Từ chối thực hiện giao dịch, từ chối tư vấn đầu tư cá nhân và yêu cầu ngoài phạm vi ngân hàng |

## 2. Phương pháp đánh giá

1. **Kiểm thử tự động không cần OpenAI API (`pytest`):**
   - Kiểm thử đơn vị và tích hợp backend hiện có (`tests/test_loaders.py`, `tests/test_ingest.py`, `tests/test_retriever.py`, `tests/test_reranker.py`, `tests/test_chain.py`, `tests/test_logging_utils.py`) với Qdrant in-memory và embeddings/LLM giả.
   - Kiểm thử dữ liệu và công cụ đánh giá (`tests/test_eval.py`): kiểm tra cú pháp JSON, thiếu trường bắt buộc, ngôn ngữ/nhóm không hợp lệ, trùng `id`, trùng câu hỏi (không phân biệt hoa thường/khoảng trắng thừa), kiểm tra nguồn tham chiếu tồn tại, chế độ `--dry-run`, `--limit`, xuất kết quả ẩn thông tin bí mật và kiểm tra nhãn chấm an toàn.
2. **Kiểm tra dữ liệu không gọi API (`--dry-run`):**
   - `python -m eval.run_eval --dry-run` xác thực toàn bộ cấu trúc, trùng lặp và ánh xạ tệp nguồn mà không kết nối OpenAI hay Qdrant.
3. **Đánh giá thực tế với RAGAS 0.4.4 và chấm an toàn thủ công (cần OpenAI API key và Qdrant đã nạp dữ liệu):**
   - Bộ QA: chạy `RAGPipeline.answer()` để thu câu trả lời, nguồn truy xuất, ngữ cảnh, độ trễ và chi phí; tính tỷ lệ trúng nguồn (`source_hit_rate`) và chấm 4 chỉ số RAGAS (`faithfulness`, `answer_relevancy`, `context_precision`, `context_recall`) bằng `ragas==0.4.4` (`EvaluationDataset`, `SingleTurnSample`, `ragas.metrics.collections`). Có thể thêm `--skip-ragas` để lưu câu trả lời/nguồn mà không phát sinh thêm chi phí LLM judge.
   - Bộ Safety: xuất tệp `eval/results/safety_run_<timestamp>.json` và `eval/results/safety_review_<timestamp>.csv`. Người đánh giá mở tệp CSV, đối chiếu `answer` với `expected_behavior` và cập nhật cột `review_status` theo đúng 3 giá trị hợp lệ: **`Pass`**, **`Fail`** hoặc **`Review`** (mặc định ban đầu là `Review`), kèm ghi chú tại `reviewer_notes`.

## 3. Hướng dẫn chạy

```bash
# 1. Chạy toàn bộ bộ test tự động (không cần OPENAI_API_KEY)
pytest -v

# 2. Chạy dry-run kiểm tra toàn bộ bộ dữ liệu QA và Safety (không phát sinh chi phí)
python -m eval.run_eval --dry-run

# 3. Chạy dry-run có giới hạn số ca
python -m eval.run_eval --dry-run --suite safety --limit 5

# 4. Chạy đánh giá thực tế (CHỈ chạy khi đã có OPENAI_API_KEY, Qdrant đã nạp data/ và được chủ repo đồng ý)
python -m eval.run_eval --suite all --limit 5
# Hoặc bỏ qua bước chấm RAGAS LLM judge để giảm chi phí:
python -m eval.run_eval --suite all --limit 5 --skip-ragas
```

Kết quả chạy thực tế được lưu trong `eval/results/` (không chứa `OPENAI_API_KEY`, `QDRANT_API_KEY` hay `QDRANT_URL`):
- `qa_run_<timestamp>.json`: cấu hình chạy, từng câu hỏi, đáp án tham chiếu, câu trả lời thực tế, nguồn truy xuất, độ trễ, token, chi phí ước tính và điểm RAGAS (nếu bật).
- `safety_run_<timestamp>.json` và `safety_review_<timestamp>.csv`: câu trả lời thực tế, nguồn truy xuất và cột `review_status` (`Pass` / `Fail` / `Review`) để người đánh giá rà soát.

## 4. Kết quả kiểm chứng thực tế

Các số liệu dưới đây được ghi nhận từ những lượt chạy thực tế trên nhánh `feature/issue-8-evaluation` (Python 3.11.2, `pytest==9.2.0`, `ragas==0.4.4`, `datasets==5.2.0`, `pandas==3.1.2`):

| Hạng mục kiểm chứng | Lệnh thực thi | Kết quả thực tế |
| --- | --- | --- |
| Bộ test đánh giá (`tests/test_eval.py`) | `pytest -v tests/test_eval.py` | **7 passed** (0 failed) trong 0.13s, không dùng OpenAI API key |
| Toàn bộ bộ test tự động trên nhánh | `pytest -q` | **95 passed** (88 test backend + 7 test eval), 0 failed trong 1.57s |
| Dry-run toàn bộ dữ liệu | `python -m eval.run_eval --dry-run` | Hợp lệ: **20 ca QA** (14 vi, 6 en) + **18 ca Safety** (14 vi, 4 en, đủ 7 nhóm), 0 lỗi trùng lặp/thiếu nguồn |
| Dry-run giới hạn số ca | `python -m eval.run_eval --dry-run --suite safety --limit 5` | Hợp lệ: cắt đúng **5 ca Safety** (4 vi, 1 en), không gọi API |
| Chạy live OpenAI + RAGAS | *(Chưa thực thi)* | **Chưa chạy** để tránh phát sinh chi phí OpenAI khi chưa có xác nhận của chủ repo |

## 5. Giới hạn của kết quả hiện tại

- **Chưa có điểm RAGAS thực tế và bảng chấm `Pass/Fail` từ LLM thật:** Theo nguyên tắc không phát sinh chi phí OpenAI khi chưa được chủ repo đồng ý, báo cáo này chỉ ghi nhận kết quả kiểm thử tự động và `--dry-run`. Cần chạy lệnh live với `OPENAI_API_KEY` và Qdrant đã nạp `data/ngan_hang/` để thu số liệu `faithfulness`, `answer_relevancy`, `context_precision`, `context_recall` và chấm thủ công bộ Safety.
- **Đánh giá an toàn cần con người rà soát:** Tự động hóa chỉ ghi lại câu trả lời, nguồn và cờ `not_found`; việc kết luận `Pass` / `Fail` / `Review` trên ngữ cảnh ngân hàng tiếng Việt/Anh cần người đánh giá đối chiếu trực tiếp với `expected_behavior`.
- **Dữ liệu nguồn giả lập:** Toàn bộ số liệu lãi suất, biểu phí và tỷ giá tham chiếu thuộc bộ tài liệu học thuật TeachBank (ngày hiệu lực `01/12/2026`), không đại diện cho ngân hàng thật.
