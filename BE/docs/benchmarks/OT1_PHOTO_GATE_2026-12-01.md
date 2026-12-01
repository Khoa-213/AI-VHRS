# Chặn ảnh không phục dựng được ở bước đặt đơn (OT-1), đo ngày 2026-12-01

Yêu cầu của chủ dự án (2026-12-01): ảnh quá vỡ hoặc không thể phục dựng hoàn hảo thì yêu cầu khách tải ảnh khác ngay ở bước đặt đơn; Staff chỉ đánh giá lại và từ chối những trường hợp hệ thống không phát hiện được.

Code: `app/services/handwriting_image.py` (các phép đo, `GATE_*`), `app/services/photo_gate.py` (có chặn hay không), tham số Admin `ot1_photo_gate`. Hợp đồng API: `docs/FE_API_GUIDE.md` 7z-18. Tái lập: `python scripts/benchmark_photo_gate.py --photos "../Ảnh chữ viết tay"` (cần bộ `synthetic_hw` dựng bằng `scripts/benchmark_ot1v2.py build-extra`).

## 1. Cách đo

- **Bộ có đáp án**: 90 trang chữ viết tay thật của benchmark OT-1 (`synthetic_hw`: 9 nguồn chữ tay × 10 kiểu giấy), ảnh khoảng 1000 × 600 px, có nét chuẩn.
- **Ảnh của chủ dự án**: 22 ảnh trong `Ảnh chữ viết tay/` (tải từ mạng, 0,2 đến 1,9 MP, không có đáp án; không commit).
- Mỗi trang bị làm hỏng 15 cách: mờ Gauss 5 / 11 / 21 px, rung tay 15 px, thu nhỏ còn 35 / 20 / 12 %, thu nhỏ rồi phóng to theo khối (vỡ hạt) cùng ba mức, qua app chat (thu 25 %, JPEG 15, phóng to mượt), JPEG chất lượng 3, tối (× 0,25), nhạt, nhiễu.
- Bản hỏng được phục dựng bằng bộ v2 và chấm F1 so với đáp án (cùng cách `benchmark_ot1v2.similarity_v2`). **Hỏng** = F1 dưới 80 (bản gốc: trung vị 94,1, 10 % thấp nhất 86,8).
- **Ảnh tốt** (không được chặn): bản gốc của cả hai bộ, và bản phóng to mượt 2 / 3 / 4 lần (giả lập ảnh lớn, mép mềm; phóng 3 lần F1 trung vị 97,2).

Các chỉ số tự chấm của bộ phục dựng (độ giống, độ tin cậy từng chữ) **không** dùng được: chúng đo nét vẽ có khớp vệt mực tìm thấy hay không, nên ảnh mờ nặng vẫn đạt 97 đến 99. Vì vậy cổng chặn đo trực tiếp trên ảnh, không chạy bộ phục dựng (dưới 0,3 giây mỗi ảnh, không tốn thêm bộ nhớ).

## 2. Các luật và ngưỡng

| Mã | Đo gì | Ngưỡng chặn | Ảnh tốt đo được |
|---|---|---|---|
| `NO_WRITING` | ước lượng số chữ bằng 0 (luật cũ) | 0 chữ | 0 ảnh tốt nào |
| `TOO_SMALL` | cạnh ngắn của ảnh (sau xoay / cắt) | dưới 300 px | thấp nhất 346 px |
| `TOO_BLURRY` | phương sai Laplacian sau khi đưa ảnh về cỡ nét 2,5 px (bề rộng nét đo trên lõi đậm của nét), chia (tương phản / 100)² | dưới 60 | thấp nhất 73,4 |
| `MOTION_BLUR` | năng lượng gradient yếu nhất / mạnh nhất trong 4 hướng | dưới 0,15 | thấp nhất 0,19 |
| `PIXELATED` | tỉ lệ cột (hoặc hàng) có chữ lặp **y hệt** cột trước | từ 0,05 | cao nhất 0,001 |

Ba lần chỉnh trong lúc đo, ghi lại để không lặp lại:
- Độ nét đo theo điểm ảnh (như `BLURRY` cũ) chặn **mọi** ảnh phóng to 3 lần (36/36) dù chúng phục dựng tốt (F1 97): đổi sang đo theo bề rộng nét.
- Bề rộng nét đo trên cả vệt mực làm ảnh mờ trông như nét to rồi bị thu nhỏ đến mức nét lại (ảnh qua app chat chỉ bắt được 2/89): đổi sang lõi đậm của nét.
- Lặp "gần giống" (lệch tới 8 mức xám) chặn nhầm 2/112 ảnh phóng to mượt 4 lần: đổi sang lặp y hệt.

## 3. Kết quả (code đang dùng)

Ảnh tốt bị chặn: **0 / 448** (90 gốc + 270 phóng to của benchmark, 22 gốc + 66 phóng to của chủ dự án).

| Kiểu hỏng (90 trang) | Ảnh hỏng bị chặn | Ảnh còn tốt (F1 ≥ 80) bị chặn |
|---|---|---|
| mờ 5 px | 0 / 44 | 0 / 46 |
| mờ 11 px | 17 / 81 | 1 / 9 |
| mờ 21 px | 74 / 90 | 0 / 0 |
| rung tay | 76 / 90 | 0 / 0 |
| thu nhỏ 35 % | 33 / 39 | 43 / 51 |
| thu nhỏ 20 % | 67 / 67 | 23 / 23 |
| thu nhỏ 12 % | 81 / 81 | 9 / 9 |
| vỡ hạt 35 % | 0 / 70 | 0 / 20 |
| vỡ hạt 20 % | 0 / 82 | 0 / 8 |
| vỡ hạt 12 % | 90 / 90 | 0 / 0 |
| qua app chat | 26 / 89 | 0 / 1 |
| JPEG chất lượng 3 | 24 / 33 | 34 / 57 |
| tối, nhạt, nhiễu | 0 / 10 | 0 / 260 |
| **Tổng** | **488 / 866** | **110 / 484** |

- Trong 110 ảnh "còn tốt" bị chặn, 75 là ảnh có cạnh ngắn dưới 212 px (thu nhỏ). F1 so với đáp án thu nhỏ cùng tỉ lệ dễ đạt hơn thực tế; ảnh cỡ đó không đủ cho một bản chép trung thành, chặn là đúng ý chủ dự án. 34 là ảnh JPEG chất lượng 3 (khối 8 × 8 phẳng lì, mắt thường cũng thấy hỏng).
- Ảnh JPEG chất lượng 30 trở lên: 0 / 112 bị chặn; chất lượng 20: 20 / 112; chất lượng 10: 29 / 112 (Zalo / Messenger thường nén 70 đến 85).
- Ảnh của chủ dự án làm hỏng cùng cách (không có đáp án, chỉ đếm số bị chặn trên 22): mờ 21 px 19, rung tay 15, qua app chat 12, thu nhỏ 20 % 22, vỡ hạt 12 % 22, tối / nhạt / nhiễu 0.

## 4. Chưa bắt được (Staff vẫn phải xem)

- Mờ nhẹ (5 px), vỡ hạt vừa (20 đến 35 %), phần lớn ảnh qua app chat (63 / 89 còn lọt), JPEG quá nặng một phần.
- `PIXELATED` chỉ bắt ảnh vỡ hạt **chưa bị nén lại**: lưu lại thành JPEG lệch lưới 8 px là mất các cột lặp y hệt (thử phóng 6,67 lần rồi lưu JPEG: không bắt được). Ngoài đời ảnh vỡ hạt thường đã bị nén lại, nên luật này ít khi có tác dụng; giữ vì không chặn nhầm.
- Chưa có ảnh điện thoại 12 MP thật để đo; ảnh lớn chỉ được giả lập bằng phóng to mượt. Khi có ảnh thật nên chạy lại script (thêm vào thư mục `--photos`).
- Bộ có đáp án là chữ tay thật dán lên giấy giả lập, không phải ảnh chụp; ngưỡng có thể cần chỉnh khi có bộ ảnh chụp thật có đáp án.
- Tờ giấy bị rách, ố, nhiều lỗi mà ảnh vẫn nét: cổng này không xét (không phải lỗi của ảnh), Staff từ chối như trước (`DAMAGED`).
