# Master prompt: Restyle giao diện Trợ lý ảo TeachBank theo phong cách "flat ink & block shadow"

Bạn là senior product designer kiêm frontend engineer (Streamlit + CSS). Hãy restyle giao diện chat
`app/ui.py` của Trợ lý ảo TeachBank theo phong cách minh họa phẳng mô tả dưới đây, và vẽ logo ngân
hàng đơn giản cùng phong cách. Không thay đổi logic chatbot (pipeline RAG, session state, luồng hỏi
đáp), chỉ đổi phần hiển thị.

## 1. Tinh thần phong cách

Lấy cảm hứng từ minh họa "chiếc ghế được sơn": vật thể màu trắng, viền mực mảnh, đổ một khối bóng
xanh dương đậm, sắc cạnh, kèm vài điểm cam như vệt sơn mới.

- **Phẳng tuyệt đối:** không gradient, không bóng mờ (blur), không glow, không texture.
- **Viền mực mảnh:** mọi bề mặt trắng có viền 1–1.5px màu mực xanh đen.
- **Bóng khối (block shadow):** bóng là khối màu xanh dương đặc, lệch về phải-dưới, không blur.
  Trong CSS: `box-shadow: 4px 4px 0 var(--tb-blue)`.
- **Cam là điểm nhấn hiếm:** chỉ dùng cho hành động chính (nút gửi), trạng thái được chọn, chi tiết
  nhỏ trong logo. Tối đa 1–2 điểm cam trên màn hình.
- **Thoáng:** nền xanh băng rất nhạt, nhiều khoảng trắng, bo góc vừa phải.

## 2. Bảng màu (design tokens)

| Token | Giá trị | Dùng cho |
|---|---|---|
| `--tb-bg` | `#F2F9FE` | Nền trang (xanh băng rất nhạt) |
| `--tb-surface` | `#FFFFFF` | Thẻ, bong bóng chat, ô nhập |
| `--tb-ink` | `#16213E` | Chữ chính, viền mực |
| `--tb-ink-soft` | `#5B6785` | Chữ phụ, chú thích |
| `--tb-blue` | `#0A6BFF` | Bóng khối, link, màu chủ đạo |
| `--tb-blue-tint` | `#E3EEFF` | Nền nhạt khi hover |
| `--tb-orange` | `#FF9A4D` | Điểm nhấn: nút gửi, chi tiết logo |
| `--tb-orange-tint` | `#FFEBDC` | Nền bong bóng tin nhắn người dùng |

Độ tương phản: chữ `--tb-ink` trên nền trắng/xanh băng đạt AA. Không đặt chữ trắng trên nền cam.

## 3. Hình khối và chữ

- **Bo góc:** thẻ, bong bóng chat 14px; nút 12px; logo tile 12px.
- **Viền:** `1.5px solid var(--tb-ink)` cho thẻ, nút, ô nhập.
- **Bóng:** 4px cho phần tử thường; 6px khi hover (kèm `translate(-2px,-2px)`); 1px khi nhấn
  (kèm `translate(3px,3px)`), tạo cảm giác "ấn xuống" như vật thể thật.
- **Font:** "Be Vietnam Pro" (hỗ trợ tiếng Việt tốt), dự phòng `system-ui, sans-serif`. Tiêu đề
  weight 700, thân bài 400, nút 500.
- **Chuyển động:** chỉ dùng `transform` và `box-shadow`, 120ms, ease-out. Tôn trọng
  `prefers-reduced-motion`.

## 4. Logo ngân hàng

Vẽ logo dạng SVG, đơn giản, đọc được ở 24px:

- Ô vuông bo góc trắng, viền mực, có bóng khối xanh lệch phải-dưới (giống bóng chiếc ghế).
- Bên trong là biểu tượng ngân hàng cổ điển tối giản: mái tam giác **màu cam**, thanh ngang, 3 cột,
  bệ. Tất cả viền mực, thân trắng.
- Hai biến thể: `logo-icon.svg` (chỉ biểu tượng) và `logo.svg` (biểu tượng + chữ "TeachBank":
  "Teach" màu mực, "Bank" màu xanh, đậm).
- Tạo thêm avatar cho người dùng cùng phong cách (hình tròn cam nhạt, viền mực, hình người tối giản).

## 5. Áp dụng vào từng thành phần

1. **Theme Streamlit** (`.streamlit/config.toml`): `base="light"`, `primaryColor` xanh,
   `backgroundColor` xanh băng, `secondaryBackgroundColor` trắng, `textColor` mực.
2. **Màn hình chào:** logo icon lớn (~72px) ở giữa, tiêu đề đậm màu mực, dòng phụ màu mực nhạt.
3. **Nút câu hỏi gợi ý:** thẻ trắng, viền mực, bóng khối xanh 4px; hover nhấc lên, nhấn ấn xuống.
   Nội dung căn trái, có biểu tượng đầu dòng.
4. **Bong bóng chat:** trợ lý = thẻ trắng viền mực + bóng xanh; người dùng = nền cam nhạt viền mực,
   không bóng. Avatar dùng logo icon (trợ lý) và avatar người dùng mới.
5. **Ô nhập chat:** trắng, viền mực, bóng xanh; nút gửi nền cam, icon màu mực.
6. **Header khi đang chat:** logo ngang `logo.svg` + nút "Hội thoại mới" kiểu nút phụ (trắng, viền
   mực, bóng nhỏ).
7. **Sidebar:** nền trắng, viền phải mực mảnh; dùng `st.logo` để hiện logo ở góc trên.
8. **Dòng lưu ý cuối trang:** chữ nhỏ màu mực nhạt, hotline in đậm.

## 6. Ràng buộc kỹ thuật

- File SVG đặt trong `app/static/`, đọc bằng đường dẫn tuyệt đối từ `Path(__file__)` để chạy được
  cả local, Docker và Streamlit Cloud.
- CSS gom vào một khối `<style>` duy nhất, dùng biến CSS ở `:root`; selector dựa trên
  `data-testid`/class `st-key-*` của Streamlit, tránh class sinh tự động (`css-xxxx`, `st-emotion-*`).
- Không thêm thư viện mới. Không đổi logic, các test hiện có phải vẫn đỗ.
- Kiểm tra trên trình duyệt ở 2 độ rộng (desktop ~1280px, hẹp ~800px): màn hình chào, sau khi
  hỏi một câu, và bấm "Hội thoại mới".
