# Tổng hợp kết quả NFR cho Report §5 (cập nhật 2026-12-08)

Hướng dẫn chạy từng bài: `BE/docs/NFR_TEST_GUIDE.md`. File chi tiết của từng lần chạy nằm cùng thư mục này.

| NFR | Trạng thái | Kết quả | File chi tiết |
|---|---|---|---|
| NFR-01 thời gian phản hồi | **Đã đo, ĐẠT** | Lần chậm nhất / 5: giá 0,259 s; sketch OT-3 A4 1,803 s; OT-1 A5 6,066 s; gói job (tính toán) 0,075 s | `NFR01_20261208_2032.md` |
| NFR-02 tách nét (OBJ-01) | **Đo lại 2026-12-08 trên code hiện tại, ĐẠT trên tập phát triển; chưa writer-disjoint** | Stroke F1 95,26 % vs baseline 71,52 %; pixel IoU 98,74 % vs 63,96 % | `NFR02_20261208_2056.md` |
| NFR-03 E-Stop (DS-03b) | **Đã đo 2 lần, ĐẠT** | 2/2 lần dừng khi đang viết; thời gian dừng ≤ 0,033 s (video 60 fps); bút không tự nhấc | `NFR03_20261208_2230.md` |
| NFR-04 chất lượng chữ (OBJ-02) | **1 lượt off + 1 lượt on trên job 6390; chưa kết luận** | RMS jerk lệnh −59 %; thời gian viết thật +0,6 %; lệch đường đi −5 %; ảnh off-1 0,404 mm, ảnh on-1 chưa đo | `NFR04_20261208.md` |

## NFR-01

- Máy: laptop Windows, Python 3.11.9, gọi tới Supabase (Singapore) qua Internet. Số API đầu-cuối **có thêm độ trễ mạng**;
  server Render cùng vùng sẽ không phải trả phần này.
- 5 lần chạy, mỗi lần 6 test đều pass. Lần 1 chậm hơn rõ (OT-1 qua API 6,07 s so với 3,05–3,39 s ở các lần sau): lần đầu
  kết nối / làm nóng; báo cáo vẫn lấy lần chậm nhất này.
- Gói job chỉ đo phần tính toán (băm + kiểm tra 10 trang A4). Đo đầu-cuối cần job đã xếp lịch cho robot.

## NFR-02

- Đo lại 2026-12-08 20:56 trên commit `0ceb80c` (`results_v1_NFR02.json`, `results_v2_NFR02.json`): v1 giữ nguyên 71,52 %,
  v2 95,26 % (lần 2026-11-24: 94,88 %). 0 ảnh lỗi; ảnh thấp nhất của v2 F1 82,34 %; v1 0,72 s/ảnh, v2 1,94 s/ảnh.
- Tập 220 ảnh = 22 trang chữ viết tay thật (UIT-HWDB/Cinnamon) × 10 kiểu nhiễu, có mặt nạ mực chuẩn.
- **Chưa thoả "writer-disjoint"**: bộ dữ liệu không có mã người viết, và tham số v2 được chỉnh trên chính tập này (R1–R5).
  Cần một tập trang của người viết mới (Bước 2c) để có số kiểm thử giữ riêng.
- Kiểu nhiễu khó nhất của v2: `mixed` F1 89,76 %, `tear` 94,03 %; baseline sụp ở `background` (24,64 %) và `mixed` (23,23 %).

## NFR-03

- 2 lần thử trên job 6390 (robot 46), E-Stop vật lý bấm khi bút đang viết: 21:54 (nét 4) và 22:26 (nét 0). Cả 2 lần agent ghi
  `CONTROLLER_SAFETY_FAULT`, lượt chạy kết thúc FAULT.
- Thời gian dừng: video 60 fps xem chậm 1/8, robot dừng cùng lúc nhấn nút; ghi cận trên 2 khung = 0,033 s.
- Nhóm chọn 2 lần (báo cáo không quy định). Bút không tự nhấc khi E-Stop. Log không có `stop_verified`.
- Lượt 21:34 (tạm dừng bằng app) và 21:35 (MoveL lỗi mã 14 lúc nhấc bút) không tính.

## NFR-04

Jerk lệnh của trang mẫu (A5, 8 mm, v_max 30 mm/s, a_lat 400, a_tan 200 – số của `calibration.json` hiện tại):

| j_max (mm/s³) | RMS jerk | Jerk lớn nhất | Thời gian viết | Thay đổi RMS | Chi phí thời gian |
|---|---|---|---|---|---|
| tắt | 11 654 | 57 343 | 62,4 s | – | – |
| 100 000 | 11 654 | 57 343 | 62,4 s | 0 % | 0 % |
| 50 000 | 12 096 | 49 984 | 62,5 s | +3,8 % | +0,1 % |
| 20 000 | 11 728 | 19 999 | 74,8 s | +0,6 % | +19,8 % |
| **10 000** | **5 431** | **9 998** | **85,7 s** | **−53,4 %** | **+37,3 %** |
| 5 000 | 2 900 | 4 999 | 99,8 s | −75,1 % | +59,9 % |

- Các giá trị j_max lớn chỉ cắt đỉnh jerk; RMS jerk chỉ giảm khi j_max xuống gần mức RMS (~10 000). Ghi chú trong
  `calibration.example.json` (100 000 → +21 %, 20 000 → +93 %) đo trên trang khác nên không khớp số ở đây.
- Đây là jerk **lệnh** của kế hoạch, không phải jerk đo trên robot.
- Job 6391 (trang robot đã viết hôm nay), j_max 10 000: RMS jerk lệnh 9 669 → 5 266 (−45,5 %), thời gian viết theo kế hoạch
  38,0 → 51,3 s (+34,9 %). Lượt REAL thật của job này có `writing_s` 126,1 s, gấp khoảng 3 lần kế hoạch (robot chạy chậm hơn
  tốc độ lệnh, `slowdown_factor` trong log), nên chi phí thời gian thật phải lấy từ log (Bước 4d), không suy từ kế hoạch.
- Còn thiếu: viết thật 5 tờ off + 5 tờ on, chụp ảnh đo độ lệch (mm), lấy `writing_s` thật từ log (Bước 4b–4d).

### NFR-04 trên robot (2026-12-08)

- Off: lượt 23:00 (`run-20261208-230004-j6390-635acc.jsonl`, hiệu chuẩn 3666). On: lượt 23:13 (`run-20261208-231330-j6390-57e7ac.jsonl`,
  hiệu chuẩn 3687 = 3666 + `j_max_mm_s3: 10000`).
- Lệnh: 8,38 → 12,66 s (+51 %). Thật: `writing_s` 28,47 → 28,64 s (+0,6 %); tốc độ thật ~6,7 mm/s; lệch đường đi lớn nhất mỗi nét
  0,178 → 0,169 mm. Controller giới hạn tốc độ thật nên `j_max` gần như không đổi chuyển động thật.
- Ảnh off-1: chamfer 0,404 mm, phủ nét 94,3 %, mực thừa 0,5 %. Ảnh on-1 chưa có file; tờ on-1 có chữ "c" bị viết đè từ lượt tạm dừng 23:09.
- Trạm đang ở hiệu chuẩn 3687 (có `j_max`) cho job 6390.
