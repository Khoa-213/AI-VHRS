# Mô hình giá có căn cứ: công thức FR-29 đọc theo thời gian máy (2026-12-19)

Tài liệu này giải thích công thức tính giá của hệ thống, ý nghĩa và căn cứ của từng tham số, và cách hệ thống tính ra một báo giá. Nó **không thay Report 3**: công thức FR-29 giữ nguyên từng ký hiệu. Điều thay đổi là hai tham số `u_type` và `K_cx` nay có ý nghĩa đo được, thay vì là con số lấy từ ví dụ minh hoạ và mức chọn theo mô tả bằng lời.

Mọi con số trong tài liệu đều lấy từ code, từ bảng giá đang áp dụng, hoặc từ số đo của robot thật. Chỗ nào là lựa chọn hoặc chưa có số thì ghi rõ ở mục 9.

## 1. Ý chính trong ba câu

1. Công viết của một bản = **thời gian robot viết bản đó × đơn giá một giờ máy**.
2. Công thức FR-29 `Viết = max(W_min, N × u_type) × K_cx` cho ra đúng con số đó, nếu hiểu `u_type` là tiền máy cho **một ký tự chuẩn** và `K_cx` là **bản này viết lâu gấp mấy lần** so với cùng số ký tự chuẩn.
3. Thời gian robot được ước tính từ đường nét của phác thảo, bằng một mô hình đã khớp với 9 lượt viết thật của robot FR3.

## 2. Công thức (giữ nguyên Report 3, FR-29)

```
N      = số ký tự không tính khoảng trắng   (hình vẽ canvas: N = tổng độ dài nét / 40 mm)
Viết   = max(W_min, N × u_type) × K_cx                  công viết cho 1 bản
Giá_1  = P_paper + P_pen + P_ink + Viết                 giá 1 bản
G      = S_type + Q × Giá_1 × (1 − d(Q))                tổng đơn, chưa gồm phí giao hàng
D      ≥ p_min × G                                      tiền cọc
Đợt 2  = (G − D) + F_ship
```

Code: `app/services/pricing.py` (hàm `compute_price`), không đổi.

## 3. Từng tham số: là gì, lấy từ đâu, tác dụng gì

Cột "Giá trị" ghi **bảng giá khởi tạo** của hệ thống (phiên bản 1, lấy theo ví dụ của FR-29). Bảng giá đang bật trên hệ thống lúc viết tài liệu này (2026-12-19) là **phiên bản 7, ghi chú "[TEST 14/12]"**, chứa giá thử nghiệm: `u_type` = 100 đ, `W_min` = 100 đ, `S_type` = 100 đ; K, chiết khấu, `p_min` giống bảng khởi tạo. Trước khi trình bày hoặc nhận đơn thật, Manager cần bật lại một bảng giá thật.

| Ký hiệu | Ý nghĩa | Giá trị (bảng giá khởi tạo) | Căn cứ | Ai đổi | Tăng lên thì |
|---|---|---|---|---|---|
| `N` | Số ký tự của nội dung | Đếm từ chữ khách gõ; đơn chép ảnh (OT-1) thì ước lượng từ ảnh rồi Staff xác nhận | FR-29 | Staff xác nhận khi báo giá | Công viết tăng theo tỉ lệ |
| `u_type` | Tiền máy cho **một ký tự chuẩn** = `R_giờ × t_KTC / 3600` | 300 đ cho cả OT-1, OT-2, OT-3 | Mục 4 và 5. Với `t_KTC` = 5,194 s, 300 đ ứng với `R_giờ` = 207.900 đ / giờ (100 đ của bảng thử nghiệm ứng với 69.300 đ / giờ) | Manager (FR-30) | Mọi đơn tăng công viết theo tỉ lệ |
| `K_cx` | Bản này viết lâu gấp mấy lần so với `N` ký tự chuẩn; lấy mức gần nhất trong 3 mức | 1,0 / 1,3 / 1,6 | Mục 6. Hệ thống đề xuất, Staff xác nhận | Giá trị 3 mức: Manager. Mức của từng đơn: Staff | Đơn ở mức đó tăng công viết |
| `W_min` | Công viết tối thiểu, để đơn rất ngắn không gần 0 đồng | 50.000 đ | Ví dụ của FR-29; là chính sách của xưởng, không phải số đo | Manager | Đơn ngắn đắt hơn |
| `P_paper`, `P_ink` | Giá giấy, giá mực của 1 bản | Theo danh mục vật tư | Giá nhập của xưởng | Manager | Giá 1 bản tăng đúng bằng số đó |
| `P_pen` | Phụ thu theo loại bút | Theo danh mục bút | Hao mòn ngòi / mực của bút | Manager | Giá 1 bản tăng đúng bằng số đó |
| `S_type` | Phí setup một lần cho đơn: làm phác thảo, chuẩn bị máy, nạp giấy / bút | 100.000 đ | Ví dụ của FR-29; chưa đo thời gian chuẩn bị thật | Manager | Mỗi đơn tăng đúng bằng số đó, không phụ thuộc số bản |
| `Q`, `d(Q)` | Số bản và chiết khấu theo số bản | 0 % (Q < 10), 5 % (≥ 10), 10 % (≥ 50), 15 % (≥ 100) | FR-29 | Manager | Đơn nhiều bản rẻ hơn trên mỗi bản |
| `p_min` | Tỉ lệ cọc tối thiểu | 50 % | BR-10 | Manager | Khách phải cọc nhiều hơn |
| `F_ship` | Phí giao hàng | Hãng vận chuyển trả về | API của hãng | Không ai (số của hãng) | Đợt 2 tăng |

Ba đại lượng đứng sau `u_type` và `K_cx`:

| Ký hiệu | Ý nghĩa | Giá trị | Căn cứ |
|---|---|---|---|
| `T_máy` | Thời gian robot viết 1 bản, ước tính từ phác thảo | Tính cho từng đơn | Mục 5: mô hình khớp với 9 lượt viết thật |
| `t_KTC` | Thời gian robot viết 1 ký tự chuẩn | 5,194 s | Mục 4: tính bằng chính mô hình thời gian trên trang chuẩn |
| `R_giờ` | Đơn giá một giờ máy = (khấu hao + điện + nhân công giám sát + biên lợi nhuận) / số giờ chạy, cùng một kỳ | **Chưa có số của xưởng** | Xưởng cung cấp 4 khoản và số giờ chạy; xem mục 9 |

### Vì sao hai cách viết ra cùng một con số

```
u_type = R_giờ × t_KTC / 3600
K_cx   = T_máy / (N × t_KTC)

N × u_type × K_cx = N × (R_giờ × t_KTC / 3600) × T_máy / (N × t_KTC) = T_máy × R_giờ / 3600
```

`N` và `t_KTC` triệt tiêu, còn lại đúng "giây máy × tiền mỗi giây". Test `test_fr29_formula_equals_machine_time_times_rate_when_k_is_the_ratio` kiểm đẳng thức này bằng chính hàm tính giá.

## 4. Ký tự chuẩn (KTC)

Ký tự chuẩn là thước đo chung: một ký tự của **trang chuẩn**. Trang chuẩn được chọn như sau (code: `app/services/stroke_ai/reference.py`):

| Thành phần | Lựa chọn | Lý do |
|---|---|---|
| Chữ cao | 8 mm | Cỡ chữ hệ thống dùng khi khách không chọn; FR-29 gọi "chữ thường cỡ vừa" là mức đơn giản |
| Mẫu chữ | TPL-001 "Nét đơn – Đứng thanh" | Mẫu đầu tiên của danh mục |
| Giấy | A4 | Khổ lớn nhất hệ thống nhận (BR-07) |
| Nội dung | Lá thư tiếng Việt 204 ký tự | Lá thư đã dùng trong bài đo luồng viết của robot (`docs/benchmarks/ROBOT_WRITING_FLOW_2026-11-30.md`) |

Số liệu của trang chuẩn, do chính bộ sinh phác thảo của hệ thống tạo ra:

| Đại lượng | Giá trị |
|---|---|
| Số ký tự | 204 |
| Tổng độ dài nét | 3.353 mm (16,44 mm / ký tự) |
| Số lần nhấc bút | 427 (2,09 lần / ký tự) |
| Quãng di chuyển khi nhấc bút | 4.101 mm |
| Thời gian máy | 1.059,57 s (khoảng 17 phút 40 giây) |
| **`t_KTC`** | **1.059,57 / 204 = 5,194 s / ký tự** |

`t_KTC` không nhập tay. Nó được tính lại từ mô hình thời gian mỗi khi hệ thống chạy, nên khi mô hình thời gian được hiệu chỉnh lại thì `t_KTC` đổi theo.

## 5. Thời gian máy `T_máy` và số đo thật

```
T_máy = L / v_viết + D / v_di_chuyển + n × t_nhấc
```

| Ký hiệu | Ý nghĩa | Giá trị | Nguồn |
|---|---|---|---|
| `L` | Tổng độ dài nét của phác thảo (mm) | Theo từng đơn | Phác thảo |
| `D` | Tổng quãng đi từ cuối nét này tới đầu nét kế (mm) | Theo từng đơn | Phác thảo |
| `n` | Số nét = số lần nhấc bút | Theo từng đơn | Phác thảo |
| `v_viết` | Tốc độ viết thật của robot | 5,89 mm/s | Đo |
| `v_di_chuyển` | Tốc độ di chuyển khi bút nhấc | 51 mm/s | Khớp từ số đo |
| `t_nhấc` | Thời gian nhấc + hạ bút mỗi nét | 0,96 s | Khớp từ số đo |

Bút có giới hạn tốc độ riêng trong danh mục (`pen_types.v_max_mm_s`: bi 40, gel 30, kim 25, bút máy 20, bút lông 15 mm/s). Giới hạn này chỉ có tác dụng khi nó **thấp hơn** 5,89 mm/s; hiện không bút nào như vậy, nên loại bút chưa làm đổi thời gian máy. Loại bút vẫn vào giá qua `P_pen` và qua quy tắc "bút máy / bút lông là phức tạp" ở mục 6.

### Số đo

9 lượt viết REAL trên robot FR3 ngày 9–10/12/2026 (bảng `robot_runs`, các lượt 1385–1535, là các lượt chạy với cài đặt chuyển động hiện tại). Robot Agent tự ghi thời gian bút chạm giấy (`writing_s`) và thời gian nhấc / di chuyển / hạ bút (`pen_up_s`) của mỗi lượt.

| Lượt | Nét | mm nét | mm di chuyển | Tổng (s) | Viết (s) | Nhấc (s) | mm/s viết | s nhấc / nét | Mô hình cũ (s) | Thật / mô hình cũ |
|---|---|---|---|---|---|---|---|---|---|---|
| 1385 | 125 | 1078 | 758 | 341 | 186 | 154 | 5,81 | 1,23 | 142 | 2,40 |
| 1386 | 162 | 1313 | 995 | 429 | 236 | 192 | 5,57 | 1,18 | 179 | 2,40 |
| 1389 | 162 | 1313 | 995 | 384 | 225 | 158 | 5,85 | 0,97 | 179 | 2,14 |
| 1528 | 18 | 224 | 42 | 54 | 35 | 19 | 6,40 | 1,04 | 25 | 2,16 |
| 1530 | 18 | 224 | 42 | 57 | 37 | 20 | 6,11 | 1,10 | 25 | 2,28 |
| 1531 | 116 | 819 | 510 | 262 | 151 | 110 | 5,44 | 0,95 | 118 | 2,22 |
| 1532 | 111 | 849 | 843 | 258 | 137 | 119 | 6,18 | 1,08 | 121 | 2,13 |
| 1533 | 5 | 85 | 4 | 23 | 14 | 9 | 5,90 | 1,72 | 9 | 2,60 |
| 1535 | 109 | 810 | 1000 | 242 | 120 | 121 | 6,77 | 1,11 | 119 | 2,04 |

Kết quả khớp:

- Tốc độ viết = tổng mm nét / tổng giây viết = **5,89 mm/s** (từng lượt 5,44–6,77).
- Thời gian nhấc bút = `0,96 s × số nét + quãng di chuyển / 51 mm/s` (bình phương tối thiểu trên 9 lượt).
- Mô hình mới so với thời gian thật: **0,83–1,08 lần, trung bình 0,98**.
- Mô hình cũ (giả định 0,6 × tốc độ bút, 100 mm/s, 0,5 s) cho thời gian ngắn hơn thực tế 2,0–2,6 lần.

Tái lập: `.venv/Scripts/python scripts/calibrate_writing_time.py --since-run 1385` (chỉ đọc, không điều khiển robot).

## 6. `K_cx`: từ mô tả bằng lời sang tỉ số đo được

```
tỉ số = T_máy của 1 bản / (N × t_KTC)
```

Tỉ số 1,0 nghĩa là bản này viết lâu đúng bằng `N` ký tự chuẩn. Tỉ số 1,3 nghĩa là lâu hơn 30 %. FR-29 có 3 mức, nên hệ thống **chọn mức có K gần tỉ số nhất**. Với K = 1,0 / 1,3 / 1,6:

| Tỉ số | Mức đề xuất |
|---|---|
| dưới 1,15 | Đơn giản (K = 1,0) |
| 1,15 đến dưới 1,45 | Trung bình (K = 1,3) |
| từ 1,45 | Phức tạp (K = 1,6) |

Hai mốc 1,15 và 1,45 là điểm giữa của các giá trị K, không phải ngưỡng đặt riêng. Manager đổi giá trị K trong bảng giá thì các mốc đổi theo.

Cỡ chữ, mẫu chữ, số dấu, số lần nhấc bút đều đã nằm trong `T_máy`, nên không còn ngưỡng riêng cho từng thứ. Ví dụ cùng lá thư 204 ký tự trên giấy A4 (lệnh `scripts/pricing_calibration.py`):

| Chữ cao | Thời gian máy | Tỉ số | Mức |
|---|---|---|---|
| 5 mm | 818 s | 0,77 | Đơn giản |
| 6 mm | 899 s | 0,85 | Đơn giản |
| 8 mm (chuẩn) | 1.060 s | 1,00 | Đơn giản |
| 10 mm | 1.223 s | 1,15 | Trung bình |
| 12 mm | 1.379 s | 1,30 | Trung bình |
| 16 mm | 1.697 s | 1,60 | Phức tạp |
| 20 mm | 2.008 s | 1,90 | Phức tạp |

Chữ to gấp đôi không tốn gấp đôi thời gian, vì số lần nhấc bút không đổi; chỉ độ dài nét và quãng di chuyển tăng.

Các quy tắc không nói về thời gian được giữ làm **mức sàn** (chỉ nâng mức, không hạ):

- Có hình vẽ trang trí (canvas), hoặc bút máy / bút lông: Phức tạp.
- Đơn chép ảnh dùng bộ phục dựng v1 mà độ giống thấp ("bản gốc cần chỉnh nhiều"): dưới 70 % là Phức tạp, dưới 85 % ít nhất Trung bình. Bộ phục dựng v2 (đang dùng) không áp quy tắc này, theo quyết định ngày 2026-11-22.

- Đơn viết theo nét chữ học được (OT-2): ít nhất Trung bình, như trước khi đổi (không có mẫu chữ để so sánh).

Khi đơn chưa có số ký tự (`N = 0`) thì không lập được tỉ số; hệ thống đề xuất Trung bình và ghi rõ lý do.

Mỗi phác thảo lưu lại cách ra mức, trong khối `engine.complexity` của file quỹ đạo: tỉ số, thời gian máy, số ký tự, `t_KTC`, ba giá trị K, mức theo tỉ số, và mức sàn (nếu có).

## 7. Hệ thống tính một báo giá như thế nào

1. **Khách tạo đơn.** Hệ thống hiện khoảng giá ước tính ngay (FR-10): đếm `N` từ nội dung, dùng mức phức tạp mặc định của loại đơn.
2. **Sinh phác thảo.** Bộ sinh phác thảo tạo đường nét trên trang giấy và tính `L`, `D`, `n`, rồi `T_máy` theo mục 5.
3. **Đề xuất `K_cx`.** Hệ thống lập tỉ số theo mục 6, chọn mức gần nhất, áp mức sàn, ghi lại cách tính.
4. **Staff xác nhận.** Staff xem mức đề xuất và số ký tự, có thể đổi cả hai khi lập báo giá.
5. **Tính giá.** `compute_price` áp công thức mục 2 với bảng giá đang áp dụng; báo giá lưu snapshot toàn bộ tham số (FR-32), nên đổi bảng giá sau đó không làm đổi báo giá đã lập.
6. **Điều chỉnh.** Staff được chỉnh tổng giá trong ±15 % kèm lý do; vượt thì chờ Manager duyệt (FR-31). Đây là chỗ xử lý trường hợp tỉ số vượt xa mức cao nhất.

`T_máy` cũng là số dùng để lập lịch sản xuất và tính ngày giao (ETA).

## 8. Ví dụ

**Ví dụ của Report 3 (không đổi).** 320 ký tự, giấy 15.000 đ, bút máy 10.000 đ, mực 0 đ, u = 300 đ, W_min = 50.000 đ, K_cx = 1,3, S = 100.000 đ, Q = 2:

| Khoản | Cách tính | Thành tiền |
|---|---|---|
| Công viết / bản | max(50.000; 320 × 300 = 96.000) × 1,3 | 124.800 đ |
| Giá 1 bản | 15.000 + 10.000 + 0 + 124.800 | 149.800 đ |
| Tổng G | 100.000 + 2 × 149.800 | 399.600 đ |
| Cọc tối thiểu | 50 % × 399.600 | 199.800 đ |

**Ví dụ đối chiếu hai cách tính** (bảng giá khởi tạo: u = 300 đ, W_min = 50.000 đ). Lá thư 204 ký tự, chữ cao 12 mm, bút bi:

| Cách tính | Phép tính | Kết quả |
|---|---|---|
| Thời gian máy | Phác thảo cho `T_máy` = 1.379 s | |
| Tỉ số | 1.379 / (204 × 5,194) | 1,30 → Trung bình, K = 1,3 |
| Theo FR-29 | max(50.000; 204 × 300 = 61.200) × 1,3 | 79.560 đ |
| Theo giờ máy | 1.379 s × 207.900 đ / 3.600 s | 79.637 đ |

Hai con số lệch 77 đ vì tỉ số 1,3014 được lấy về mức 1,3 và `R_giờ` được làm tròn tới 100 đ.

## 9. Giới hạn và những gì chưa có

- **`R_giờ` chưa có số của xưởng.** `u_type` vẫn là 300 đ của ví dụ FR-29 (bảng giá khởi tạo), và bảng giá đang bật là bảng thử nghiệm 100 đ. Con số 207.900 đ / giờ là đơn giá giờ **suy ngược** từ 300 đ, chưa phải kết quả cộng khấu hao, điện, nhân công, lợi nhuận. Khi xưởng có 4 khoản đó và số giờ chạy, lệnh `scripts/pricing_calibration.py --depreciation … --electricity … --labour … --margin … --hours …` tính ra `R_giờ` và `u_type`; Manager nhập `u_type` vào bảng giá.
- **Số đo mới có một loại bút.** 9 lượt đều là bút kim (25 mm/s), nội dung chữ gõ (OT-3), một robot. Hai lượt bút bi ngày 8/12 (cài đặt chuyển động cũ) viết ở 6,3–6,5 mm/s, không nhanh hơn dù giới hạn bút là 40 mm/s; đó là lý do mô hình không nhân tốc độ theo loại bút. Bút bi, gel, bút máy, bút lông chưa đo với cài đặt hiện tại.
- **Tốc độ di chuyển 51 mm/s xác định yếu.** Số nét và quãng di chuyển tăng cùng nhau trong 9 lượt; mô hình chỉ dùng một số "1,09 s mỗi nét" cho sai số gần như bằng.
- **Chỉ có 3 mức K.** Giá là xấp xỉ theo bậc của "giây máy × tiền mỗi giây". Tỉ số 1,16 và 1,44 cùng tính K = 1,3; tỉ số trên 1,6 vẫn tính K = 1,6.
- **Chữ nhỏ không rẻ hơn mức Đơn giản.** Chữ 5 mm có tỉ số 0,77 nhưng K nhỏ nhất là 1,0. FR-29 xếp "chữ nhỏ" vào Trung bình; theo số đo thì chữ nhỏ viết nhanh hơn, nên hệ thống không nâng mức cho chữ nhỏ.
- **`W_min` nhân với `K_cx`.** Công thức FR-29 nhân K sau khi lấy `max`, nên đơn ngắn ở mức Phức tạp có công tối thiểu 80.000 đ thay vì 50.000 đ.
- **`W_min` và `S_type` là chính sách, chưa đo.** Thời gian đổi bút / mực / giấy được coi là nằm trong `S_type`; chưa có số đo thời gian chuẩn bị.
- **Đơn chép ảnh (OT-1).** `N` là số ước lượng từ ảnh cho tới khi Staff xác nhận; `N` sai thì tỉ số sai theo chiều ngược lại. Chưa đo mức đề xuất mới trên bộ ảnh mẫu OT-1.
- **Số trang không vào giá.** Nội dung tự chia trang theo vùng viết; giấy tính theo `P_paper` mỗi bản như cũ.
- **Giá ước tính tức thời (FR-10)** vẫn dùng mức mặc định của loại đơn, nên có thể khác báo giá khi phác thảo cho mức khác.

## 10. Câu hỏi hội đồng có thể hỏi

| Câu hỏi | Trả lời |
|---|---|
| 300 đ / ký tự ở đâu ra? | Là giá trị của bảng giá khởi tạo, lấy từ ví dụ của Report 3. Nó ứng với 207.900 đ cho một giờ máy, vì một ký tự chuẩn tốn 5,194 giây máy. Số chính thức sẽ tính từ chi phí của xưởng. |
| Vì sao hệ số là 1,0 / 1,3 / 1,6? | Là ba mức của Report 3. Hệ thống không chọn mức theo cảm tính: nó đo bản viết lâu gấp mấy lần chuẩn rồi lấy mức gần nhất. |
| Thời gian máy có đáng tin không? | Mô hình khớp 9 lượt viết thật, sai lệch 0,83–1,08 lần. Giới hạn: một loại bút, một robot. |
| Chữ to có đắt hơn không? | Có, qua thời gian máy: 12 mm lâu hơn chuẩn 30 %, 16 mm lâu hơn 60 %. |
| Bút khác nhau có khác giá không? | Có, qua phụ thu `P_pen`; bút máy và bút lông luôn ở mức Phức tạp. Thời gian máy chưa khác theo bút vì robot đang chậm hơn giới hạn của mọi loại bút. |
| Có sửa Report 3 không? | Không. Công thức và ký hiệu giữ nguyên; `u_type`, `K_cx` vốn là tham số Manager cấu hình (FR-30), và FR-29 đã ghi K_cx được đề xuất từ thời gian viết ước tính, độ dài nét, số lần nhấc bút. |

## 11. Nơi đặt trong code

| Việc | File |
|---|---|
| Công thức giá, `u_from_hourly_rate`, `hourly_rate_of_u` | `app/services/pricing.py` |
| Mô hình thời gian máy | `app/services/stroke_ai/trajectory.py` (`estimate_seconds`, `compute_metrics`) |
| Ký tự chuẩn, `t_KTC` | `app/services/stroke_ai/reference.py` |
| Đề xuất `K_cx` theo tỉ số | `app/services/stroke_ai/engine.py` (`judge_complexity`) |
| Khớp hằng số từ số đo robot | `scripts/calibrate_writing_time.py` |
| Tính `u_type` từ giờ máy, bảng tỉ số theo cỡ chữ | `scripts/pricing_calibration.py` |
| Test | `tests/test_pricing_calibration.py`, `tests/test_pricing.py`, `tests/test_stroke_ai.py` |
