# VHRS Robot Agent

Tiến trình Python trên **máy trạm cạnh robot** (không chạy trong BE). Điều khiển FAIRINO FR3 (hoặc mock / mô phỏng), đọc lực gripper, ghi nhật ký, đẩy tiến độ lên BE qua API `/technician/*` có sẵn,
và phục vụ **trình theo dõi từ xa** để Technical Staff xem và dừng job mà không đứng cạnh robot. Hướng dẫn đầy đủ: `../BE/docs/ROBOT_INTEGRATION.md`.

> Dừng bằng phần mềm không thay nút E-stop vật lý. Tác giả code chưa bao giờ chạy chế độ REAL; chỉ người vận hành chạy, tại chỗ.
> Tới 2026-11-28: robot thật đã chạy MỘT PHẦN ngày 2026-10-25 do người vận hành (chạy thử nhấc bút 45/45 nét trong 489 s, viết có mực 2 nét đầu; xem changelog cùng ngày); **chưa có lần viết trọn trang nào**, và code sau 2026-10-26 (gói ký, nút REAL, giao robot cố định, các sửa an toàn của đợt audit 2026-11-27) chưa chạy trên robot.
> Từ đợt audit 2026-11-27, REAL còn cần `station_limits` (`z_floor_mm`, `max_press_mm`) trong `agent.json` và ít nhất 4 điểm dò (`agent.example.json`, `calibration.example.json`); điểm dò quay ngược chiều bị từ chối (`PROBE_ORDER_MIRRORED`).
>
> Từ 2026-11-29: toạ độ của mỗi loại giấy được đo một lần trên mỗi robot và lưu lại (trang máy trạm, nút "Toạ độ giấy"); job của đơn dùng loại giấy đó lấy lại ở bước Hiệu chuẩn (tab "Toạ độ đã lưu"). REAL từ chối khi các góc đã đo không khớp khổ giấy của job (`SHEET_SIZE_MISMATCH`). Cách làm: `WORKSTATION_TROUBLESHOOTING.md` mục 4.6.
>
> Từ đợt đối chiếu 2026-11-28: (1) robot thật chỉ viết gói job **có chữ ký** (bất kể `require_signed_packages`) và chỉ khi máy chủ đã tự kiểm quỹ đạo đạt, nên `calibration.json` gửi lên phải có khối `frame_transform`; (2) kết quả lần chạy chưa gửi được về máy chủ nằm ở `runs/pending_closes.json` và tự gửi lại khi có mạng, **đừng xoá file này**; (3) mỗi lần chạy viết một bản: đơn nhiều bản thì đặt giấy mới, bấm "Đặt lại tiến độ" rồi chạy lại, máy chủ đếm đủ số bản mới cho "Viết xong"; (4) thao tác gắn bút ở góc giấy bằng robot thật cũng cần `station_limits` và 4 điểm dò.
>
> **D03 = 1a (chủ dự án, 2026-11-28): robot thật chỉ được bật và cho chạy từ chính máy trạm.** File mẫu để `host: 127.0.0.1`. Kể cả khi mở agent ra LAN (`host: 0.0.0.0`), bật REAL, chạy thử / viết / căn điểm ở REAL, "Tiếp tục" và "đã thay giấy" của lần chạy REAL chỉ nhận từ chính máy này (`403 REAL_ONLY_AT_WORKSTATION`), và mã AUTHORIZE không hiện cho máy khác. Qua máy chủ, lệnh REAL chỉ được nhận từ app desktop đã khởi động agent; agent chạy tay bằng khoá của Manager thì thao tác REAL trên trang của agent mở tại máy trạm. Manager xem và dừng robot qua web. "Tiếp tục" chỉ dành cho kỹ thuật viên.

## Môi trường mô phỏng 3D (PyBullet), không cần trình biên dịch C++

PyBullet không có gói dựng sẵn cho Python 3.11 trên Windows, nên dùng bản dựng sẵn của conda-forge qua micromamba (một file exe, không cần quyền admin):

```bash
python scripts/setup_sim_env.py       # tạo robot_agent/.simenv (Python 3.11 + PyBullet), tải mô hình FR3 và JavaScript của trình xem
.simenv/python.exe -m vhrs_agent.cli demo        # robot FR3 3D trong trình duyệt: http://127.0.0.1:8765/
.simenv/python.exe -m pytest -q                  # 73 test (14 test cần PyBullet)
```
Mô hình robot là URDF + STL **của hãng** (`FAIR-INNOVATION/frcobot_ros2`, repo không có file LICENSE nên chỉ dùng nội bộ, không commit): `vendor/fr3/`. Bản mô phỏng này chạy động học của hãng (cánh tay có khớp, giới hạn khớp, nhánh nghiệm, điểm kỳ dị, va chạm bàn), **không phải controller thật**.

## Chạy đúng kiến trúc: gọi RA BE (khuyến nghị, đường chính)

Máy trạm không cần mở cổng nào. **Cách chính: đăng nhập technical staff** (`VHRS_TECH_EMAIL`, `VHRS_TECH_PASSWORD`; thêm `"robot_id"` vào `agent.json` nếu phụ trách nhiều robot): agent tự xin khoá phiên ~4 giờ, tự gia hạn êm, bị từ chối `ROBOT_IN_USE` nếu robot đang do app khác điều khiển, và trả khoá khi thoát. Cách phụ: Manager cấp khoá cố định (`POST /manager/robots/{id}/agent-key`, hiện một lần) rồi đặt `VHRS_AGENT_KEY`. `agent.json` cần `backend_url`, `modes`, `run_dir` (và `"lan_server": false` nếu không muốn trang LAN); trang máy trạm chỉ trả lời khi mở bằng `localhost` hoặc địa chỉ IP, muốn mở bằng tên máy (ví dụ `robot-pc.local`) thì thêm tên đó vào `"allowed_hosts"` (audit FU-09); khoá đặt bằng biến môi trường, không ghi vào file:
```powershell
$env:VHRS_AGENT_KEY = "vhrs_ak_..."
.simenv\python.exe -m vhrs_agent.cli serve --config agent.json      # in "Backend link ON"
```
Từ đó app kỹ thuật viên điều khiển qua BE: `POST /technician/robot-commands` (LOAD, PREFLIGHT, DRY_RUN, RUN, PAUSE, RESUME, STOP, PAPER_CHANGED, IDENTIFY), xem sống ở `GET /technician/robots/{id}/live` và trang 3D `/viewer/robot.html`. Mất kết nối BE khi đang viết: viết nốt nét, nhấc bút, tạm dừng, cảnh báo cam, **không tự tiếp tục** (`link_loss_grace_s`, mặc định 6 giây). Cổng chạy THẬT tại chỗ (`real-enable`) giữ nguyên. Quy trình đầy đủ và các lệnh test: `BE/docs/ROBOT_REAL_TEST_RUNBOOK.md`; API: `BE/docs/FE_API_GUIDE.md` mục 7g. Lệnh hết hạn không bao giờ chạy trễ.

## Chạy như dịch vụ trên mạng nội bộ: màn làm việc của kỹ thuật viên (người khác dùng bằng trình duyệt, không cần chạy code)

```bash
copy agent.example.json agent.json          # sửa backend_url, modes, ...
.simenv\python.exe -m vhrs_agent.cli serve --config agent.json     # nghe theo `host` trong agent.json (file mẫu: 127.0.0.1, chỉ máy này; đặt 0.0.0.0 để máy khác trong LAN mở trang xem / mô phỏng)
.simenv\python.exe -m vhrs_agent.cli serve --config agent.json --host 127.0.0.1 --screen --stop-on-stdin-eof --parent-pid <pid app>   # cách app desktop chạy agent: mở màn máy trạm dù lan_server false; dòng STOP trên stdin, stdin đóng, hoặc tiến trình app kết thúc = dừng an toàn, trả robot, thoát
```
Mở `http://<IP máy trạm>:8765/`: đăng nhập bằng **tài khoản hệ thống** (Technical Staff điều khiển; Manager xem và dừng), làm cả job theo 12 bước (tải gói, chọn robot, chuẩn bị, hiệu chuẩn, nạp, kiểm tra trước, mô phỏng, chạy thử, Bật REAL, viết, xong, ảnh và QC), xem robot 3D, cảnh báo, nút Tạm dừng/Tiếp tục/DỪNG. Mọi nút là một lệnh gọi API (xem `BE/docs/FE_API_GUIDE.md` mục 7g), nên FE hoặc công cụ khác dùng được y như vậy.
- **Mở cổng cho máy khác trong LAN** (PowerShell, quyền admin, một lần): `New-NetFirewallRule -DisplayName "VHRS Robot Agent" -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow -Profile Private`. Không mở ra Internet.
- **HTTPS**: đặt `tls_certfile`/`tls_keyfile` (hoặc đặt sau Caddy/nginx). Không có TLS thì mật khẩu đăng nhập đi trong mạng LAN dạng chữ thường: chỉ dùng trong mạng tin cậy.
- **Tự khởi động**: Task Scheduler "At startup" chạy lệnh `serve` ở thư mục `robot_agent` (hoặc NSSM làm dịch vụ Windows). Máy trạm cần tới được `backend_url` (Render) để đăng nhập và tải job.
- **Chỉ mô phỏng** (không nối robot): chạy ở bất kỳ máy nào với `modes: ["mock","sim"]`; nhiều người cùng xem một bản 3D.
- **Chạy robot THẬT qua API cần cả ba**: (1) `"real"` nằm trong `modes` của máy trạm nối robot; (2) **bật REAL cho đúng job tại máy trạm**: nút "Bật REAL" trên màn desktop (`POST /api/jobs/{id}/real-enable`, người đã nạp job, không gõ YES: chủ dự án chọn 2026-11-26; nút **kiểm tra kết nối robot thật trước**, chỉ đọc, robot không phản hồi thì `502 ROBOT_UNREACHABLE` và REAL không bật) hoặc `.simenv\python.exe -m vhrs_agent.cli real-enable --config agent.json --job N --minutes 30`; file hết hạn, chỉ cho đúng job đó, tắt bằng `DELETE /api/real-enable`; (3) người gọi gửi mã xác nhận gắn với kế hoạch và job đã qua chạy thử pen-up. Một lệnh từ xa (qua BE) không thể tự bật robot thật.
- **Màn desktop là nơi làm việc duy nhất của kỹ thuật viên** (2026-11-26): nó gọi BE `/technician/*` qua proxy `/api/technician/...` của agent; đặt lại tiến độ `POST /api/jobs/{id}/reset-progress {"confirm":"NEW_SHEET"}`; xem `../BE/docs/FE_TECH_WORKSPACE_HANDOFF.md` mục 2.
  Mã nguồn: `vhrs_agent/static/index.html` + `static/assets/app.js`, `app.css` (HTML/JS thuần, không build; 3D vẫn là `twin.js` + `static/vendor`). Trang có: dải "Robot của tôi", job theo nhóm, 12 bước của job (mở/gập, lý do bước bị khoá), đo P0–P2 bằng robot (`/api/robot/identify`) hoặc file `calibration.json`, Bật/Tắt REAL, Về điểm chờ, Viết lại từ đầu, nhật ký, sự cố, ảnh + QC, và thanh Tạm dừng/Tiếp tục/DỪNG luôn ở đáy màn. Đặt `"robot_id"` trong `agent.json` để trang biết robot của máy này trước khi nạp job.
  Kiểm giao diện: `TECH_BROWSER_PATH=<Chrome/Edge> node scripts/check_workspace_browser.mjs` (mọi API giả lập; `WS_SHOTS=<thư mục>` lưu ảnh chụp).

Started by the desktop app, the agent also gets `VHRS_SCREEN_CODE` (random, 64 hex): `POST /api/screen-login {"code": ...}`
signs the desktop app in to the agent's local API as `VHRS_TECH_EMAIL` without a second login (401 `SCREEN_CODE_INVALID` otherwise, and always
when the agent was not started with a code). The app uses it for its REAL button; `real-enable` also accepts a job
loaded through the backend link (LOAD sent from the app) when the caller is that same technician (`link_owner`).

## Chạy thử không cần robot

```bash
cd robot_agent
../BE/.venv/Scripts/python.exe -m vhrs_agent.cli demo          # mở http://127.0.0.1:8765/ để xem bút viết
../BE/.venv/Scripts/python.exe -m pytest -q                     # 59 test
../BE/.venv/Scripts/python.exe -m vhrs_agent.cli demo --scenario overforce   # diễn tập cảnh báo cam (bút ép quá mạnh)
../BE/.venv/Scripts/python.exe -m vhrs_agent.cli demo --scenario runaway     # diễn tập cảnh báo ĐỎ (robot giả lờ lệnh dừng)
```
`demo` viết "Xin chào Việt Nam" trên robot **mô phỏng** (chạy khô pen-up trước, rồi viết), số liệu hiệu chuẩn trong demo là dữ liệu thử, không phải số đo thật.

## Cài SDK Fairino (chỉ cần cho REAL)

```bash
python scripts/fetch_fairino_sdk.py      # tải commit 55bcce6 của SDK chính thức vào vendor/ (git-ignored)
```
Robot của xưởng: FR3 V6.0, controller V3.8.25-QX. Tương thích với SDK ghim **chưa xác minh**: chạy `connect()` chỉ-đọc và kiểm tra phiên bản trước tiên.

## Lệnh

| Lệnh | Việc |
|---|---|
| `cli demo` | mô phỏng + trình theo dõi |
| `cli run --backend URL --job N --mode mock\|sim [--dry-run] [--resume-from K] [--confirm-unknown]` | chạy job từ BE (cần `VHRS_TOKEN` trong môi trường). `--mode real` chưa được nối vào CLI: dành cho phiên có người vận hành, xem hướng dẫn mục 8 |
| `cli authorize --job N --config file.json` | in mã xác nhận REAL cho đúng job + kế hoạch |

Trình theo dõi chỉ nghe `127.0.0.1`; muốn xem từ máy khác phải đặt `--host` **và** `--token` (nút điều khiển cần header `X-Viewer-Token`).

## Cấu trúc

`kinematics.py` (động học FR3 từ URDF của hãng bằng PyBullet) + `sim_pybullet.py` (robot SIM có khớp, cung cấp góc khớp cho bản 3D), `port.py` (giao diện), `sim.py` (MOCK/SIM), `fairino_robot.py` (REAL, READY_FOR_HARDWARE_VALIDATION), `gripper.py` (giao thức + an toàn), `runner.py` (preflight, chạy khô, viết, dừng, khôi phục),
`ops.py` (báo lần chạy, cảnh báo, heartbeat lên BE; câu chữ dự phòng khi mất mạng), `bridge.py` (API BE), `viewer.py` + `static/` (theo dõi), `cli.py`.

## Cảm biến lực Hall của gripper (2026-12-09)

Firmware ESP32 ở `firmware/gripper_hall/` gửi số đo thô qua USB; agent đổi ra lực bằng hồ sơ hiệu chuẩn đo tại máy trạm (`gripper_calibration.json`) và giám sát trên một luồng riêng (`vhrs_agent/force_watch.py`). Nạp firmware, cấu hình `agent.json`, hiệu chuẩn, mã lỗi và checklist phần cứng: `GRIPPER_HALL_INSTALL.md`. Kiến trúc và chính sách an toàn: `../BE/docs/FORCE_MONITORING.md`. Xem giao diện khi chưa có phần cứng: `"gripper_port": "sim:normal"` (dữ liệu MÔ PHỎNG, robot thật từ chối). Đo độ trễ phần mềm: `.simenv/python.exe scripts/bench_force_latency.py`.
