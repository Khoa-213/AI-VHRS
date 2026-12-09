# OT-1: tách nét và làm mảnh nét (2026-12-09)

Chủ dự án: phục dựng OT-1 cho kết quả kém, **tách nét và làm mảnh nét (skeleton) không tốt**. Lần này sửa phần dò nét
(từ ảnh mực đã làm sạch ra đường bút), không sửa phần làm sạch ảnh (tìm tờ giấy, bỏ dòng kẻ, nếp gấp, mép rách).

## 1. Kết luận

- Bộ dò nét mới `app/services/stroke_ai/skeleton_trace.py`, dùng cho OT-1 v2 (`recovery_v2._trace`, `TRACER = "v2"`).
  `recovery.trace` (v1) giữ nguyên: v1 và bộ đọc tờ mẫu OT-2 vẫn dùng nó. Đầu ra giữ đúng hợp đồng cũ (danh sách đường
  bút theo pixel, mảnh skeleton của từng đường, bề rộng bút), nên FE (`SketchView`, trình sửa phác thảo của Staff) và
  robot không phải đổi.
- Trên ảnh chữ tay thật: **ít nét hơn 13–32 %, số mẩu nét ngắn hơn 2 bề rộng bút giảm 23–56 %** (ảnh giấy ô ly
  31–56 %), nét dài hơn trung bình 11–40 %. Chữ a, c, O trên giấy ô ly nay là 1 nét (trước 4–6 nét).
- Trên chữ tổng hợp (đáp án biết trước): **đầu nét giả** (đầu nét không trùng đầu nét thật nào) giảm 7–28 %, F1 phủ nét
  giữ nguyên (±0,4 điểm), đường bớt răng cưa (độ xoay 100 px giảm 6–8 %), dấu chấm (i, dấu nặng) không còn bị mất.
- Chưa giải được: lá thư cũ độ phân giải rất thấp (ảnh `real_1`) vẫn vụn, vì mực đến bộ dò nét đã bị bước bỏ dòng kẻ cắt
  đứt ở hầu hết các chữ (lỗi ở phần làm sạch, không phải phần dò nét).

## 2. Lỗi của bộ dò nét cũ (thấy trên ảnh của bench)

1. Làm mảnh trực tiếp trên mặt nạ nhị phân răng cưa: mỗi chỗ gồ trên viền mọc một gai, gai biến đường thẳng thành ngã ba,
   đường bị cắt ở đó và gai thành một nét riêng. Một chữ thật ra 5–10 mẩu.
2. Gai chỉ bị cắt khi ngắn hơn 1,2 bề rộng bút và chỉ cắt 2 lượt.
3. Chỗ hai nét cắt nhau (X) sau khi làm mảnh thành hai ngã ba nối bằng một đoạn ngắn, nên không nét nào đi thẳng qua.
4. Ở ngã ba chỉ nối hai nhánh lệch nhau tối đa 60°, hướng đo trên 10 px đầu (đoạn bị làm mảnh uốn về ngã ba).
   Mắt chữ e: nét vào được nối thẳng với nét ra, vòng mắt bị tách riêng.
5. Nét bị dòng kẻ (đã xoá) cắt ngang thì để đứt.
6. Vòng kín (o, a, d) bắt đầu ở chỗ bất kỳ.
7. Chấm nhỏ còn 2 pixel sau khi làm mảnh không có cạnh nào trong đồ thị nên **mất** (chấm dưới ẹ, chấm chữ i).
8. Hai cạnh của một vòng hẹp (nét lên xuống của h, l) chạm nhau tạo các "bậc thang" ngã ba.
9. Mẩu còn sót của đường kẻ dọc (chấm thẳng hàng theo cột) và sợi mảnh được vẽ thành nét.

## 3. Cách làm mới (theo thứ tự trong `skeleton_trace.trace`)

1. Bề rộng bút ước lượng từ biến đổi khoảng cách (trước khi làm mảnh). Làm mượt viền nhẹ (sigma 0,1 bút, chỉ khi
   ≥ 0,6 px), lấp lỗ kim nhỏ hơn nửa ô vuông bút **chỉ khi mực quanh nó dày hơn bút** (vết mực loang); lòng chữ o nhỏ có
   vòng mực rộng đúng một nét nên giữ nguyên (test `test_thin_writing_is_traced_on_an_enlarged_copy`).
2. Zhang-Suen như cũ. Bỏ mẩu đứng riêng mảnh hơn hẳn bút (sợi giấy, mẩu dòng kẻ) và cột chấm nhỏ xếp chồng cách nhau vài
   bề rộng bút (phần còn lại của đường kẻ dọc; chỉ theo chiều dọc vì dấu thanh trên một dòng chữ nằm ngang hàng nhau).
3. Gai: nhánh từ ngã ba ra đầu tự do bị bỏ khi đầu nó nằm trong đĩa mực của ngã ba (nhô ra < 0,3 bút) hoặc là sợi mảnh;
   lặp tới khi không đổi. Nửa thanh ngang chữ t (nhô ra khoảng nửa bút, đủ bề rộng bút) được giữ.
4. Bậc thang giữa hai nét chạm nhau được bỏ; các ngã ba cách nhau dưới 1,5 bút gộp thành một (chỗ cắt X đi thẳng qua);
   vòng nhỏ hơn 2,5 bút trong mực dày là lỗ kim, bỏ.
5. Ghép nhánh ở ngã ba: chọn cách ghép **nhiều cặp nhất, rồi ít bẻ góc nhất** (duyệt hết, ngã ba có ít nhánh), mỗi cặp
   bẻ tối đa 70° (130° khi vào / ra một vòng treo trên ngã ba: mắt e, l); ngã ba 3 nhánh đi tiếp qua cặp tốt nhất nếu
   ≤ 110°. Hướng nhánh đo qua phần mực của ngã ba, trên 2 bề rộng bút.
6. Nối đầu nét đối diện qua khe mực ≤ 1 bút (lệch ≤ 40°), hoặc ≤ 2 bút khi hai đầu đối diện nhau trên cùng một đường
   (lệch ngang ≤ 1,25 bút): nét bị dòng kẻ cắt ngang.
7. Làm mượt Gauss dọc đường (sigma 0,25 bút, giữ hai đầu), Douglas-Peucker 0,07 bút. Vòng kín được rút gọn thành hai
   nửa (Douglas-Peucker trên đường có hai đầu trùng nhau làm rơi đoạn khép vòng).
8. Vòng kín bắt đầu ở phía trên bên phải và chạy ngược chiều kim đồng hồ (cách viết o, a); nét hở trái sang phải như cũ.
   Chấm 2 pixel được giữ thành chấm; trên trang, chấm ngắn hơn 0,25 mm được kéo dài quanh tâm (`recovery_v2.DOT_MM`), vì
   trình sửa của Staff từ chối nét dưới 0,2 mm.

## 4. Bench

`scripts/bench_ot1_strokes.py` (dữ liệu trong `benchmarks/data/ot1_strokes/`, không commit):

- `build`: 6 ảnh tổng hợp, câu tiếng Việt viết bằng Hershey cursive / script (`compose_text`), bút tròn 0,3–1,0 mm, giấy
  ngả màu, ánh sáng không đều, nhiễu, JPEG; đường bút làm đáp án.
- `real/`: 6 ảnh thật cắt từ `docs/report_samples/ot1v2_round5/*.png` (nửa trái của ảnh báo cáo, độ phân giải thấp hơn
  ảnh gốc của chủ dự án; 22 ảnh gốc không có trong repo).
- `run --tag X [--tracer v1|v2]`: chạy `recovery_v2.recover_page` thật, lưu ảnh skeleton (mực xám, skeleton đỏ, ngã ba,
  đầu nét) và ảnh nét (mỗi nét một màu, đầu nét có số theo thứ tự viết).
- `compare A B`: bảng số và ảnh ảnh gốc | A | B.

| Ảnh | Số nét | Đầu nét giả | F1 | Độ xoay /100 px |
|---|---|---|---|---|
| syn1 cursive 0,5 mm | 39 → 35 | 25 → 19 | 96,56 → 96,40 | 4,66 → 4,36 |
| syn2 script 0,6 mm | 36 → 37 | 25 → 22 | 98,06 → 97,94 | 4,93 → 4,52 |
| syn3 cursive 0,3 mm | 39 → 41 | 41 → 38 | 90,76 → 91,51 | 6,56 → 6,11 |
| syn4 cursive 1,0 mm | 43 → 40 | 29 → 21 | 98,15 → 97,78 | 3,80 → 3,51 |
| syn5 script 0,8 mm | 44 → 40 | 27 → 25 | 98,45 → 98,27 | 4,84 → 4,52 |
| syn6 cursive 0,4 mm | 45 → 42 | 32 → 28 | 96,56 → 96,43 | 5,57 → 5,10 |

Số nét tăng ở syn2 / syn3 là các chấm và dấu nhỏ trước đây bị mất.

| Ảnh thật | Số nét | Nét < 2 bút | Độ dài TB (px) |
|---|---|---|---|
| real_1 (thư cũ, rách, kẻ dòng, rất nhỏ) | 1126 → 981 | 443 → 343 | 21,8 → 24,3 |
| real_9 (giấy ô ly) | 349 → 244 | 151 → 72 | 19,4 → 27,1 |
| real_10 (giấy ô ly) | 342 → 234 | 160 → 71 | 20,0 → 28,8 |
| real_11 (giấy ô ly) | 195 → 136 | 49 → 29 | 44,1 → 61,6 |
| real_12 (giấy ô ly) | 230 → 173 | 98 → 68 | 29,5 → 37,5 |
| real_8 (sách in, không phải chữ tay: không đổi đáng kể) | 476 → 487 | 97 → 115 | 21,7 → 20,8 |

Ảnh trước / sau: `benchmarks/data/ot1_strokes/out/compare_before_after/` và năm ảnh cắt phóng to `out/summary_*.jpg`.

## 5. Còn lại

- Phần làm sạch (bỏ dòng kẻ) cắt đứt nét ở ảnh độ phân giải thấp: nên xem `ruling.py` / `FINE_CLOSE` riêng.
- Một chấm chữ i nằm đúng trên một đường kẻ dọc đã xoá có thể bị bỏ cùng cột chấm.
- Thứ tự nét giữa các chữ vẫn là `recovery._reading_order` (không đổi).
- Chưa chạy bộ đo F1 220 ảnh (`benchmark_ot1v2.py`): dữ liệu `benchmarks/data/viet_hw` không có trên máy này.
