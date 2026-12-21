# Cảm biến lực Hall của gripper: nạp firmware, nối máy trạm, kiểm tra, hiệu chuẩn

Dành cho người đứng tại máy trạm. Sơ đồ đấu dây: `GRIPPER_HALL_WIRING.pdf`. Kiến trúc và chính sách an toàn: `../BE/docs/FORCE_MONITORING.md`.

Phần cứng: KY-035 (Hall 49E) → ADS1115 → ESP32 DevKit V1 → cáp USB tới máy trạm, tất cả 3,3 V.

> Cảm biến này, ESP32 và phần mềm agent **không phải thiết bị an toàn được chứng nhận**. Chúng giám sát và yêu cầu dừng bằng phần mềm. Nút E-Stop vật lý và chức năng an toàn của FAIRINO FR3 vẫn là lớp bảo vệ chính. Không nối ESP32 vào mạch E-Stop, không nối vào giắc I/O cuối tay robot.

## 1. Nạp firmware

Thư mục `firmware/gripper_hall/`. Không cần thư viện ngoài.

**Arduino IDE**

1. Cài "esp32 by Espressif Systems" trong Boards Manager.
2. Mở `firmware/gripper_hall/gripper_hall.ino`.
3. Tools → Board: **ESP32 Dev Module**; Port: cổng COM của ESP32.
4. Upload. Nếu kẹt ở "Connecting...", giữ nút BOOT trên bo cho tới khi bắt đầu ghi.

**PlatformIO** (tuỳ chọn): trong thư mục đó chạy `pio run -t upload`.

Sketch cũ `firmware/gripper_hall_test/` chỉ để thử mạch; agent không đọc được dữ liệu của nó.

## 2. Kiểm tra bằng Serial Monitor (115200 baud)

Đóng agent trước (hai chương trình không mở chung một cổng COM). Phải thấy:

```
$E,BOOT,1*..
$H,2,esp32-A1B2C3,1.0.0,100,123456789*..     ← mỗi giây một lần; ghi lại mã esp32-XXXXXX
$R,0,312,13250,26410,0*..                     ← 100 dòng mỗi giây
```

| Cột của `$R` | Ý nghĩa | Giá trị mong đợi |
|---|---|---|
| a0 (cột 4) | Hall, đơn vị 125 µV | bút nhấc, chưa có nam châm: khoảng 13 000 (1,6–1,7 V) |
| a1 (cột 5) | nguồn 3,3 V | khoảng 26 400; ngoài 24 000–28 800 thì cờ = 4 |
| flags (cột 6) | 0 = tốt | 1 = không đọc được ADS1115; 2 = a0 sát trần/sàn; 4 = nguồn sai; 8 = vòng lặp trễ |

Ấn bút bằng tay: a0 phải đổi **một chiều** và trở về gần giá trị cũ khi nhả. Nén hết hành trình mà cờ 2 bật (firmware từ 1.0.3: a0 lên tới cách a1 không quá 5 950 đơn vị, tức 0,744 V) thì nam châm quá gần hoặc quá mạnh: tăng khe hở trước khi hiệu chuẩn, nhắm a0 khoảng 19 000–19 500 khi nén hết. Lý do: đầu ra của 49E dừng dưới nguồn khoảng 0,72 V (đo trên mạch này ngày 2026-12-09: a1 − a0 = 5 779 khi a1 = 26 225 và 5 775 khi a1 = 26 030; nam châm rời áp sát cũng không lên cao hơn); chạm trần thì lực tăng mà tín hiệu không tăng. Trần đi theo nguồn nên firmware so với a1 của cùng khung, không dùng một con số cố định. Đổi cảm biến thì đo lại khoảng cách này. Ghi lại a0 lúc nhấc và lúc nén hết hành trình.

Lệnh gõ vào Serial Monitor (đặt "Newline"): `?` in lại `$H`; `r50` đổi tần số (10–200 Hz); `i` quét bus I2C; `d` tự kiểm tra ADS1115.

**Mọi dòng đều là `$R,<seq>,<t>,0,0,1`** (a0 = 0, a1 = 0, cờ = 1): ESP32 không nói chuyện được với ADS1115, đây không phải số đo. Đặt Serial Monitor ở "Newline", gõ `i` rồi Enter để quét bus I2C (cũng tự quét khi bấm nút EN):

| Kết quả | Nguyên nhân thường gặp |
|---|---|
| `$E,I2C_FOUND,72` rồi `$E,ADC_OK,0` | mạch tốt; lỗi lúc trước là dây lỏng |
| `$E,I2C_FOUND,73` (hoặc 74, 75) | chân ADDR chưa nối GND (dây W6) |
| `$E,I2C_NONE,0` | ADS1115 không có nguồn (W1, W4), hoặc SDA/SCL đứt, lộn nhau (W9 = D21, W10 = D22) |

**Có số đo nhưng số trông lạ** (firmware từ 1.0.1): gõ `d` rồi Enter để ADS1115 tự kiểm tra. Lệnh chiếm bus khoảng 2 giây nên chỉ dùng trên bàn, không dùng khi robot đang viết; agent không bao giờ gửi lệnh này và bỏ qua các dòng `$D`.

| Dòng | Ý nghĩa | Mạch tốt thì |
|---|---|---|
| `$D,CFG,<ghi>,<đọc lại>` | ghi cấu hình rồi đọc lại | đọc lại = ghi + 32768 (`17379` → `50147`) |
| `$D,THR,<lo>,<hi>` | hai thanh ghi ngưỡng mặc định của chip | `32768,32767` |
| `$D,<kênh>,<pga>,<min>,<max>,<tb>,<chậm>` | 16 mẫu ở 860 SPS (min, max, trung bình) và 1 mẫu ở 8 SPS | xem dưới |

Kênh `A0` = Hall, `A1` = nguồn 3,3 V, `D01` = A0 trừ A1. `pga` 0 = 187,5 µV/đơn vị, 1 = 125 µV/đơn vị, 2 = 62,5 µV/đơn vị. Đổi ra vôn rồi so:

- `A1` phải ra khoảng 3,28 V ở cả hai pga, và hai số vôn trùng nhau.
- `A0` ở hai pga phải trùng nhau; `D01` phải bằng `A0 − A1`.
- `min` và `max` chênh nhau vài đơn vị (nhiễu bình thường), và `chậm` gần bằng `tb`.

Dấu hiệu ADS1115 **thiếu điện** (đã gặp trên mạch thật khi dây VDD của ADS1115 tiếp xúc kém; I2C vẫn trả lời nên `i` không phát hiện được): `A1` chỉ ra khoảng 3,07–3,09 V, 16 mẫu giống hệt nhau (`min` = `max`), các giá trị `$R` nhảy theo bậc khoảng 161 đơn vị và a0 không còn dao động. Số đo lúc đó không tin được: hàn lại dây VDD và GND của ADS1115 rồi chạy `d` lại trước khi đo hay hiệu chuẩn.

## 3. Khai báo trong `agent.json`

```json
"gripper_port": "COM5",
"gripper_device_id": "esp32-A1B2C3",
"gripper_calibration_file": "gripper_calibration.json",
"record_force": false
```

- `gripper_device_id` là mã ở khung `$H`. ESP32 khác cắm vào cổng này sẽ bị từ chối (`WRONG_DEVICE`), nên ESP32 của robot A không thể bị dùng nhầm cho robot B.
- `record_force: true` lưu mọi mẫu của lần viết vào `runs/job<id>/force-<run>.csv` (tối đa 50 MB mỗi lần chạy).
- `force_relay` (mặc định bật) gửi một bản sao tín hiệu lên máy chủ qua WebSocket, `force_relay_hz` mẫu mỗi giây, để Manager xem từ xa. Chỉ để hiển thị; thẻ cảm biến có dòng tình trạng của đường này. Cần `robot_id` trong `agent.json`.
- Cần `pyserial` trong môi trường chạy agent: `.simenv\python.exe -m pip install pyserial`.
- **`unsensed_gripper`**: khi `gripper_port` đã đặt, robot thật dùng cảm biến và cờ này không còn tác dụng. Đổi cờ này là quyết định của chủ dự án, không phải cách chữa lỗi.

Muốn xem giao diện khi chưa có phần cứng: `"gripper_port": "sim:normal"` (thiết bị GIẢ, hiện nhãn MÔ PHỎNG; robot thật từ chối với `GRIPPER_SIMULATED`). Kịch bản: `rest`, `normal`, `ramp_up`, `ramp_down`, `oscillate`, `overforce`, `spike`, `contact_loss`, `noise`, `saturated`, `invalid`, `stale`, `disconnect`, `restart`.

## 4. Xem trên DesktopApp

Trang **Robot** của máy trạm nối robot có thẻ **Cảm biến lực đầu bút**: trạng thái, mã thiết bị, firmware, hồ sơ hiệu chuẩn, tuổi của mẫu gần nhất, lực hiện tại và biểu đồ 30 giây. Khi **chưa hiệu chuẩn**, thẻ hiện *tín hiệu thô* (tỉ lệ Hall / nguồn) và ghi rõ "không phải Newton". Biểu đồ đứt nét ở chỗ mất dữ liệu.

## 5. Hiệu chuẩn Hall → Newton

Cần **một lực tham chiếu**: cân điện tử (độ chia 0,01–0,1 g) hoặc force gauge đặt dưới đầu bút. Chưa có thiết bị thì dừng ở mục 4: hệ thống không cho viết có cảm biến khi chưa hiệu chuẩn (`GRIPPER_UNCALIBRATED`).

Ấn bút lên thiết bị đo **bằng tay hoặc trên đồ gá**. Màn hiệu chuẩn không bao giờ cho robot chuyển động.

1. Trang Robot → thẻ cảm biến → **Hiệu chuẩn**.
2. Bút nhấc, không chạm gì → **lấy điểm nghỉ** (1 giây, lấy luôn độ nhiễu).
3. Với mỗi mức lực (ít nhất 3 mức, phủ từ dưới `f_min` tới trên `f_hard` của loại bút dùng nhiều nhất): giữ lực ổn định, nhập số thiết bị đo đang hiện (cân hiện gam: N = gam × 0,00981), bấm **Ghi (đang ấn xuống)**. Lặp lại khi nhả ra, bấm **Ghi (đang nhả ra)**. Mỗi mức cần ít nhất 2 lần ghi.
4. Ấn một mức lực **khác** các mức trên, bấm **Ghi làm điểm kiểm tra**. Điểm này không dùng để dựng bảng, chỉ để tính sai số.
5. Nhập thiết bị đo đã dùng, bấm **Kiểm tra và lưu**.

Agent **từ chối lưu** khi: thiếu điểm nghỉ, dưới 3 mức, có mức chỉ đo một lần, không có điểm kiểm tra, lực không đơn điệu theo tín hiệu, hoặc điểm kiểm tra lệch quá 0,05 N. Khi lưu được, màn hình báo sai số lớn nhất, độ lặp lại, độ trễ cơ học (ấn so với nhả) và dải lực hợp lệ. Hồ sơ cũ được giữ lại cạnh file mới (`gripper_calibration.<version>.json`).

**Phải hiệu chuẩn lại khi**: đổi cảm biến, nam châm, lò xo, ESP32, vị trí gá; sau va chạm; lực lúc nhấc bút lệch quá 0,05 N (`GRIPPER_ZERO_DRIFT`); tín hiệu lúc nhấc bút lệch khỏi điểm nghỉ quá độ nhiễu đã đo (`GRIPPER_INVALID_READING`).

Bảng chỉ dùng trong dải đã đo. Tín hiệu vượt mức lực lớn nhất đã hiệu chuẩn được coi là quá lực (dừng), không ngoại suy.

## 5b. Chế độ chỉ ngưỡng dừng (khi chưa hiệu chuẩn được ra Newton)

Chủ dự án quyết định 2026-12-09: lò xo của gripper đang bị nén sẵn, nên dưới lực nén sẵn đó con trượt không lún và tín hiệu Hall không đổi. Vùng viết của bút bi nằm trong vùng "mù" này, vì vậy chưa đo được bảng Hall → Newton. Trong lúc chờ sửa cơ khí, agent theo dõi **hai ngưỡng của tín hiệu thô** (a0 / a1), đo trên chính gripper này:

| Tình huống | Agent làm gì |
|---|---|
| tín hiệu vượt **ngưỡng dừng** (hoặc cảm biến kịch trần, cờ 2) | dừng phần mềm ngay, `OVER_FORCE` |
| tín hiệu vượt **ngưỡng cảnh báo** | báo người vận hành một lần (`FORCE_HIGH`), robot viết tiếp |
| mất tín hiệu quá 100 ms, khung lỗi, lỗi nguồn | dừng, `SENSOR_LOST` (như chế độ đo lực) |
| tín hiệu lệch về phía "nhả" quá dải nghỉ | dừng, `SENSOR_LOST`: nam châm hoặc cảm biến đã xê dịch |
| lúc nhấc bút, tín hiệu nằm ngoài dải nghỉ | từ chối bắt đầu viết, `GRIPPER_ZERO_DRIFT` |
| không có file ngưỡng, file hỏng, hoặc file của thiết bị khác | từ chối, `GRIPPER_UNCALIBRATED` |

**Chế độ này không đo lực.** Không có số Newton nào được hiện hay ghi lại; hai luật cần Newton (mất tiếp xúc bút-giấy, lực cao hơn vùng viết) không chạy. Màn hình ghi trạng thái "Đang theo dõi ngưỡng dừng" và tín hiệu thô. Bản tóm tắt lượt viết ghi `force_data: THRESHOLD_ONLY`. Đây vẫn là dừng bằng phần mềm, không thay cho E-Stop.

Có hồ sơ hiệu chuẩn Newton hợp lệ (`gripper_calibration.json`) thì hồ sơ đó được dùng, không phải file ngưỡng.

### Đo ngưỡng

Cần cân điện tử. Ấn bút lên cân **bằng tay hoặc trên đồ gá**, không dùng robot. Nam châm, bo cảm biến và lò xo phải đã cố định.

1. Đọc điểm nghỉ (bút nhấc) **ít nhất 3 lần**, giữa các lần ấn hết hành trình rồi nhả. Dải nghỉ phải gồm cả việc con trượt về lại tốt đến đâu, không chỉ nhiễu điện.
2. Giữ ở mức con trượt **vừa bắt đầu lún**, ghi số cân: đó là ngưỡng cảnh báo.
3. Giữ ở mức **phải dừng**, ghi số cân: đó là ngưỡng dừng. Mức này phải nằm dưới trần của cảm biến (không bật cờ 2) và dưới `f_hard` của bút.
4. Ghi các khung `$R` của từng bước vào một file (mẫu ở đầu `scripts/build_gripper_threshold.py`) rồi chạy:

```
../BE/.venv/Scripts/python.exe scripts/build_gripper_threshold.py hall_threshold_readings.txt           # chỉ kiểm tra
../BE/.venv/Scripts/python.exe scripts/build_gripper_threshold.py hall_threshold_readings.txt --write   # ghi gripper_threshold.json
```

Script từ chối khi: thiếu lần đọc điểm nghỉ, tay giữ chưa yên, có khung lỗi hoặc kịch trần, hoặc ngưỡng cảnh báo cách điểm nghỉ chưa tới 3 lần độ dao động của điểm nghỉ (sẽ báo nhầm). Số gam chỉ được lưu làm bằng chứng; agent không dùng nó để tính.

**Đo lại ngưỡng khi**: đổi hoặc xê dịch nam châm, cảm biến, lò xo, ESP32; sau va chạm; hoặc agent báo `GRIPPER_ZERO_DRIFT` lặp lại.

**Giới hạn cần biết**: dưới lực nén sẵn của lò xo, gripper cứng như không có lò xo, nên lực viết do độ cao Z của robot quyết định và có thể cao hơn vùng viết của bút mà chưa tới ngưỡng cảnh báo. Ngưỡng bắt được việc ấn quá tay, không giữ cho nét viết nhẹ.

## 6. Mã lỗi

| Mã | Nghĩa | Việc cần làm |
|---|---|---|
| `GRIPPER_NO_DATA` | chưa có mẫu, hoặc mẫu cũ hơn 100 ms | kiểm tra cáp USB, cổng COM, đóng Serial Monitor |
| `WRONG_DEVICE` (trong thẻ) | ESP32 trên cổng khác `gripper_device_id` | cắm đúng thiết bị hoặc sửa `agent.json` |
| `UNSUPPORTED` | firmware không phải giao thức 2 | nạp `firmware/gripper_hall` |
| `GRIPPER_UNCALIBRATED` | chưa có hồ sơ, hoặc hồ sơ của thiết bị khác | hiệu chuẩn (mục 5) |
| `GRIPPER_INVALID_READING` | số đo lúc nhấc bút không hợp lệ / ngoài dải | kiểm tra dây, nam châm; hiệu chuẩn lại |
| `GRIPPER_ZERO_DRIFT` | lực lúc nhấc bút lệch quá 0,05 N | hiệu chuẩn lại |
| `GRIPPER_SIMULATED` | `gripper_port` là `sim:...` | đặt cổng COM thật |
| `SENSOR_LOST` (khi đang viết) | mất dữ liệu > 100 ms, số đo không hợp lệ | robot đã được yêu cầu dừng; kiểm tra cáp, chạy lại bước kiểm tra |
| `OVER_FORCE` | lực > `f_hard`, hoặc tín hiệu vượt dải hiệu chuẩn | robot đã được yêu cầu dừng tại chỗ; kiểm tra bút, giấy, độ cao |
| `OVER_FORCE_STILL` (đỏ) | đã dừng mà lực vẫn > `f_hard` | **bấm E-Stop vật lý** |
| `FORCE_HIGH` (vàng) | lực > `f_max` quá 60 ms, chưa tới `f_hard` | theo dõi; robot vẫn viết |
| `STROKE_LOST` | lực < 0,3·`f_min` quá 60 ms khi đang viết | robot tạm dừng; kiểm tra rồi tiếp tục hoặc bỏ nét |

## 7. Việc bắt buộc trước khi cho robot thật viết có cảm biến

Chưa việc nào dưới đây được làm trên phần cứng. Đánh dấu khi xong; ghi số đo vào sổ máy trạm.

- [ ] Mạch hàn (không dùng dupont), cáp USB kẹp dọc tay robot, có độ chùng ở mọi tư thế trong vùng viết.
- [ ] `$H` và `$R` ổn định 10 phút khi robot chạy thử nhấc bút: `stats.dropped` và `stats.reconnects` trên thẻ không tăng. Nếu tăng: cáp/nhiễu, sửa trước.
- [ ] Động cơ robot chạy không làm a0 lúc nhấc bút dao động quá độ nhiễu lúc đứng yên (từ trường ngoài).
- [ ] Hiệu chuẩn đạt (mục 5), có ghi thiết bị tham chiếu.
- [ ] Ấn tay tới trên `f_hard` khi agent đang ở chế độ SIM với cảm biến thật: thẻ chuyển "Vượt giới hạn dừng".
- [ ] Rút cáp USB khi đang xem: thẻ chuyển "Mất kết nối cảm biến" trong dưới nửa giây; cắm lại tự kết nối.
- [ ] Chạy thử nhấc bút (dry run) REAL với cảm biến: không báo chạm giấy.
- [ ] Đo thời gian và quãng đường robot thật dừng sau `StopMotion` ở tốc độ viết (thử có kiểm soát, người giữ E-Stop). Số của phần mềm (≈ 8 ms từ mẫu tới lệnh dừng trong mô phỏng) **không** phải thời gian dừng của robot.
- [ ] Chủ dự án quyết định bỏ `unsensed_gripper` và duyệt lần viết thật đầu tiên có cảm biến.
