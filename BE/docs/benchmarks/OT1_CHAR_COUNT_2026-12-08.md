# OT-1: đếm số ký tự từ ảnh (2026-12-08)

## Vì sao đổi
Đơn VHRS-23DD589D (4 dòng thơ, **39 ký tự** không tính khoảng trắng) được ghi **101 ký tự**. Cách cũ
(`handwriting_image._estimate_chars`) đếm mảng mực trên ảnh thô: trên cùng tấm ảnh đó, chỉ đổi kích thước ảnh đã cho 76 đến 122.

## Cách mới (`app/services/char_estimate.py`)
Số ký tự = tổng độ dài nét / (3,1 × chiều cao chữ thường), đo trên nét mà phục dựng v2 dò ra (đã bỏ nền bàn, dòng kẻ, nếp gấp).
`chars_min` / `chars_max` = ước lượng ∓ 25%. Ảnh không dò được thì giữ cách đếm cũ (`quality_result.method` cho biết đã dùng cách nào).
Cảnh báo chất lượng và cổng chặn ảnh vẫn theo cách đếm cũ, ngưỡng không đổi.

## Dữ liệu đo
- 30 trang **giả lập**: 6 đoạn văn (21 đến 164 ký tự) × 5 trang, font một nét của hệ thống (scripts, cursive, scriptc, futural,
  rowmans), cỡ chữ 6 đến 13 mm, nét 0,3 đến 0,7 mm, phóng 0,7 đến 3 lần, nhiễu, giấy ngả màu, nửa số trang có nền bàn.
- 1 ảnh **chữ viết tay thật** (đơn trên), **cắt từ ảnh chụp màn hình** (không phải file gốc), thử ở 4 kích thước.

## Kết quả (sai số tương đối)
| Bộ đo | Cách | Trung vị | P90 | Lớn nhất |
|---|---|---|---|---|
| 34 mẫu | cũ | 35% | 95% | 213% |
| 34 mẫu | mới | 21% | 31% | 46% |

Ảnh thật (đúng 39): mới 31, 35, 34, 38. Số thật nằm trong khoảng min đến max ở 25/34 mẫu.
Thời gian phân tích một ảnh (máy phát triển macOS): trung vị 1,4 s, lớn nhất 3,2 s. **Chưa đo trên Render.**

## Giới hạn
- Hệ số 3,1 được chỉnh trên chính bộ đo này, và bộ đo gần như toàn chữ giả lập: **chưa kiểm chứng trên tập ảnh chữ viết tay thật**.
- Chữ nối nét thường đếm dư, chữ in rời thường đếm thiếu. Hình vẽ trong ảnh cũng bị tính là chữ.
- Đây là ước lượng cho khoảng giá; Staff vẫn nên nhập số ký tự đúng khi lập báo giá.
- Ảnh tải lên trước thay đổi giữ số cũ cho tới khi được phân tích lại hoặc phục dựng lại (từ 2026-12-22 bản phục dựng của khách đếm lại trên chính nét của nó).
