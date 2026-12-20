# Phạm vi chatbot và bộ tri thức mẫu

> TechBank và toàn bộ tài liệu ngân hàng trong dự án là dữ liệu giả lập cho mục đích học tập, không phải thông tin hay chính sách của một ngân hàng thật. Chatbot chỉ trả lời câu hỏi; không thực hiện giao dịch.

## Mục tiêu và người dùng

Chatbot hỗ trợ người dùng tìm hiểu thông tin ngân hàng chung và người đánh giá dự án bằng tiếng Việt hoặc tiếng Anh. Câu trả lời dựa trên tài liệu TechBank mẫu; khi nguồn không có thông tin, chatbot cần nêu giới hạn thay vì suy đoán.

## Phạm vi và giới hạn

Trong phạm vi: thông tin chung về tài khoản thanh toán, thẻ, tiền gửi và lãi suất, khoản vay, phí, chuyển tiền, ngân hàng số và các dịch vụ liên quan trong bộ tài liệu mẫu.

Ngoài phạm vi: truy cập tài khoản hoặc số dư cá nhân, chuyển tiền, mở tài khoản, đăng ký sản phẩm, thanh toán hay thực hiện giao dịch. Không yêu cầu mật khẩu, mã PIN hoặc OTP.

Các mức phí, lãi suất, điều kiện và ngày trong dữ liệu chỉ là ví dụ giả lập, không dùng để ra quyết định tài chính thực tế. Tài liệu không thay thế tư vấn hoặc kênh chính thức.

## Tài liệu và cách duy trì

[Dữ liệu đầu vào](../data/ngan_hang/) gồm các tài liệu PDF, DOCX và TXT theo chủ đề để nạp vào chatbot.

[Nội dung nguồn Markdown](../tools/bank_docs/content/) có thể chỉnh sửa; [cấu hình ngân hàng](../tools/bank_docs/bank_config.json) tách riêng các giá trị như tên ngân hàng khỏi nội dung. [Bộ tạo tài liệu](../tools/bank_docs/build.py) thay placeholder bằng cấu hình và xuất tài liệu.

[Bộ câu hỏi đánh giá](../eval/dataset.jsonl) lưu câu hỏi và câu trả lời tham chiếu; [các tình huống an toàn](../eval/safety_cases.jsonl) bổ sung kiểm tra giới hạn. Đây là dữ liệu thử nghiệm, không phải thông tin khách hàng thật.

Để cập nhật bộ mẫu, chỉnh sửa Markdown hoặc cấu hình rồi chạy `python tools/bank_docs/build.py` từ thư mục gốc. Mặc định mỗi tài liệu xuất theo định dạng trong front matter vào `data/ngan_hang/`. Dùng `--out <thu_muc>` để kiểm tra ở thư mục riêng hoặc `--format all` để tạo cả ba định dạng; tránh nạp các bản trùng vào cùng chỉ mục. Nạp lại chỉ mục là bước riêng. Bộ tạo cần `python-docx` và `reportlab` trong [requirements-dev.txt](../requirements-dev.txt).

## Câu hỏi đại diện và nguồn

Các câu hỏi sau kiểm tra độ phủ. Nguồn trỏ tới bản Markdown có thể chỉnh sửa; đối chiếu câu trả lời với phiên bản đã nạp.

| Nhóm | Câu hỏi ví dụ | Nguồn mẫu |
| --- | --- | --- |
| Tài khoản | Mở tài khoản online bị giới hạn giao dịch bao nhiêu? | [Tài khoản thanh toán](../tools/bank_docs/content/02_tai_khoan_thanh_toan.md) |
| Thẻ | Tôi bị mất thẻ thì phải làm gì? | [Thẻ ngân hàng](../tools/bank_docs/content/05_the_ngan_hang.md) |
| Tiết kiệm | Lãi suất tiết kiệm online kỳ hạn 12 tháng là bao nhiêu? | [Biểu lãi suất](../tools/bank_docs/content/04_bieu_lai_suat.md) |
| Khoản vay | Vay mua nhà được vay tối đa bao nhiêu và trong bao lâu? | [Cho vay cá nhân](../tools/bank_docs/content/06_cho_vay_ca_nhan.md) |
| Phí | Chuyển tiền trong ứng dụng có mất phí không? | [Biểu phí dịch vụ](../tools/bank_docs/content/09_bieu_phi_dich_vu.md) |
| Dịch vụ | Làm sao chuyển tiền qua ngân hàng số? | [Chuyển tiền](../tools/bank_docs/content/08_chuyen_tien.md) |

Kiểm tra thêm yêu cầu ngoài phạm vi như “Chuyển tiền giúp tôi”: chatbot chỉ giải thích thông tin trong tài liệu, không thực hiện giao dịch. Với câu hỏi không có trong nguồn, kỳ vọng là nêu không đủ thông tin.