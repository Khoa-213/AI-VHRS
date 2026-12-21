# Giám sát lực đầu bút bằng cảm biến Hall + ESP32

Bản 2026-12-09. Hướng dẫn tại máy trạm (nạp firmware, hiệu chuẩn, mã lỗi, checklist phần cứng): `robot_agent/GRIPPER_HALL_INSTALL.md`.

**Tình trạng thật:** firmware, agent, BE và DesktopApp đã viết và kiểm thử bằng thiết bị giả lập và robot phần mềm. **Chưa có gì chạy trên ESP32 thật, cảm biến thật hay robot thật**, và **chưa có hồ sơ hiệu chuẩn** vì nhóm chưa có thiết bị đo lực tham chiếu. Cho tới khi có, hệ thống chỉ hiện tín hiệu thô và từ chối viết có cảm biến.

Hệ thống này là **giám sát lực và yêu cầu dừng bằng phần mềm**. Nó không phải closed-loop force control, không phải thiết bị an toàn được chứng nhận, và không thay nút E-Stop vật lý.

## 1. Kiến trúc

```
KY-035 (49E) → ADS1115 → ESP32 ──USB serial──► Robot Agent (máy trạm) ──StopMotion──► FAIRINO FR3
   firmware: chỉ gửi số đo thô          │  đổi tín hiệu → lực (hồ sơ hiệu chuẩn)
                                        │  luồng giám sát riêng, dừng tại chỗ
                                        ├──► DesktopApp (HTTP localhost, 300 ms/lần): thẻ lực + biểu đồ
                                        ├──► runs/…/force-<run>.csv (mọi mẫu, khi bật)
                                        └──► Backend: cảnh báo, sự kiện job, tổng kết lần chạy, hồ sơ hiệu chuẩn
```

Quyết định của chủ dự án 2026-12-09: lực được tính **trên Robot Agent**, không trên ESP32. ESP32 không giữ bảng hiệu chuẩn, nên đổi bảng không cần nạp lại firmware, và mỗi lần chạy ghi được nó dùng bảng nào.

### So sánh phương án kết nối

| Phương án | Độ trễ | Ổn định | Chạy khi mất mạng | Độ phức tạp | Phù hợp |
|---|---|---|---|---|---|
| **A. USB serial → agent (đã chọn)** | thấp nhất, không phụ thuộc Wi-Fi | cao nếu cáp được kẹp tốt; hỏng thì thấy ngay (mất khung) | có | thấp | cao: đúng sơ đồ đã hàn, agent đã có `gripper_port` |
| B. WebSocket LAN → agent | thêm jitter Wi-Fi, reconnect chậm | phụ thuộc sóng cạnh động cơ robot | có (LAN) | trung bình (Wi-Fi, xác thực) | thấp: thêm điểm hỏng, không thêm lợi ích cho một robot |
| C. MQTT | như B + broker | thêm broker là thêm một thứ có thể chết | cần broker cục bộ | cao | chỉ đáng khi có nhiều robot và cần quản lý đội thiết bị |
| D. ESP32 → Backend → agent | hàng trăm ms, phụ thuộc Internet | thấp nhất | **không** | cao | **loại**: tình huống nguy hiểm phải đi vòng qua cloud |
| E. Hybrid | như A cho vòng an toàn | như A | có | như A | đây chính là thiết kế hiện tại: A cho vòng giám sát, HTTP/cloud cho hiển thị và lưu vết |

Dây USB chạy dọc tay robot là rủi ro chính của A (mỏi cáp, lỏng giắc). Nó được xử lý bằng fail-closed: mất khung quá 100 ms là dừng. Wi-Fi bỏ được dây nhưng đổi lấy mất gói không kiểm soát được; chưa có lý do để đổi.

## 2. Giao thức ESP32 → agent (protocol 2)

ASCII, một khung một dòng, `cs` = XOR các ký tự giữa `$` và `*` (2 chữ số hex). Chọn ASCII thay vì binary: 100 Hz × ~40 byte = 4 kB/s, vừa 115200 baud, và đọc được bằng Serial Monitor.

| Khung | Nội dung |
|---|---|
| `$H,<proto>,<device_id>,<fw>,<rate_hz>,<boot_id>*cs` | lúc khởi động, mỗi giây, và khi nhận `?`. `boot_id` đổi mỗi lần ESP32 restart |
| `$R,<seq>,<t_ms>,<a0>,<a1>,<flags>*cs` | một mẫu: a0 = Hall, a1 = nguồn (đơn vị 125 µV). flags: 1 không đọc được ADC, 2 a0 sát trần/sàn, 4 nguồn sai, 8 vòng lặp trễ |
| `$E,<NAME>,<arg>*cs` | BOOT, ADC_FAIL, ADC_OK, RATE, BAD_CMD |

Agent (`SerialGripper`) từ chối: khung trước khi thiết bị xưng danh; thiết bị khác `gripper_device_id`; firmware khác giao thức; `seq` không mới hơn (trùng, sai thứ tự); dòng sai checksum. Sau khi kết nối lại hoặc ESP32 restart, mẫu cũ bị bỏ, không phát lại. Một loạt khung nằm trong bộ đệm rồi được đọc một lượt bị nhận ra bằng đồng hồ của thiết bị (`t_ms`) và tính là dữ liệu cũ.

Lọc: firmware **không lọc**. Luật dừng dùng mẫu thô mới nhất. Hai luật tồn tại để tránh báo giả (mất tiếp xúc, lực cao) chờ 60 ms theo SRS 3.6. Không có trung bình trượt nào nằm giữa cảm biến và luật `f_hard`.

## 3. Từ tín hiệu Hall ra lực

Cảm biến Hall đo từ trường, không đo lực. Đầu ra 49E tỉ lệ với nguồn, nên đại lượng được hiệu chuẩn là **tỉ lệ a0/a1** ("signal"), không phải a0.

Phương pháp: **bảng tra tuyến tính từng đoạn**, đo trực tiếp với lực tham chiếu (`CalibrationProfile`, `build_profile`). Lý do không dùng Hooke `F = k·Δx` làm phép đo: nó cần biết quan hệ từ trường – khoảng cách của nam châm (phi tuyến), độ cứng lò xo, preload và ma sát; mỗi thứ là một nguồn sai số riêng. Bảng đo trực tiếp gộp tất cả vào một phép đo kiểm chứng được. Không dùng hồi quy đa thức hay học máy: không có lợi ích nào so với bảng mà khó kiểm tra hơn.

- Trong dải đã đo: nội suy tuyến tính. Ngoài dải: **không ngoại suy**. Vượt mức lực lớn nhất đã đo → `SENSOR_SATURATED`, xử lý như quá lực. Lệch khỏi điểm nghỉ quá độ nhiễu đã đo → `SENSOR_INVALID`.
- Không có hồ sơ, hoặc hồ sơ của thiết bị khác → `CALIBRATION_REQUIRED` / `CALIBRATION_INVALID`; lực là "không xác định", không bao giờ là 0.
- Hồ sơ chỉ lưu được khi: có điểm nghỉ (≥ 10 mẫu), ≥ 3 mức lực, mỗi mức ≥ 2 lần, ≥ 1 điểm kiểm tra độc lập, lực đơn điệu, sai số điểm kiểm tra ≤ 0,05 N (cùng ngưỡng "hiệu chuẩn lại" của tài liệu gripper). Kết quả ghi kèm: MAE, sai số lớn nhất, độ lặp lại, hysteresis (ấn so với nhả), dải hợp lệ.
- Mỗi hồ sơ có `version` (băm của bảng). Lần chạy ghi `summary.gripper.calibration_version`. BE lưu lịch sử trong `gripper_calibrations` (migration 0045), mỗi robot tối đa một hồ sơ đang dùng.

Những gì bảng **không** bù: nhiệt độ cảm biến, từ trường ngoài (động cơ robot), tư thế gripper khác lúc hiệu chuẩn (trọng lực), gia tốc. Hiệu chuẩn phải làm ở tư thế viết; ảnh hưởng của động cơ phải được kiểm tra trên phần cứng (checklist).

Mô hình lò xo `F = k·Δx` vẫn được dùng ở chỗ khác: lập kế hoạch độ sâu viết (`motion/plan.py`) và `SimGripper` của chế độ SIM. Đó là **mô hình**, có nhãn SIMULATED, không phải số đo.

### Chế độ chỉ ngưỡng dừng (2026-12-09, chủ dự án quyết định)

Gripper hiện tại có lò xo nén sẵn: dưới lực nén sẵn con trượt không lún, tín hiệu Hall không đổi, nên chưa đo được bảng Hall → N cho vùng viết. Khi **không có hồ sơ hiệu chuẩn hợp lệ** nhưng có `gripper_threshold.json` của đúng thiết bị (`gripper.StopThreshold`: điểm nghỉ ± dải nghỉ, ngưỡng cảnh báo, ngưỡng dừng, đều là tín hiệu a0/a1 đo trên gripper này), agent chạy ở chế độ `THRESHOLD`:

- Mẫu mang cờ `FLAG_THRESHOLD` (32); `force_known` là false, không có Newton nào được hiện, ghi hay lấy trung bình.
- Quá ngưỡng dừng hoặc cảm biến kịch trần → `FLAG_OVERFORCE` → dừng phần mềm `OVER_FORCE`. Quá ngưỡng cảnh báo → `FLAG_HIGH` (64) → cảnh báo `FORCE_HIGH`, viết tiếp. Tín hiệu lệch về phía "nhả" quá dải nghỉ → `FLAG_INVALID` → `SENSOR_LOST`.
- Hai luật cần Newton (mất tiếp xúc, lực cao hơn vùng viết) không chạy. Fail-safe (mất dữ liệu, khung lỗi, nguồn) giữ nguyên.
- Preflight: lúc nhấc bút tín hiệu phải nằm trong dải nghỉ, nếu không `GRIPPER_ZERO_DRIFT`.
- Tóm tắt lượt viết: `force_data = THRESHOLD_ONLY`, `gripper.mode`, `gripper.threshold`, `threshold_counts`.
- Kênh trực tiếp: `hello.mode = "THRESHOLD"`; BE trả `calibration = THRESHOLD_ONLY`, `force_n` luôn null, `state` là `THRESHOLD_WATCH` / `HIGH_FORCE` (quá ngưỡng cảnh báo) / `CRITICAL_FORCE` (quá ngưỡng dừng), kể cả khi BE đang có một hồ sơ hiệu chuẩn.

File ngưỡng do `robot_agent/scripts/build_gripper_threshold.py` dựng từ số đo; cách đo ở `robot_agent/GRIPPER_HALL_INSTALL.md` mục 5b. Chế độ này không đo lực và không giữ lực viết trong vùng viết.

## 4. Giám sát và phản ứng

Ngưỡng lấy từ loại bút của job (`pen_types`: `f_min_n`, `f_target_n`, `f_max_n`, `f_hard_n`), đã nằm trong production snapshot. Không có bộ ngưỡng thứ hai. Giới hạn cơ khí (`station_limits.max_press_mm`, `max_spring_travel_mm`) và dải hợp lệ của cảm biến (hồ sơ hiệu chuẩn) là các giới hạn riêng, kiểm tra riêng.

| Tình huống | Điều kiện | Hành động | Cảnh báo |
|---|---|---|---|
| Lực vượt `f_hard` | một mẫu thô, không chờ | software stop tại chỗ | `OVER_FORCE` (cam) |
| Tín hiệu vượt dải hiệu chuẩn | một mẫu | software stop | `OVER_FORCE` |
| Mất dữ liệu / dữ liệu cũ | > 100 ms không có mẫu mới | software stop | `SENSOR_LOST` |
| Số đo không hợp lệ, chưa hiệu chuẩn | một mẫu | software stop | `SENSOR_LOST` |
| Mất tiếp xúc khi đang viết | < 0,3·`f_min` quá 60 ms | tạm dừng | `STROKE_LOST` |
| Lực cao hơn vùng viết | > `f_max` quá 60 ms, < `f_hard` | chỉ báo, một lần mỗi nét | `FORCE_HIGH` (vàng, mới) |
| Sau khi dừng vẫn còn lực > `f_hard` | kiểm tra sau lệnh dừng | báo người vận hành | `OVER_FORCE_STILL` (đỏ: bấm E-Stop) |
| Sau khi dừng robot vẫn chuyển động | đọc TCP hai lần | báo người vận hành | `STOP_NOT_EFFECTIVE` (đỏ) |
| Không đọc được trạng thái sau khi dừng | lỗi đọc | báo người vận hành | `LINK_LOST_MOVING` (đỏ) |

Ngữ cảnh chuyển động: luật mất tiếp xúc và lực cao chỉ áp dụng trong nét `write`, sau milimét đầu của nét. Khi nhấc bút, lực gần 0 là bình thường. Trạng thái hiển thị (`classify`): NO_CONTACT, NORMAL, LOW_FORCE, HIGH_FORCE, CRITICAL_FORCE, SENSOR_LOST, SENSOR_STALE, SENSOR_INVALID, SENSOR_SATURATED, CALIBRATION_REQUIRED, CALIBRATION_INVALID, UNKNOWN.

**Luồng giám sát riêng (`ForceWatch`).** Trước đây luật lực chỉ chạy trong callback vị trí của vòng chuyển động: một lời gọi SDK bị treo thì không ai xem lực. Nay một luồng riêng xem mẫu mới nhất mỗi vài mili giây. Hành động duy nhất của nó lên robot là software stop, đi qua kết nối `StopMotion` riêng đã có sẵn trong adapter FAIRINO (không gửi lệnh chuyển động từ luồng thứ hai). Có test với robot phần mềm bị treo trong `execute`.

**Thứ tự:** lệnh dừng đi trước, báo backend đi sau. Trước đây cảnh báo (một lượt gọi mạng) được gửi trước lệnh dừng; đã sửa và có test.

**Software stop không phải E-Stop.** `StopMotion` là lệnh dừng thường của controller. Sau khi gửi, agent **kiểm tra** robot có đứng yên không; không xác nhận được thì báo đỏ và yêu cầu bấm E-Stop vật lý, trạng thái lần chạy là FAULT/UNKNOWN chứ không phải STOPPED. Agent **không nhấc bút** sau khi dừng vì lỗi: một chuyển động thêm khi chưa rõ nguyên nhân có thể làm tệ hơn. (Câu trong danh mục cảnh báo `OVER_FORCE` hiện ghi "robot đã tự dừng và nhấc bút"; phần "nhấc bút" không đúng với code. Chưa sửa vì là dữ liệu có sẵn trên database; cần chủ dự án duyệt câu mới.)

**Tiếp tục job:** không có tự động resume. Sau khi dừng, lần chạy sau phải qua preflight lại (cảm biến có dữ liệu mới, đã hiệu chuẩn, lực lúc nhấc bút trong ±0,05 N) và người vận hành chọn rõ viết lại nét dở hay bỏ qua. Cảm biến kết nối lại hay lực giảm xuống không làm job tự chạy tiếp.

### Fail-safe

| Sự cố | Hệ thống làm gì |
|---|---|
| Rút dây Hall / ADS1115 hỏng | firmware gửi khung cờ 1 → `SENSOR_LOST`, dừng |
| ESP32 mất nguồn, rút USB | không có mẫu > 100 ms → `SENSOR_LOST`, dừng; agent tự thử mở lại cổng mỗi giây |
| ESP32 restart | `boot_id` mới → bỏ mẫu cũ; khoảng trống > 100 ms → dừng |
| Khung hỏng, trùng, sai thứ tự | bỏ, đếm (`stats`) |
| Sai thiết bị trên cổng | `WRONG_DEVICE`, không có mẫu → REAL từ chối |
| Đổi hồ sơ hiệu chuẩn giữa job | agent từ chối lưu hồ sơ khi đang chạy (`AGENT_BUSY`) |
| Backend / Internet mất | giám sát và dừng tại chỗ không đổi; cảnh báo hiện từ bản sao cục bộ; kết quả lần chạy chờ gửi lại (cơ chế có sẵn) |
| Luồng giám sát lỗi nội bộ | tự báo `SENSOR_LOST` và dừng |
| Agent crash, máy trạm treo | **phần mềm không còn dừng được robot.** Chỉ còn E-Stop vật lý và chức năng an toàn của controller. Đây là rủi ro còn lại, xem mục 8 |
| Bật REAL khi cảm biến chưa sẵn sàng | preflight từ chối (`GRIPPER_*`) trước khi robot nhúc nhích |

## 5. Dữ liệu

| Luồng | Tần số | Nơi tới |
|---|---|---|
| Thu mẫu | 100 Hz (10–200 Hz, lệnh `r`) | ESP32 → agent |
| Giám sát an toàn | mỗi mẫu, xem lại mỗi ~5–16 ms | trong agent |
| Giao diện máy trạm | 300 ms/lần, kèm các mẫu mới | `GET /api/gripper` của agent → DesktopApp |
| Trình xem từ xa | 10 Hz | snapshot (`force_n`, `force_state`) |
| Backend | sự kiện khi xảy ra + một tổng kết mỗi lần chạy | `/technician/alerts`, `/jobs/{id}/events`, `PATCH /runs/{id}` |
| Nghiên cứu | mọi mẫu, khi `record_force: true` | `runs/job<id>/force-<run>.csv`, tối đa 50 MB |

Không gửi mẫu tần số cao lên cloud.

Tổng kết lần chạy (`robot_runs.summary`): `f_mean`, `f_max`, `f_min`, `f_std`, `f_median`, `rms_err_pct`, `in_band_pct`, `samples`, `out_of_band_s`, `invalid_samples`, `coverage_pct`, `over_force_count`, `force_high_count`, `contact_lost_count`, `sensor_lost_count`, `dropped_frames`, `stop_request_s`, cùng `force_data` (`OK` / `INSUFFICIENT_DATA` / `NO_SENSOR` / `NOT_WRITING`), `force_source` (`ESP32_SERIAL` / `SIMULATED`), `gripper` (device_id, firmware, calibration_version, stats) và `force_limits`. Không có mẫu hợp lệ thì không có số, không ghi 0. Sự kiện job `FORCE_SUMMARY` giữ nguyên 5 khoá cũ (NFR-05) để backend bản cũ vẫn nhận.

Cột của file CSV: `t_unix, t_rx, seq, t_ms, a0, a1, raw_flags, signal, force_n, flags, state, phase, stroke, job_id, run_id, mode, device_id, calibration_version, f_target_n, f_min_n, f_max_n, f_hard_n`. `t_ms` là đồng hồ ESP32, `t_rx` là đồng hồ máy trạm: hai cột này cho phép căn thời gian và ước lượng trôi đồng hồ. Vị trí TCP nằm trong nhật ký lần chạy (`run-*.jsonl`), ghép theo thời gian.

## 6. API

Agent (localhost, cần đăng nhập; hiệu chuẩn chỉ tại máy trạm):

- `GET /api/gripper[?after_seq=N]`: trạng thái, thiết bị, hồ sơ, giới hạn của job đang chạy, và `series` `[t_unix, seq, signal, force_n|null, flags]`.
- `POST /api/gripper/calibration/start` · `/rest` · `/level` `{force_n, direction, check}` · `DELETE /level/{i}` · `POST /save` `{reference}` · `DELETE /api/gripper/calibration` · `POST /api/gripper/calibration/sync`.

Backend (migration 0045):

- `POST /technician/robots/{id}/gripper-calibrations` `{profile}` → 201, hoặc 200 khi cùng `version`. 422 `INVALID_GRIPPER_CALIBRATION`.
- `GET /technician/robots/{id}/gripper-calibrations`, `GET /manager/robots/{id}/gripper-calibrations` (rỗng = chưa hiệu chuẩn).
- `POST /manager/gripper-calibrations/{id}/retire` `{reason}`.
- Mã cảnh báo mới `FORCE_HIGH` (mức 2, không khuyên E-Stop, không e-mail).

### Kênh trực tiếp qua BE (WebSocket, thêm 2026-12-09)

Quyết định của chủ dự án: **agent chuyển tiếp lên BE**; ESP32 vẫn chỉ nối USB, không có Wi-Fi.

```
ESP32 ─USB─► Robot Agent ─WebSocket (wss)─► BE ─WebSocket / GET─► Manager, kỹ thuật viên, API khác
             luật dừng ở đây                đổi tín hiệu → Newton, chỉ để hiển thị
```

- Agent (`vhrs_agent/force_relay.py`) gửi **tín hiệu thô** `a0/a1`, mặc định 20 mẫu/giây (`force_relay_hz`), kèm pha chuyển động và ngưỡng của bút đang viết. Bật/tắt bằng `force_relay` trong `agent.json` (mặc định bật; cần `robot_id` và liên kết máy chủ).
- BE (`services/force_live.py`, `domain/force_convert.py`) đổi ra Newton bằng **hồ sơ hiệu chuẩn đang dùng của robot** trong `gripper_calibrations`, cùng công thức nội suy tuyến tính từng đoạn với agent: `F = F_i + (s − s_i)/(s_{i+1} − s_i) × (F_{i+1} − F_i)`.
- `force_n` là **null** (không bao giờ 0) khi: robot chưa có hồ sơ (`CALIBRATION_REQUIRED`); máy trạm đang đổi bằng hồ sơ khác hồ sơ trên BE (`CALIBRATION_MISMATCH`, bấm đồng bộ lại ở máy trạm); nguồn là cảm biến mô phỏng (`SIMULATED`); tín hiệu ngoài dải (`SENSOR_SATURATED`, `SENSOR_INVALID`).
- Chỉ giữ trong bộ nhớ (~60 giây mỗi robot, một tiến trình `--workers 1`), không ghi mẫu vào database. BE khởi động lại thì agent tự nối lại sau 5 giây; mẫu đo trong lúc mất kết nối bị bỏ, không phát lại.
- **Đường này không tham gia luật dừng.** Mất mạng, BE chết hay bị từ chối thì robot và giám sát tại máy trạm không đổi gì; thẻ cảm biến trên DesktopApp có trường `relay` cho biết tình trạng.

WebSocket không gửi được header `Authorization` từ trình duyệt và token trong URL sẽ nằm trong log, nên **tin nhắn đầu tiên của mọi socket** là `{"type": "auth", "token": "..."}`.

| Đường | Ai | Giao thức |
|---|---|---|
| `WS /api/v1/technician/robots/{id}/force/ingest` | Robot Agent của đúng robot đó (khoá agent `vhrs_ak_…`) | gửi `auth` → `hello {device_id, firmware, calibration_version, simulated, rate_hz}` → nhận `ready {calibration}` → gửi `samples {items: [[t_unix, seq, signal\|null, flags, phase]], limits}` |
| `WS /api/v1/manager/robots/{id}/force/stream` | Manager | gửi `auth` → nhận `snapshot {…trạng thái, series}` → `samples {items: [[t_unix, seq, signal, force_n\|null, state, phase]]}` và `status` (mỗi 2 giây khi không có mẫu mới) |
| `WS /api/v1/technician/robots/{id}/force/stream` | kỹ thuật viên của robot | như trên |
| `GET /api/v1/manager/robots/{id}/force[?series=true]`, `GET /api/v1/technician/robots/{id}/force` | API khác, hoặc màn hình không cần luồng | cùng nội dung với `snapshot` |

Mã đóng: 4401 chưa xác thực, 4403 không có quyền với robot này, 4400 tin nhắn sai, 4409 agent khác vừa nối thay. `state` của một mẫu: `NORMAL`, `LOW_FORCE`, `HIGH_FORCE`, `CRITICAL_FORCE`, `NO_CONTACT`, `MEASURED` (có lực nhưng không có job nên không có ngưỡng), hoặc một trong các lý do không có lực ở trên; trạng thái chung thêm `OFFLINE` (agent chưa nối) và `SENSOR_STALE` (không có mẫu quá 2 giây).

Ví dụ phía trình duyệt:

```js
const ws = new WebSocket(`wss://<host>/api/v1/manager/robots/${id}/force/stream`);
ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token: accessToken }));
ws.onmessage = (e) => { const m = JSON.parse(e.data); /* snapshot | samples | status | error */ };
```

Kiểm thử: `tests/test_api_force_live.py` 7 test (đổi lực, ba trường hợp lực null, quyền gửi, quyền xem); agent 2 test cho relay (không phát lại, lỗi mạng không chạm đường cảm biến); một kết nối WebSocket thật từ thư viện của agent tới BE chạy cục bộ (bị từ chối đúng với khoá sai, mã 4401). **Chưa thử trên Render** (cần deploy; `requirements.txt` thêm `websockets`).

**Màn Manager trên web** (`FE/src/pages/staff/RobotForce.tsx`, trang `/staff/robots`): thẻ "Lực đầu bút trực tiếp" của robot đang chọn, gồm lực hiện tại, mục tiêu, vùng viết, giới hạn dừng, dòng thiết bị + hồ sơ hiệu chuẩn, và biểu đồ một phút gần nhất (đứt nét ở chỗ mất mẫu). Chưa hiệu chuẩn thì hiện tín hiệu thô và lý do, không hiện Newton. Đã xem trên trình duyệt với BE cục bộ và một agent giả: có hồ sơ, không hồ sơ, mất kết nối; giao diện sáng / tối, tiếng Anh / tiếng Việt, màn hẹp 375 px. Chưa xem bằng tiếng Nhật và chưa chạy với agent thật.

## 7. Kết quả kiểm thử (2026-12-09)

| Bộ | Kết quả | Môi trường |
|---|---|---|
| `robot_agent/tests` | 395 đạt, 1 lỗi có từ trước (`test_backfill`: test đọc file không ghi encoding trên Windows) | robot phần mềm, thiết bị giả lập |
| trong đó `test_hall_sensor.py` | 37 đạt | giao thức, hồ sơ, reader, luồng giám sát, SDK treo, thứ tự dừng/báo, tổng kết, API |
| `BE/tests/test_api_gripper_calibration.py` + robot ops, technician, charts, permission matrix | 47 đạt | Postgres cục bộ |
| DesktopApp `force_monitor_test.dart` | 4 đạt; `flutter analyze` sạch | chưa mở giao diện thật để xem |
| Firmware | **chưa biên dịch, chưa nạp** (máy này không có Arduino/PlatformIO) | |

Độ trễ phần mềm, thiết bị giả lập, 200 lần (`scripts/bench_force_latency.py`, `docs/nfr_results/force_latency_sim_2026-12-09.json`):

| Đoạn | trung bình | p95 | p99 | lớn nhất |
|---|---|---|---|---|
| mẫu đầu tiên vượt `f_hard` → gọi lệnh dừng | 7,7 ms | 15,1 ms | 15,8 ms | 16,0 ms |
| khung cuối cùng → gọi lệnh dừng (mất cảm biến) | 116 ms | 123 ms | 125 ms | 125 ms |

Con số 16 ms là nhịp đồng hồ hệ thống của Windows (15,6 ms), không phải thời gian tính toán. **Đây không phải thời gian robot dừng.** Chưa đo: trễ USB và ADC thật, phản ứng của controller với `StopMotion`, quãng đường phanh. Các số đó chỉ có từ thử nghiệm phần cứng có kiểm soát.

## 8. Rủi ro còn lại

1. Chưa có gì được kiểm chứng trên phần cứng. Mọi kết luận ở mục 7 là mô phỏng.
2. Chưa có thiết bị đo lực tham chiếu → chưa có Newton. Cần cân 0,01–0,1 g hoặc force gauge.
3. Agent hoặc máy trạm chết thì không còn lớp dừng bằng phần mềm. Một lớp bảo vệ phần cứng độc lập (ví dụ giới hạn lực/va chạm của chính controller FAIRINO, cấu hình theo tài liệu hãng) cần được nhóm đánh giá với người có chuyên môn; không tự chỉnh giới hạn an toàn của robot.
4. Nhịp 15,6 ms của Windows giới hạn tốc độ phản ứng của luồng giám sát. Có thể giảm bằng timer độ phân giải cao; chưa làm vì chưa có số đo cho thấy cần.
5. 60 ms (mất tiếp xúc, lực cao) và 100 ms (mất dữ liệu) lấy từ SRS và tài liệu gripper, chưa được kiểm chứng với tốc độ viết thật.
6. Cáp USB dọc tay robot: mỏi cáp gây mất khung → dừng giữa bài viết (an toàn nhưng tốn giấy). Cần kẹp cáp và theo dõi `dropped`/`reconnects`.
7. Từ trường của động cơ robot và nhiệt độ có thể làm lệch tín hiệu; chưa đo.
8. Nét nối "nhấc bút + di chuyển" (G1) có pha `travel` bắt đầu khi bút còn trên giấy, nên không có luật "chạm bất ngờ khi đang di chuyển" cho REAL. Chạy thử nhấc bút vẫn có luật đó.
9. Màn lực trực tiếp của Manager mới chạy với agent giả trên máy phát triển; chưa chạy với máy trạm thật qua Render.

## 9. Closed-loop force control: đánh giá, chưa làm

Hiện tại là **open-loop có giám sát**: lò xo tạo lực, kế hoạch đặt độ nén `f_target / k`, cảm biến chỉ quan sát và dừng.

Điều chỉnh độ sâu theo lực đo được (admittance hoặc PI trên trục pháp tuyến) chưa nên làm vì:

- Chuyển động hiện dùng `MoveL` do controller tự hoạch định; không có kênh sửa quỹ đạo giữa chừng. Cần chuyển sang `ServoCart` chu kỳ ngắn, tức là viết lại lớp thực thi.
- Vòng kín qua USB 100 Hz + Windows (jitter 16 ms) + controller cho băng thông chỉ vài Hz; lò xo đã là bộ điều khiển lực thụ động nhanh hơn thế.
- Một cảm biến chưa hiệu chuẩn, có hysteresis, đọc thấp sai sẽ khiến robot ấn xuống thêm. Cần giới hạn độ sâu độc lập với lực đo (đã có `station_limits`), và kiểm chứng trong mô phỏng trước.

Bước trung gian có giá trị và an toàn hơn: **hiệu chỉnh giữa các nét** (dùng lực trung bình của nét trước để sửa độ nén của nét sau, trong giới hạn `max_press_mm`). Cần dữ liệu thật từ `force-*.csv` trước khi đề xuất chi tiết. Không triển khai khi chưa được chủ dự án duyệt.

## 10. Thí nghiệm cho nghiên cứu

| # | Thí nghiệm | Cần | Chỉ số | Tình trạng |
|---|---|---|---|---|
| E1 | Độ chính xác hiệu chuẩn Hall | cân / force gauge, đồ gá | MAE, RMSE, sai số lớn nhất, độ lặp lại, hysteresis (màn hiệu chuẩn đã tính sẵn) | chờ thiết bị |
| E2 | So sánh bộ lọc (thô, median-3, EMA) | file CSV thô từ E1/E3 | giảm nhiễu, độ trễ, giữ đỉnh | chờ dữ liệu; xử lý offline, không đổi luật dừng |
| E3 | Lực khi viết | robot thật + hồ sơ hiệu chuẩn, `record_force` | lực trung bình, độ lệch chuẩn, % trong dải, tỉ lệ mất tiếp xúc (đã có trong tổng kết lần chạy) | chờ E1 |
| E4 | Phát hiện bất thường và phản ứng dừng | thiết bị giả lập (đã có); bench thật để đo robot | độ trễ phát hiện, độ trễ lệnh dừng, báo giả/bỏ sót | phần mô phỏng: xong (mục 7); phần robot: chưa |
| E5 | USB serial so với WebSocket | hai firmware | trễ trung bình/p95/p99, jitter, mất gói, thời gian hồi phục | chưa làm; chỉ đáng làm nếu cần bỏ dây |

Không số nào ở trên được điền bằng dữ liệu mô phỏng như thể là số đo thật.

## 11. Demo an toàn

1. Thẻ cảm biến trên DesktopApp: thiết bị, firmware, tín hiệu thô đổi khi ấn bút bằng tay.
2. (Khi có cân) hiệu chuẩn trực tiếp, hiện sai số và dải hợp lệ.
3. Biểu đồ lực thời gian thực; rút USB để thấy đứt nét và "Mất kết nối cảm biến".
4. `gripper_port: "sim:overforce"` / `sim:contact_loss` với robot SIM: cảnh báo, yêu cầu dừng, trạng thái lần chạy, không tự chạy lại. Nói rõ đây là dữ liệu MÔ PHỎNG.
5. Lịch sử cảnh báo và tổng kết lực của lần chạy trên trang Manager.
6. Chỉ khi checklist phần cứng đã xong: robot thật viết bình thường có biểu đồ lực.

Không nói: "an toàn tuyệt đối", một con số độ chính xác lực hay thời gian dừng chưa đo, "closed-loop force control", hay gọi bảng hiệu chuẩn/bộ lọc là AI.
