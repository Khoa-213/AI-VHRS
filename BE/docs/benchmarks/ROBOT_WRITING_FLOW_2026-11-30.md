# Luồng viết của robot: độ chính xác theo phác thảo và tốc độ (2026-11-30)

Chủ dự án yêu cầu: "kiểm tra xem luồng viết của robot có chính xác theo bản phác thảo chưa, nếu chưa thì làm cho chính xác lên, tăng tốc độ viết nữa". Đây là **mô phỏng bằng chính code của BE và agent**, không chạy robot.

## 1. Cách đo

- Phác thảo: một lá thư tiếng Việt 427 nét trên A5, sinh bằng engine OT-3 thật (`text_to_stroke.compose_text`, cỡ 6 mm).
- Kế hoạch chuyển động: `BE/app/services/motion/plan.py` thật (lấy mẫu lại 0,2 mm, hồ sơ tốc độ theo độ cong).
- Lệnh robot: `robot_agent/vhrs_agent/linear_motion.segments` thật (gộp điểm gần thẳng hàng, dung sai 0,05 mm, đoạn dài tối đa 12 mm).
- Thông số máy trạm lấy từ `agent.json` chủ dự án gửi: `movel`, trần tốc độ 40 mm/s, gia tốc 100 mm/s² (mức trần của adapter), nhấc bút khoảng 10 mm.
- Thời gian: mỗi MoveL đi từ đứng yên tới đứng yên (hình thang tăng tốc / giảm tốc), cộng 0,03 s đứng yên khi tới đích, cộng thời gian kiểm tra trước mỗi lệnh (đọc tư thế, heartbeat, mã an toàn, góc khớp, nghiệm khớp). Thời gian kiểm tra chưa đo riêng: 0,15–0,25 s mỗi lệnh làm mô hình khớp số đo thật trên Supabase (`robot_runs`: 131 nét 18,5 phút, 85 nét 9 phút, 26 nét 2 phút 20 giây, tức 5,4–8,5 s / nét).
- Độ chính xác: khoảng cách từ mọi điểm trên đường robot đi (các dây cung MoveL) tới nét của phác thảo.

## 2. Độ chính xác theo phác thảo: đạt

| Dung sai gộp | Lệch lớn nhất | Lệch trung bình |
|---|---|---|
| 0 (chỉ gộp điểm thẳng hàng tuyệt đối) | 0,039 mm | 0,002 mm |
| 0,05 mm (đang dùng) | 0,059 mm | 0,010 mm |
| 0,1 mm (mức tối đa cho phép) | 0,111 mm | 0,027 mm |

Nét mực rộng khoảng 0,5 mm, nên đường robot đi trùng phác thảo về hình học. Sai lệch thật trên giấy đến từ chỗ khác: hiệu chuẩn (đã xử lý ở 0040 / 0041: khớp 4 góc với tờ giấy thật), mặt giấy không phẳng, độ rơ của giá bút. Những thứ này chỉ đo được trên robot.

## 3. Tốc độ: chậm vì "chạy – dừng"

Mỗi MoveL bắt đầu và kết thúc đứng yên, và trước mỗi lệnh agent kiểm 5–6 thứ qua mạng. Một nét chữ cong thành hàng chục lệnh nhỏ; mỗi nét còn thêm 3 lần dừng cho nhấc bút, di chuyển, hạ bút (10 mm mỗi chiều).

| Cấu hình (thời gian kiểm tra 0,15 s / lệnh) | Tổng | Phần viết | Giây / nét |
|---|---|---|---|
| Hiện tại | 38,3 phút | 13,9 phút | 5,38 |
| Viết liền nét, nghiệm khớp 0,03 s / đoạn | 29,2 phút | 5,6 phút | 4,10 |
| Viết liền nét, nghiệm khớp 0,08 s / đoạn | 30,9 phút | 7,3 phút | 4,35 |

Mô hình viết liền nét làm đúng như agent: gia tốc của máy trạm (100 mm/s²), một lần khởi động và một lần dừng mỗi chuyển động, kiểm tra một lần, cộng **một lần tính nghiệm khớp cho mỗi đoạn** trước khi robot chạy (thời gian mỗi lần chưa đo; 0,03–0,08 s là khoảng giả định). Chuyển động chỉ có một MoveL (184 / 427 nét chữ, phần lớn là dấu và nét ngắn) vẫn chạy – dừng như cũ. Góc cua không bị giảm tốc trong mô hình nên con số còn hơi lạc quan.

**Phần viết nhanh khoảng 2–2,5 lần** (bản nháp trước ghi 4 lần là quá lạc quan: dùng gia tốc 300 / 500 mm/s² của bộ lập kế hoạch thay vì 100 của máy trạm và bỏ qua thời gian tính nghiệm khớp; Fable 5.2 rà soát và chỉ ra). Tổng thời gian giảm khoảng 20–24 %. Phần còn lại (khoảng 24 phút, 64 % thời gian hiện tại) là nhấc / di chuyển / hạ bút giữa các nét.

## 4. Đã làm: viết liền nét (chủ dự án chọn, mặc định TẮT)

`robot_agent/vhrs_agent/linear_motion.LinearExecutor.execute_blended`, bật bằng `fairino.linear_blend_mm` (0 < r ≤ 0,5 mm) trong `agent.json`:

- Trước khi robot chạy: kiểm vị trí đầu nét, heartbeat, mã an toàn, rồi tính **nghiệm khớp của mọi điểm trong nét** (nối tiếp nhau), từ chối nếu đổi nhánh cổ tay hoặc gần giới hạn khớp. Nét bị từ chối thì chưa có lệnh nào được gửi.
- Gửi MoveL có bán kính nối (điểm cuối bán kính 0, dừng hẳn); bán kính không lớn hơn nửa đoạn kề bên. Chỉ xếp sẵn tối đa 6 lệnh trước đầu bút.
- Trong lúc chạy giữ nguyên giám sát cũ: gói trạng thái mới, heartbeat, mã an toàn, tạm dừng / dừng (`StopMotion` xoá hàng đợi), theo dõi lệch của runner, thời gian tối đa. Thêm: đầu bút lệch quá 1 mm khỏi đường nét thì dừng (`BLEND_OFF_PATH`).
- Đổi `linear_blend_mm` làm đổi chữ ký chạy, nên bắt buộc chạy thử nhấc bút REAL lại.
- Rà soát Fable 5.2 (2026-11-30) tìm ra và đã sửa: (1) sau khi watchdog của runner gửi StopMotion, vòng lặp còn gửi tiếp MoveL làm đầy lại hàng đợi vừa bị xoá; nay mọi lệnh gửi đều kiểm tra dừng / tạm dừng ngay trước đó, và khi lỗi thì chờ lệnh dừng đang bay xong rồi gửi thêm một StopMotion sau MoveL cuối; (2) yêu cầu dừng trong lúc tính nghiệm khớp bị bỏ qua; nay kiểm tra ở mỗi lần tính; (3) nét khép kín (dấu chấm, vòng nhỏ) có thể bị coi là "đã tới đích" trước khi robot chạy vì điểm cuối trùng điểm đầu; nay chỉ nhận là xong khi đã thấy robot chuyển động (`done = 0`) hoặc đi xa điểm đầu ít nhất nửa tầm của nét; (4) giới hạn 6 lệnh xếp trước không giữ được với nét đi lại chồng lên nhau; nay vị trí trên nét chỉ tiến về phía trước và chỉ nhảy sang đoạn sau khi gần hơn rõ ràng (0,05 mm), nên nếu sai thì chỉ xếp ít hơn. Thời gian tối đa không còn ngắn hơn khi chạy – dừng; lỗi timeout kèm mã lỗi controller và vị trí cuối.
- Test: `robot_agent/tests/test_blended_motion.py` (17, robot giả có hàng đợi lệnh, StopMotion xoá hàng đợi, kiểm thứ tự MoveL / StopMotion, nét khép kín với độ trễ khởi động, dừng trong lúc tính nghiệm, nét đi lại có nhiễu, timeout, MoveL bị từ chối giữa chừng). **Chưa thử trên robot thật**: cách controller V3.8 nối các lệnh, độ bo góc thật và độ trễ dừng cần người vận hành kiểm. Lần đầu: 0,1 mm, đứng ở nút dừng khẩn, xem `motion_stats` (`blended`, `off_path_max_mm`).

## 5. Đã làm: nhấc / hạ bút nhanh (chủ dự án: "càng gần tốc độ người viết càng tốt", mặc định TẮT)

Bốn thông số **tuỳ chọn** trong khối `motion` của máy trạm (`plan.MotionConfig`). Bỏ trống thì kế hoạch, mã băm kế hoạch và mã `AUTHORIZE` giữ nguyên như trước. Đặt giá trị thì kế hoạch đổi, nên phải chạy thử nhấc bút lại.

| Thông số | Ý nghĩa | Ràng buộc (sai → `INVALID_CONFIG`) |
|---|---|---|
| `near_hop_mm` | độ cao nhấc bút khi nét kế tiếp bắt đầu gần nét vừa viết (như người viết nhấc bút vài mm giữa các chữ) | ≤ `pen_up_clearance_mm`; đi cùng `near_hop_within_mm` |
| `near_hop_within_mm` | "gần" là bao xa (khoảng cách trên giấy từ cuối nét tới đầu nét kế) | đi cùng `near_hop_mm` |
| `retract_speed_mm_s` | tốc độ nhấc bút khỏi giấy (đi ra xa giấy) | ≤ `travel_speed_mm_s` |
| `plunge_slow_mm` | hạ bút ở tốc độ di chuyển xuống tới độ cao này, rồi hạ chậm (`approach_speed`) đoạn cuối và lúc chạm giấy | < `pen_up_clearance_mm` |

- Kế hoạch (`plan_page`): nét đầu trang và nét cuối trang luôn nhấc đủ `pen_up_clearance_mm`. Đoạn hạ nhanh và đoạn hạ chậm là **hai lệnh riêng**, nên tốc độ không bao giờ bị gộp (bộ gộp điểm thẳng hàng của agent lấy tốc độ cao nhất của đoạn gộp).
- Bộ kiểm tra (`validate`) kiểm lại độc lập: di chuyển thấp hơn `pen_up_clearance_mm` chỉ được khi không thấp hơn `near_hop_mm` và quãng di chuyển không dài hơn `near_hop_within_mm`; hạ bút ở tốc độ di chuyển chỉ được khi cả đoạn ở trên `plunge_slow_mm`; nhấc bút không nhanh hơn `retract_speed_mm_s`.
- Agent (`runner._join_air_moves`): đoạn di chuyển và đoạn hạ nhanh (cùng ở trên không) chạy thành **một** lệnh, robot không dừng phía trên đầu nét. Đoạn hạ chậm, lúc chạm giấy và lúc nhấc bút vẫn là lệnh riêng, dừng chính xác. Lần chạy thử nhấc bút nâng mọi đoạn di chuyển lên đủ `pen_up_clearance_mm` (`_at_least_clearance`), như phần viết.
- Viết liền nét chỉ áp cho nét viết và di chuyển trên không (`BLENDED_KINDS`); hạ bút, nhấc bút, và lệnh không rõ loại luôn chạy – dừng. Khi viết liền, mỗi đoạn chạy ở tốc độ cho đúng thời gian của bộ lập kế hoạch trên đoạn đó, nên chỗ giảm tốc ở góc nét được giữ (Fable 5.2 chỉ ra bản trước bỏ mất). `motion_stats` của viết liền có thêm `gap_mean_s` (thời gian kiểm tra trước khi chạy), `queue_starved_looks` (số lần hàng đợi cạn), `end_error_*` như cách cũ.

### Mô phỏng (cùng lá thư A5 427 nét, cùng máy trạm; `python scripts/simulate_robot_writing.py compare`)

Giá trị nhấc bút **chỉ dùng cho mô hình**: `near_hop_mm` 2, `near_hop_within_mm` 15, `retract_speed_mm_s` 40, `plunge_slow_mm` 1.

| Cấu hình | Tổng | Giây / nét |
|---|---|---|
| Hiện tại | 38,3 phút | 5,38 |
| Viết liền nét | 29,4 phút | 4,14 |
| Nhấc / hạ bút nhanh | 28,9 phút | 4,07 |
| **Cả hai** | **17,7 phút** | **2,49** |
| Cả hai, nghiệm khớp 0,08 s / đoạn | 19,8 phút | 2,79 |

Nhanh khoảng 2,2 lần so với hiện tại. Một người viết tay lá thư này mất cỡ vài phút.

## 6. Còn lại (chưa làm)

Những thứ còn giữ robot chậm hơn người viết đều là **thông số an toàn của máy trạm**, không tự đổi:

1. **Trần tốc độ 40 mm/s** (`speed_cap_mm_s`) và **gia tốc 100 mm/s²** (`linear_accel_mm_s2`, mức trần của adapter): giới hạn cả lúc viết lẫn lúc di chuyển.
2. **Thời gian kiểm tra trước mỗi lệnh** (0,15–0,25 s, ước lượng): đo thật từ `motion_stats.gap_mean_s`. Có thể tính nghiệm khớp của nét kế tiếp trong lúc đang di chuyển trên không.
3. **Tốc độ viết tối đa của bút** (`pen_types.v_max_mm_s`, ví dụ 30 mm/s cho bút gel): giới hạn chất lượng nét mực.
4. Thứ tự nét giữ nguyên thứ tự đọc (chủ dự án chốt 2026-11-29), không tối ưu quãng đường.

Cần kiểm trên robot thật trước khi bật: StopMotion có xoá hàng đợi MoveL thật không, ý nghĩa của `GetRobotMotionDone` khi còn lệnh trong hàng đợi, robot làm gì khi hàng đợi cạn giữa nét, độ bo góc và tốc độ thật, độ trễ dừng, độ phẳng giấy với lần nhấc bút thấp.
