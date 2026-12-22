# Đọc phiếu mẫu chữ thật (OT-2, O2), đo ngày 2026-12-05

Mục còn để ngỏ của O2 (`docs/OT2_LEARNED_STYLE_PLAN.md` mục 9): đo bộ đọc phiếu trên phiếu thật do người viết. Chủ dự án gửi
**2 bộ phiếu** (mỗi bộ 3 trang `SHEET_V1`), chụp bằng điện thoại. Ảnh chỉ dùng để đo trên máy, **không commit**, không gửi
cho dịch vụ nào.

- **Bộ A**: chữ viết nghiêng, có nét móc (kiểu chữ học sinh).
- **Bộ B**: chữ in đứng. Trang 3 có ô vuông góc dưới bên trái bị nhoè (chụp rung).

Code: `app/services/stroke_ai/sample_sheet.py`. Test (ảnh tổng hợp): `tests/test_ot2_style_sheet.py`.

## 1. Kết quả

Số ô đọc được (`OK`) trên tổng số ô của trang; độ phủ = phần trăm chữ và dấu của phiếu có ít nhất một mẫu dùng được.

| | Trang 1 | Trang 2 | Trang 3 | Độ phủ |
|---|---|---|---|---|
| A, bộ đọc cũ | 17/72 | 19/72 | 21/50 | 31,4 % |
| A, bộ đọc mới | **72/72** | **72/72** | **50/50** | **100 %** |
| B, bộ đọc cũ | 40/72 | 72/72 | không tìm thấy 4 góc | 57,0 % |
| B, bộ đọc mới | **72/72** | **72/72** | **49/50** | **100 %** |

Ô duy nhất còn bị loại (B, một ô `ă`): dấu trăng viết dính vào thân chữ, nên không tách được dấu (`MARKS_UNCLEAR`). Ô `ă` thứ
hai của bộ B vẫn dùng được.

## 2. Bộ đọc cũ sai ở đâu, sửa thế nào

1. **Ô bị lệch tới 5,4 mm.** Bộ đọc nắn cả trang chỉ bằng 4 ô vuông đen ở góc. Giấy thật hơi cong và ống kính điện thoại làm
   méo ảnh, nên ở các hàng giữa trang (và cuối trang của ảnh có góc nhoè) ô in lệch 1 đến 5,4 mm so với vị trí trên phiếu.
   Đường viền in của ô lọt vào vùng cắt và ô bị báo `OVERFLOW`, dù chữ nằm gọn trong ô.
   - Sửa: sau khi nắn trang, **tìm lại từng ô**: hai đường viền ngang và hai đường viền dọc in sẵn, gần vị trí dự kiến (tối đa
     5 mm), cách nhau đúng một cỡ ô (± 0,8 mm, để không lấy nhầm viền ô bên cạnh cách 2 mm). Mỗi ô bắt đầu tìm từ độ lệch
     của ô bên trái (hoặc ô phía trên) đã tìm được, nên độ cong tăng dần qua trang vẫn theo được. Vùng cắt và đơn vị nét
     theo đúng ô tìm được.
   - Dung sai cỡ ô lúc đầu đặt 1,5 mm thì lấy nhầm viền ô bên cạnh (trang 2 của B tụt từ 72 xuống 49 ô): thu xuống 0,8 mm.
2. **Không thấy ô vuông góc nhoè.** Ô vuông bị rung dài ra một chiều (tỉ lệ cạnh 1,47, ngưỡng cũ 1,4): nới lên 1,6; vẫn giữ
   điều kiện ô đặc và bốn ô gần cùng cỡ.
3. **Mất chấm.** Làm mảnh nét biến một chấm bút thành một điểm và bộ dò nét bỏ nó: dấu chấm, dấu hai chấm bị coi là ô trống,
   dấu nặng mất (`MARKS_UNCLEAR`), chấm chữ `i` lúc có lúc không. Sửa (chỉ ở bộ đọc phiếu, phục dựng OT-1 không đổi): mảng
   mực nào không có nét dò được đi qua thì giữ thành một nét chấm ngắn; ô dấu câu dùng ngưỡng ô trống 0,12 mm² thay vì 0,6.
4. **Dấu so với vạch in, không so với chữ.** Cả hai người viết thân chữ `a` chỉ cao khoảng 0,5 đến 0,6 lần vạch chiều cao
   chữ, nên dấu đặt đúng chỗ vẫn nằm dưới vạch trên và dấu nặng nằm trên chân chữ. Sửa: thân chữ là mảnh thấp nhất có độ cao
   (ít nhất nửa mảnh cao nhất); dấu trên là mảnh nằm hẳn trên đỉnh thân chữ, dấu nặng là mảnh nhỏ nằm hẳn dưới đáy thân chữ,
   cả hai gần thân chữ theo chiều ngang; chấm bẩn ở xa bị bỏ qua.

## 3. Còn lại (chưa sửa)

- **Chất lượng nét của chữ nghiêng có móc (bộ A).** Viết thử một câu bằng bộ nét A thì nhiều chữ bị tách thành vài nét ngắn
  (ví dụ `h` 3 đến 4 nét, có mẩu 2 điểm). Mẩu này đến từ bộ dò nét dùng chung với OT-1 (cùng kết quả ở bộ đọc cũ trên các ô
  đọc được), không phải từ bước giữ chấm. Bộ B (chữ in) ít bị hơn. Manager vẫn bỏ được từng mẫu hỏng trước khi duyệt; cải
  thiện bộ dò nét cho chữ viết tay liền nét là việc riêng.
- Chỉ có 2 người viết, 6 ảnh: chưa đo được nhận diện người viết, và chưa thử nhiều kiểu chụp (bóng đổ, chụp xa).

## 4. Nối chữ liền ("viết liền") và hướng B, đo cùng ngày

**Hướng B (mô hình sinh nét few-shot, kế hoạch mục 3).** Tra cứu 2026-12-05: mô hình sinh nét **trực tuyến** (ra chuỗi điểm, không phải ảnh) gần nhất là DiffInk (ICLR 2026, mã nguồn trên GitHub, huấn luyện trên CASIA-OLHWDB tiếng Trung; chưa thấy trọng số công bố). Các mô hình few-shot khác (DiffusionPen, Handwriting Transformers) sinh **ảnh**, không dùng được cho robot. Bộ dữ liệu nét trực tuyến tiếng Việt duy nhất tìm thấy, HANDS-VNOnDB (200 người viết, 1.146 đoạn), **chỉ cho mục đích nghiên cứu, không thương mại**. Kết luận: hướng B vẫn là nghiên cứu (cần dữ liệu có giấy phép, GPU, đo), chưa đưa vào sản phẩm; không có dòng code nào giả làm việc này.

**Nối chữ liền từ chính nét của khách (không AI, làm được ngay).** `text_to_stroke.join_letters`: hai chữ thường liền nhau được nối thành một nét khi chữ trước kết thúc gần chân chữ ở mép phải và chữ sau bắt đầu gần chân chữ ở mép trái, bút đi ngang (đuôi nét vào / nét ra của người viết chữ liền); chữ in bắt đầu từ trên nên không nối. Dấu (chấm i, gạch t, dấu mũ) của chữ đã nối chờ đến cuối từ.

Đo trên hai bộ phiếu chụp ảnh (câu 10 từ, 32 cặp chữ thường):

| Luật | A (chữ nghiêng) | B (chữ in) |
|---|---|---|
| Lấy đầu / cuối nét theo thứ tự bộ dò | 5 nối | 3 nối (sai) |
| Chọn đầu nét gần chân chữ hai mép | 11 | 6 (sai) |
| + bút phải đi ngang ở đuôi (0,3 xh) | 2 | 1 (sai) |
| đuôi ngắn hơn (0,1 xh) | 6 | 2 (sai) |

Nét dò từ ảnh không có hướng viết, nét chữ liền còn bị tách vụn (xem mục 3), nên không có luật nào vừa bắt được chữ liền của A vừa không nối nhầm B. **Quyết định:** chỉ nối chữ **viết trên màn hình** (`ordered`: nét có thứ tự và hướng thật); chữ từ ảnh chụp không bao giờ nối. Kiểm chứng bằng bộ nét tổng hợp có đuôi nét (`tests/test_ot2_compose.py`), chưa có bộ nét thật vẽ trên màn hình để đo. `engine.letters` ghi `joined` kèm `joined_pairs` khi có cặp được nối.


## 5. Ô đọc thiếu nét (`INCOMPLETE`, đo thêm 2026-12-05)

Một ô được chấm `OK` chỉ cần có mực và không chạm viền; nếu bộ dò làm mất một phần chữ (đuôi, vòng), mẫu thiếu nét vẫn đi vào
bộ glyph và viết vào đơn. Đo trên 387 ô `OK` của 2 bộ phiếu trên: vẽ lại các nét dò được với độ dày bút + 4 px, lấy các mảng
mực không nét nào phủ, đo đường chéo khung của mảng dài nhất.

- Đầu nét bị bộ dò cắt ngắn: tối đa 1,7 mm (109 ô > 0,5 mm, 33 ô > 1,0 mm, 4 ô > 1,5 mm).
- Ô thật sự mất một phần chữ: đuôi chữ "s" (bộ B, trang 1) 1,91 mm, một mảng chữ "Ơ" (bộ A, trang 2) 2,76 mm.
- Ngưỡng: max(1,8 mm, 2,4 × độ dày nét). Kết quả: đúng 2 ô trên thành `INCOMPLETE`, không ô nào khác; độ phủ hai bộ vẫn 100 %
  (mỗi chữ còn mẫu khác).
- Tỉ lệ mực được phủ (cách đo đầu tiên) không tách được hai trường hợp: ô thấp nhất (0,76) là "z" chỉ bị cắt hai đầu nét.
- Ảnh tổng hợp của test (bút 0,8–0,9 mm): "M", "w" bị cắt đỉnh 1,85 mm (dưới 2,4 × độ dày, không gắn cờ); chữ "K"/"k" vẽ theo
  font Hershey (nhánh dưới mọc từ giữa nhánh trên) **mất cả nhánh trên** (2,3–5,8 mm) ngay ở bước làm mảnh nét của bộ dò dùng
  chung với OT-1. Chưa sửa bộ dò (cần đo lại OT-1); ô đó giờ là `INCOMPLETE` thay vì `OK`.

## 6. Ô viết nhầm chữ (viết lệch một ô, đo thêm 2026-12-05)

Bộ "my font" (#580, đã duyệt) viết "A" ba lần và "B" ba lần ở trang 2: ô "B" đầu chứa "A", cả hai ô "C" chứa "B", nên mọi chữ "C"
của đơn ra "B" (khách gõ "COn yêu mẹ" được "BOn"). Bộ đọc chỉ xét ô có nét rõ, không nhận dạng chữ, nên ba ô đều `OK` và lọt qua duyệt.

Kiểm tra mới (`stroke_ai/sheet_check.py`, gọi từ `describe`): mỗi ô so hình (không theo cỡ, khoảng cách chamfer hai chiều trên lưới
64 × 64) với chữ chuẩn một nét Hershey của chính nó và của chữ in ngay trước / sau, và với các ô người viết đã viết. Gắn cờ khi
(1) gần chữ chuẩn bên cạnh hơn hẳn chữ chuẩn của nó (tỉ lệ < 0,7), (2) gần một ô thật của chữ bên cạnh như hai ô cùng chữ thường gần
nhau (< 1,3 × trung vị của người viết, sàn 0,025), (3) gần ô đó hơn các ô cùng chữ còn lại (bỏ ô cùng chữ cũng thoả (1) và (2)),
(4) tích (1) × (2) < 0,5. Chỉ cảnh báo, không chặn gửi duyệt.

| Bộ | Ô `OK` xét | Gắn cờ | Ghi chú |
|---|---|---|---|
| #580 my font | 165 | p2c17 B→A, p2c19 C→B, p2c20 C→B (điểm 0,48 / 0,44 / 0,32) | đúng ba ô viết lệch |
| #606 bản sửa của #580 | 165 | không | ba ô đã viết lại đúng |
| #573 | 144 | không | ô gần ngưỡng nhất: "h" có chấm lạc giống "i", điểm 0,54 |
| #574 | 165 | không | gần nhất "8" giống "7", 0,59 |

- Khoảng cách giữa điểm ô thật sự lệch (≤ 0,48) và ô viết đúng gần nhất (0,54) hẹp; kết quả giữ nguyên khi đổi lưới 48 / 64 / 80.
- Phiếu tổng hợp (chữ Hershey, mỗi ô lệch cỡ ±6 %, nghiêng ±0,06, rung 0,06 mm; test `_hand_page`): 20/20 lần đúng ba ô, không báo nhầm.
  Rung mạnh hơn (±10 %, 0,1 mm): bắt 56/60 ô lệch, 2 báo nhầm trên 20 phiếu; rất ẩu (±15 %, 0,12 mm): 39/60, 0 báo nhầm.
- Không bắt: cặp chữ vốn giống nhau theo hình (c/C, o/O, l/I khi viết giống), cả mọi ô của một chữ viết thành chữ không nằm cạnh nó.
- Thời gian: ~20 ms mỗi bộ (lần đầu nạp font Hershey ~0,5 s).
- **Lệch dây chuyền** (bộ #618, bản sửa của #580, thêm cùng ngày): cả hai ô "B" chứa "A", cả hai ô "C" chứa "B", nên không còn
  ô "B" thật nào để so và bản đầu chỉ bắt ô "B" đầu. Thêm bước lan (`_spread`): từ một ô đã gắn cờ, xét các ô cùng chữ (gần chữ
  chuẩn bên cạnh, gần những gì người viết viết cho chữ đó), và khi mọi ô của một chữ đều lệch về một phía thì xét chữ kế tiếp
  ở phía kia. #618: bắt đủ 4 ô; #573, #574, #606 vẫn không gắn cờ; phiếu tổng hợp lệch dây chuyền 20/20; rung ±10 %: 58/60, 2 báo
  nhầm (như trước); rất ẩu: 41/60, 0 báo nhầm. Chỉ chạy từ cờ đã có nên phiếu sạch vẫn sạch.
- **Báo ngay khi vừa viết (2026-12-07, chủ dự án: "tính năng không hoạt động")**: trên web, trang được kiểm mỗi lần rời một ô,
  nhưng `MIN_PAIRS = 10` (số ô có ô cùng chữ cần có để biết khoảng cách thường của người viết) nên trước ô thứ 11 không xét
  gì: ô "b" đầu viết thành "a" (ô 4) chỉ được báo sau 7 ô nữa. Mô phỏng viết lần lượt trang 1 trên phiếu tổng hợp (20 seed,
  tay thường và tay run ±10 % / 0,1 mm, script trong phiên): với 10, lệch kiểu #580 báo trễ trung vị 4 ô (tối đa 7); với 3
  (một chữ đã viết đủ 3 ô) báo trễ 0 ô; lệch sang chữ SAU (ô "c" viết "d") báo khi ô "d" đầu được viết (trễ 3 ô, vì cần một
  ô "d" thật của người viết để so, như trước); báo nhầm không đổi ở cả hai ngưỡng: 0/20 trang tay thường, 1/20 trang tay run.
  Chọn `MIN_PAIRS = 3`. Chưa đo lại trên 5 phiếu thật (phiên này không truy cập DB); các ngưỡng (1)–(4) không đổi nên kết quả
  trên phiếu thật đã viết đủ ô giữ nguyên.
