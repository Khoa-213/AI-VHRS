# Phục dựng OT-1 v2 trên chữ viết tay thật (2026-12-01)

Lần đo trước (`OT1_LEARNED_INK_2026-11-30.md`) chỉ dùng font, không phải chữ tay. Chủ dự án gửi 22 ảnh chữ viết tay (thư mục `Ảnh chữ viết tay/` ở gốc repo, chưa commit). Lần này đo lại bản đang chạy, **OT-1 v2**. Không sửa dòng code nào của engine.

## 1. Kết luận

- **Trên chữ tay thật, OT-1 v2 đạt F1 92,25 %.** Trên font, cùng cách đo, là 96,21 % (50 ảnh) và 96,98 % (220 ảnh). Font đánh giá engine cao hơn thực tế khoảng 4–5 điểm.
- **Phần chữ tay thật làm giảm điểm nhiều nhất là độ phủ nét** (R 89,6 %), không phải nhiễu (P 95,3 %). Chữ nghiêng liền nét, nhỏ và dày đặc bị mất hoặc đứt nét: ảnh 13 sạch mà F1 chỉ 89,0; ảnh 15 là 93,8.
- **Ba kiểu yếu nhất vẫn như trên font, nhưng nặng hơn:**

  | Kiểu ảnh | F1 |
  |---|---|
  | Trang rách | 84,5 |
  | Trộn nhiều lỗi | 84,7 |
  | Chụp trên nền gỗ, nghiêng | 90,4 |

  Trang rách thì nhiễu là chính (P 83): mép rách bị nhận là nét. Trộn nhiều lỗi thì mất nét là chính (R 79).
- **Trên ảnh chụp thật có những lỗi mà bộ đo tổng hợp không có** (mục 4):
  - lưới ô ly hoặc dòng kẻ đứt nét bị giữ lại thành nét;
  - mực đỏ cạnh mực đen bị mất;
  - phần trang bị tối hoặc bóng thì mất cả dòng chữ;
  - thân bút, logo, mép giấy rách bị viết thành nét.
- **Con số "độ giống" (`similarity_score`) không phản ánh chất lượng**: trên 22 ảnh thật, ảnh nào cũng được 97,0–99,5 %, kể cả những ảnh mà lưới ô ly bị chép gần hết thành nét (ảnh 4, 5, 12). Trên bộ tổng hợp, nó ở 97,6–98,6 trong khi F1 chạy từ 84 đến 95. Đính chính: số này **chỉ hiện cho Staff** (nhãn "Nét khớp với mực đã tách", đúng với cách tính), khách không thấy, và FE_API_GUIDE đã ghi "đừng hiện như độ chính xác". Không cần đổi.

## 2. Ảnh nhận được

22 ảnh, đa số tải từ mạng (tên file kiểu Pinterest, bài báo, TikTok, Lemon8). Phân loại sau khi xem từng ảnh:

| Nhóm | Ảnh | Dùng thế nào |
|---|---|---|
| Font, không phải chữ tay | 7 (ghi "Font Việt hoá"); 17 và 21 có thể là font (nét đều, có logo trang web) | Chỉ chạy định tính |
| Không phải tiếng Việt | 4, 10 (chữ Hán) | Chỉ chạy định tính |
| Chữ Việt viết tay | 0, 1, 2, 3, 5, 6, 8, 9, 11, 12, 13, 14, 15, 16, 18, 19, 20 | Định tính; 9 ảnh dùng để đo F1 (mục 3) |

Ảnh có logo hoặc watermark: 12, 17, 21. Chủ dự án nên xác nhận quyền dùng trước khi đưa bất kỳ ảnh nào vào repo hay tài liệu nộp.

## 3. Đo F1 (chữ tay thật, hư hại tổng hợp)

**Cách đo** giữ nguyên `BE/scripts/benchmark_ot1v2.py`, chỉ thay trang nguồn:

- Trang nguồn là 9 ảnh nền đủ sạch để lấy nét làm đáp án bằng quy tắc sẵn có của benchmark (làm phẳng nền, Otsu, bỏ đốm): 1, 2, 3, 8, 9, 13, 15, 18, 20.
- Ảnh 1, 2, 3, 13 được cắt bỏ viền giấy, thân bút và hoa trang trí. Ảnh 2 còn sót một mẩu thân bút nhỏ trong đáp án.
- Mỗi trang dựng 10 kiểu hư hại như cũ, tổng cộng 90 ảnh, seed 2026.

Đáp án vẫn do một quy tắc tạo ra chứ không phải người đánh dấu, nên nét đậm có thể dày hơn thật. Số liệu dùng để so với lần đo trên font, không phải độ chính xác tuyệt đối.

| Kiểu hư hại | Chữ tay thật F1 | P | R | Font F1 (50 ảnh, 2026-11-30) |
|---|---|---|---|---|
| sạch | 95,24 | 98,15 | 92,56 | 98,06 |
| dòng kẻ | 94,77 | 97,69 | 92,06 | 97,82 |
| dòng kẻ cùng màu mực | 94,35 | 97,04 | 91,84 | 97,39 |
| nếp gấp | 94,95 | 97,68 | 92,39 | 97,81 |
| rách | **84,50** | 83,07 | 86,81 | 91,46 |
| nền | 90,40 | 96,36 | 85,29 | 96,36 |
| vết ố | 95,20 | 98,16 | 92,47 | 98,21 |
| độ phân giải thấp | 94,93 | 97,96 | 92,13 | 98,04 |
| trộn nhiều lỗi | **84,65** | 90,78 | 79,46 | 90,03 |
| dòng kẻ khó | 93,53 | 96,08 | 91,18 | 96,89 |
| **Tất cả** | **92,25** | 95,30 | 89,62 | 96,21 |

- Thời gian: 0,43 s / ảnh (CPU máy Mac).
- Theo từng trang (F1 trung bình 10 kiểu; ở trang sạch):

  | Ảnh | 9 | 3 | 1 | 8 | 2 | 20 | 18 | 15 | 13 |
  |---|---|---|---|---|---|---|---|---|---|
  | F1 trung bình | 96,3 | 96,0 | 94,1 | 94,1 | 92,0 | 92,0 | 91,2 | 88,6 | 86,1 |
  | F1 trang sạch | 98,1 | 98,2 | 96,8 | 97,1 | 95,0 | 95,1 | 94,1 | 93,8 | 89,0 |

  Chữ rời, nét đều (9, 3) gần bằng font. Chữ nghiêng liền nét, nhỏ, nhiều nét đè (13, 15, 18) kém rõ.

## 4. Chạy trên ảnh chụp gốc (không có đáp án, xem bằng mắt)

OT-1 v2 chạy được cả 22 ảnh (0,2–4,1 s / ảnh), không ảnh nào lỗi. Ảnh chồng nét phục dựng lên ảnh gốc cho thấy:

| Kết quả | Ảnh | Ghi chú |
|---|---|---|
| Tốt | 1, 3, 7, 9, 10, 13, 15, 17, 18, 20 | Giấy ố vàng (1), giấy kẻ dòng nhạt (9, 15), mực tím trên ô ly (13), chữ Hán (10) đều ra đúng chữ |
| Lưới hoặc dòng kẻ bị giữ thành nét | 4, 5, 12, 16 | Ô ly nhìn nghiêng, ô ly xanh cạnh mực xanh, dòng kẻ đứt nét |
| Mất mực màu | 14 | Tiêu đề mực đỏ "Hè sang" gần như mất, phần mực đen còn đủ |
| Mất chữ ở vùng tối hoặc bóng | 6 | Thư cả trang: mất 2 dòng đầu và mép phải; có cảnh báo `PAPER_EDGE_UNSURE` |
| Chữ nhỏ, ảnh nhỏ thành gạch | 0 | Ảnh 550 px, chữ thư pháp dày đặc trên ô ly; không có cảnh báo `LOW_RESOLUTION` |
| Vật lạ thành nét | 2, 5, 21 | Thân bút (2, 5), logo Lemon8 và mép giấy xé (21) |
| Gần ổn | 8, 11, 19 | Vài mẩu dòng kẻ ở lề (8); một ít rác ở nền vải (11); 19 là phiếu in sẵn nên phần chữ in cũng bị chép |

Cảnh báo `LOW_RESOLUTION` không ổn định: ảnh 0 (550 × 451) không có cảnh báo, ảnh 18 (490 × 490) thì có.

## 5. Hướng làm tiếp (bản đề xuất ban đầu; chủ dự án chọn "làm hết", kết quả ở mục 7)

Thứ tự theo lợi ích trên ảnh thật, tất cả đều theo cách cổ điển, không train AI:

1. **Thay con số "độ giống" cho khách** bằng một chỉ số có ý nghĩa, hoặc thôi hiện nó. Hiện số này luôn 97–99 % nên làm khách yên tâm sai. Việc này đổi nội dung khách thấy, nên cần chủ dự án duyệt.
2. **Loại lưới ô ly và dòng kẻ đứt nét** (ảnh 4, 5, 12, 16). Đây là giấy học sinh Việt Nam hay dùng nhất; hiện engine chỉ xử lý tốt dòng kẻ liền và nhạt.
3. **Loại mép rách, thân bút, logo** trước khi tách mực. Đây là các vùng dài, sáng hoặc rất đậm, không có độ dày nét. Đo trên kiểu "rách" (84,5) và ảnh 2, 5, 21.
4. **Giữ mực màu** (đỏ, tím) khi trang có nhiều màu mực (ảnh 14).
5. **Chữ liền nét nhỏ** (ảnh 13, 15, 18): giảm đứt nét ở chỗ nối. Cần xem kỹ bước làm mảnh nét.
6. Ảnh tối hoặc bóng một phần (ảnh 6) và cảnh báo độ phân giải: có thể chỉ cần cảnh báo rõ cho khách chụp lại.

## 7. Đã sửa (2026-12-01, chủ dự án: "Làm hết luôn đi")

Thêm vào bộ đo 5 kiểu ảnh mà ảnh thật hỏng nhưng bộ cũ chưa có (`scripts/benchmark_ot1v2.py build-extra`, bộ `synthetic_x`, dựng từ 9 trang chữ tay thật): `grid` (ô ly), `grid_tilt` (ô ly chụp nghiêng 8–25 độ, có hình thang), `dashed` (dòng kẻ đứt nét), `two_colours` (tiêu đề mực đỏ), `objects` (bút trong suốt + logo màu). Mọi thay đổi được đo trên cả ba bộ: font 220 ảnh, chữ tay 90 ảnh, kiểu mới 45 ảnh.

| Bộ / kiểu | Trước | Sau |
|---|---|---|
| Font, tất cả (220) | 96,98 | **97,43** |
| Font, rách | 93,03 | 95,09 |
| Font, trộn nhiều lỗi | 90,44 | 92,85 |
| Chữ tay, tất cả (90) | 92,25 | **92,90** |
| Chữ tay, rách | 84,50 | 90,02 |
| Chữ tay, trộn nhiều lỗi | 84,65 | 85,68 |
| Kiểu mới, tất cả (45) | 88,57 | **91,95** |
| Ô ly chụp nghiêng | 80,21 | 86,97 |
| Dòng kẻ đứt nét | 82,78 | 91,19 |
| Hai màu mực | 93,40 | 95,16 |
| Ô ly thẳng / vật lạ | 91,59 / 94,86 | không đổi |
| Giây / ảnh (font) | 0,49 | 0,53 |

Không kiểu nào của hai bộ cũ giảm quá 0,15 điểm.

Đã sửa (cổ điển, không thêm thư viện, không train):

1. **Họ dòng kẻ song song** (`folds.py`, `FAMILY_MIN` 4, `FAMILY_DEG` 10): một đường thẳng đậm như nét bút nhưng thuộc một họ từ 4 đường song song trở lên **và trơn** (hai bên gần như không có mực, `FAMILY_SIDE` 0,10) là dòng in, không phải gạch chân. Luật "trơn" được thêm sau khi lần thử đầu xoá mất cả hàng chữ nhỏ trên giấy ô ly (ảnh 0 và 19): hàng chữ cũng thẳng hàng và cách đều. Đo trên ảnh thật: hàng chữ ảnh 19 có mực ở hai bên từ 0,15, lưới ảnh 12 từ 0,04 đến 0,14.
2. **Dòng kẻ đứt nét**: tìm đoạn thẳng với khe hở tới 3 % cạnh ngắn, nhận khi các gạch có độ dài gần bằng nhau (`_dashed_ok`); thêm tầng nhận từng mẩu gạch theo hình dạng, từ 5 mẩu thẳng hàng trở lên (`dash_pieces`). Đã thử kéo dài đường đã nhận ra hết khung ảnh: kém hơn (góc lệch nhỏ làm đầu đường lệch khỏi gạch thật), đã bỏ.
3. **Góc dò dòng kẻ** ±15 → ±30 độ (`ruling.SEARCH_DEG`): ảnh ô ly chụp xoay 20–25 độ (ảnh 12).
4. **Khe rách** (`recovery_v2._gaps`, lý do mới `TEAR` trong `noise_removed`): dải tối dài, hẹp, dày từ 2 nét bút trở lên; bỏ mực trong vòng nửa nét bút quanh dải.
5. **Bút màu thứ hai** (`_off_colour`): mảnh khác màu bút chính không bị coi là chữ in khi có từ 8 mảnh, dáng gọn như con chữ, dày như nét bút, màu rõ (độ bão hoà ≥ 20; đo: bút đỏ / tím 38–47, mép rách / bóng / lưới / thân bút 0–11) và gần đậm như mực chính (đốm ố nâu ở mép giấy cũ, ảnh 1, không đạt).
6. **Tờ giấy có góc tối trên nền tối** (`paper.bright_mask`, `BRIGHT_RETRY`): khi đã có `PAPER_EDGE_UNSURE`, thử lấy tờ giấy là vùng sáng của ảnh; dùng khi nó cắt ít chữ hơn. Ảnh 6: hết cảnh báo, ra đủ cả trang (trước mất 2 dòng đầu, mép phải và các dòng cuối). Không ảnh nào trong bộ tổng hợp kích hoạt (không có cảnh báo).

Đã thử, không giữ:

- **Mực nằm ngoài giấy** (nền quanh mảnh mực tối hơn 60 % mặt giấy): không bắt được mẩu nào trên ảnh 2 (chữ in trên thân bút) và 21 (logo) vì nền ở đó chỉ xám, không có lợi đo được.

Chưa sửa:

- **Chữ liền nét nhỏ bị đứt** (mục 5.5): xem kỹ thì chỗ nối giữa các chữ hiếm khi đứt; phần sót là dấu chấm, dấu thanh nhỏ và vòng chữ bị mực lấp. Ở ảnh 13, phần sót lớn nhất là viền hoa in sẵn ở mép trái lọt vào đáp án do cắt ảnh chưa sát; engine bỏ nó là đúng, nên F1 của ảnh 13 bị tính thấp oan. Không có lỗi rõ để sửa.
- Còn sót trên ảnh thật: vài đoạn lưới ở ảnh 4, 5, 12 (nhất là đường lưới cắt qua nhiều hàng chữ, luật "trơn" để lại), một phần gạch ở ảnh 16, chữ in trên thân bút ảnh 2, logo và vệt mép giấy xé ở ảnh 21; ảnh 0 (550 px, chữ thư pháp dày) vẫn không đọc được.

Ảnh thật sau khi sửa (so bằng mắt với bản trước): tốt lên rõ ở 4, 6, 11, 12, 14, 16; không đổi ở 0, 1, 3, 7, 8, 9, 10, 13, 15, 17, 18, 19, 20, 21; ảnh 2 và 5 bớt vài mẩu.

## 6. Tái lập

- Ảnh: thư mục `Ảnh chữ viết tay/` của chủ dự án; được chuyển sang PNG và đánh số 00–21 theo thứ tự tên file.
- Bộ kiểu mới: `python scripts/benchmark_ot1v2.py build-extra --src benchmarks/data/ot1v2/hw_src --set x`, đo: `python scripts/benchmark_ot1v2.py measure --engine v2 --set x --tag <tên>` (bộ chữ tay: `--set hw`).
- Script và kết quả thô nằm trong `BE/benchmarks/data/ot1v2/` (thư mục không commit; `results_v2_BASE_*` trước khi sửa, `results_v2_Z1_*` sau):
  - `bench_real_hw.py`: vùng cắt, đổi thư mục nguồn của `benchmark_ot1v2`, rồi `build` / `measure`;
  - `results_v2_REAL_HW.json`;
  - `real_v2.json`: chạy trên 22 ảnh gốc.
