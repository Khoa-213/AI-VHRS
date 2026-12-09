# Hiệu chuẩn bằng khối CNC 3 hốc, rồi viết trên robot thật (FAIRINO FR3)

Khối: bản vẽ **MUKCA-3S-01 Rev A**. Chốt kẹo mút: **MUKCA-TOOL-05 Rev E**. Công cụ: `robot_agent/scripts/calibrate_block.py`, bộ giải `robot_agent/vhrs_agent/datum.py` và test `robot_agent/tests/test_datum.py` (17 test, chạy trên dữ liệu giả).

**Trạng thái (2026-12-01):** chưa chạy trên robot thật. Thứ tự góc Euler **đã xác nhận** trên robot thật ngày 2026-12-01 từ một lần đọc chỉ đọc (`inspect_robot.py`): R = Rz·Ry·Rx (trục cố định X-Y-Z). Pose mặt bích ghép với `GetTCPOffset` theo thứ tự này cho đúng `GetActualTCPPose`, lệch 0,0009 mm và 0,0000°; năm thứ tự còn lại lệch 7–94 mm. Pivot vẫn kiểm lại mỗi lần đo. TCP hiện tại là slot 2, dài 179,62 mm (`tcp_offset_mm` trong `agent.json`), không còn là 260,63 mm. Các ngưỡng trong `DatumLimits` là số **tự chọn**, sẽ đặt lại theo số đo ở bước 6. Robot trong bài MUKCa là Franka, nên con số 0,2 mm của bài **không** áp dụng cho FR3.

Mọi lệnh trong script đều **chỉ đọc**: script không gửi lệnh chuyển động, enable, I/O hay cấu hình. Người vận hành tự jog robot (tay dạy, trang web hoặc kéo tay). Các quy tắc an toàn ở `ROBOT_REAL_TEST_RUNBOOK.md` mục 0 vẫn áp dụng nguyên vẹn.

Mọi lệnh chạy trong PowerShell, tại thư mục `robot_agent`.

## 0. Chuẩn bị (một lần)

1. **Đo 3 khoảng cách tâm hốc** bằng thước cặp: đặt bi Ø12,7 vào hai hốc, đo ngoài hai bi rồi trừ 12,7. Ghi vào bảng trên bản vẽ:
   - S0–S1 ≈ 80, S0–S2 ≈ 80, S1–S2 ≈ 113,14.
   - Lệch quá 0,1 mm so với danh nghĩa thì script báo, vì thường là gõ nhầm.
2. **Gắn khối** bằng 4 vít M6 và 2 chốt Ø6 lên **cùng tấm** với các chặn giấy. Giấy luôn được đẩy tì vào chặn, nên vị trí giấy so với khối không đổi.
3. **Gắn chốt**, chọn một trong hai cách:
   - **Cách A:** gắn bằng chức năng vị trí gắn bút, sao cho **TÂM cầu** (không phải đáy cầu) nằm đúng chỗ đầu bút. Đáy cầu khi đó thấp hơn đầu bút 6,35 mm. Gắn nhầm theo đáy cầu thì bước 3 sẽ báo `pen_top_dz_mm` lệch khoảng 6 mm.
   - **Cách B:** gắn bi ở một chiều dài tuỳ ý, hiệu chuẩn xong mới gắn bút bằng chức năng gắn bút. Xem mục 9.
4. **Không mở gripper** từ đầu bước 2 tới hết bước 3: mỗi lần kẹp lại, TCP đổi.
5. **Kiểm tra nhanh trên máy tính** (không cần robot):
   ```powershell
   .simenv\python.exe -X utf8 scripts\calibrate_block.py demo
   ```
   Kết quả phải ra `=> ĐẠT`.

## 1. Nối robot, chỉ đọc

Lệnh dưới in tool đang chọn và TCP hiện tại, không làm robot chuyển động:
```powershell
.simenv\python.exe -X utf8 scripts\inspect_robot.py --ip 192.168.58.2
```
Giữ **đúng tool slot đang dùng để viết** (slot 2, TCP 179,62 mm ngày 2026-12-01). Nếu tâm bi đã ở đúng chỗ đầu bút thì slot này cũng chính là TCP của tâm bi.

## 2. Ghi số đo (khoảng 10 phút)

```powershell
.simenv\python.exe -X utf8 scripts\calibrate_block.py record --ip 192.168.58.2 --repeats 2
```

Script lưu sau **mỗi** lần ghi vào `runs\block\block_<thời gian>.json`, nên mất điện giữa chừng cũng không mất số đo.

- **[1/3] Pivot**
  - Đặt bi vào **S0**, ép nhẹ khoảng 2 N (đừng ép mạnh, thân Ø8 sẽ võng).
  - Ghi **5–6 tư thế**, mỗi tư thế nghiêng trục chốt theo một hướng khác nhau, 15–40° so với phương thẳng đứng. Ví dụ: thẳng đứng, nghiêng trước, sau, trái, phải, kèm xoay quanh trục chốt.
  - **Không quá 40°**: bản vẽ chốt quy định vậy để điểm tiếp xúc nằm trên nửa cầu đã phay tinh.
  - Bi không được rời hốc. Mỗi tư thế: dừng hẳn, rồi Enter.
- **[2/3] Ba hốc**
  - Chốt gần thẳng đứng. Đặt bi lần lượt vào **S0, S1, S2, đúng thứ tự này**. Hốc nào là hốc nào xem chữ khắc trên khối.
  - Mỗi hốc ghi 2 lần; giữa hai lần nhấc bi lên rồi đặt lại, để đo được độ lặp lại.
- **[3/3] Bút** (nên làm)
  - Thay chốt bằng bút ở cùng vị trí gắn.
  - Hạ đầu bút xuống **mặt trên khối** (z = 18), ở chỗ phẳng, tránh miệng hốc. Dừng ngay khi vừa chạm, **lò xo chưa nén**, rồi Enter.

Các phím: `u` xoá lần ghi cuối, `n` sang bước tiếp, `q` thoát (số đo đã ghi vẫn còn trong file).

## 3. Tính và kiểm tra

Thay 3 số bằng số đo thước cặp ở mục 0:
```powershell
.simenv\python.exe -X utf8 scripts\calibrate_block.py solve runs\block\block_<thời gian>.json --d01 80.00 --d02 80.00 --d12 113.14
```

Kết quả ghi ra `runs\block\block_<thời gian>.solved.json`. Ý nghĩa các dòng kiểm tra:

| Dòng | Nghĩa | Nếu KHÔNG đạt |
|---|---|---|
| `euler_order_clear` | Giải pivot với cả 6 thứ tự Euler. Thứ tự đúng có RMS nhỏ hơn thứ tự kế tiếp hàng chục lần trở lên | Các tư thế chưa đủ khác nhau: ghi lại pivot, nghiêng nhiều hướng hơn |
| `pivot_rms_mm` | Độ khớp của pivot | Bi trượt trong hốc, ép quá mạnh, hoặc gripper lỏng |
| `tcp_vs_expected_mm` | TCP pivot so với `tcp_offset_mm` trong `agent.json` (đổi bằng `--expected-tcp`) | Tâm bi không ở đúng chỗ đầu bút (cách A) |
| `controller_tcp_pivot_spread_mm` | TCP của slot đang chọn phải đứng yên khi pivot | Slot trên controller chưa phải tâm bi: nhập TCP mới (mục 4) |
| `socket_repeat_mm` | Đặt lại bi vào cùng một hốc | Hốc bẩn, có via, hoặc ép không đều |
| `block_normal_up` | Trục z của khối hướng lên | Đo sai thứ tự S0, S1, S2 |
| `block_fit_rms_mm`, `block_dist_err_mm` | Khoảng cách do robot đo so với thước cặp | Đây là sai số thật của robot trong vùng khối. Gửi số liệu này cho dự án |
| `pen_top_dz_mm` | Đầu bút trên mặt khối phải ở z = 18 | Âm: bút dài hơn hoặc lò xo đã nén. Dương: bút ngắn hơn. Khoảng 6 mm: gắn chốt theo đáy cầu thay vì tâm cầu |

**Gửi cho dự án cả 2 file `block_*.json` và `*.solved.json`** cùng 3 số đo thước cặp.

## 4. Chỉ khi TCP cần sửa

Áp dụng khi `controller_tcp_pivot_spread_mm` hoặc `tcp_vs_expected_mm` không đạt:
1. Người vận hành nhập TCP x, y, z theo dòng `TCP (hệ mặt bích)` của `solve` vào **tool slot** trên trang web hoặc tay dạy của controller. Giữ nguyên rx, ry, rz của slot.
2. Sửa `tcp_offset_mm` trong `agent.json` thành chiều dài TCP mới. Agent sẽ từ chối chạy nếu lệch quá 1 mm.
3. Ghi lại phần hốc (không cần pivot nữa), rồi chạy lại `solve`:
   ```powershell
   .simenv\python.exe -X utf8 scripts\calibrate_block.py record --sockets-only --repeats 2
   ```

## 5. Góc giấy: đo MỘT lần cho mỗi khổ giấy

Kẹp tờ giấy tì vào chặn. Bút đã gắn, lò xo chưa nén. Lần lượt chạm nhẹ các góc P0 trên-trái, P1 trên-phải, P2 dưới-trái, P3 dưới-phải:
```powershell
.simenv\python.exe -X utf8 scripts\calibrate_block.py corners-record runs\block\block_<thời gian>.solved.json --sheet A5
```

- Kết quả lưu ở `runs\block\corners_block_A5.json`, toạ độ theo **hệ khối**.
- Script in P0–P1 và P0–P2: hai số này phải khớp khổ giấy trong khoảng 10 mm.
- Làm tương tự cho từng khổ (A4, A5, A6, hoặc giấy tự do dạng `112x165`).

## 6. Đặt lại ngưỡng (dự án làm, sau 2–3 lần đo)

Các ngưỡng mặc định là tự chọn: pivot 0,15; khớp khối 0,10; khoảng cách 0,15; bút 0,30 mm. Sau 2–3 lần đo trên robot thật, mỗi ngưỡng sẽ được đặt bằng khoảng 3 lần độ lặp lại đo được, và không lớn hơn sai số viết cho phép (khoảng 0,3 mm). Trước khi chốt, có thể thử bằng tham số, ví dụ `solve ... --pivot-rms-mm 0.2`. Ngưỡng chỉ đổi trong code khi chủ dự án đồng ý.

## 7. Viết trên robot thật

1. **Tạo file hiệu chuẩn cho job** từ góc giấy theo hệ khối và lần đo khối mới nhất:
   ```powershell
   .simenv\python.exe -X utf8 scripts\calibrate_block.py transfer runs\block\corners_block_A5.json runs\block\block_<thời gian>.solved.json --template calibration.json --out calibration.block.json
   ```
   - `--template` là `calibration.json` của lần chạy thật trước. File này đã có `checklist` và khối `frame_transform`/motion đã đo; script chỉ thay `probe_points`.
   - Nếu chưa có file đó, chép `calibration.example.json` rồi điền **số đo thật** (không bỏ trống `<...>`).
2. **DesktopApp → job → bước Hiệu chuẩn → chế độ file** → chọn `calibration.block.json`.
   - Có thể tick "lưu vị trí" để các job sau cùng khổ giấy dùng lại.
   - BE vẫn kiểm như cũ: hình chữ nhật đúng khổ, không bị lật gương, mỗi góc lệch không quá 3 mm.
3. **Mô phỏng**, rồi `LOAD`. Validation phải là `passed`.
4. **Bật REAL** bằng nút trên DesktopApp (agent kiểm robot trước; robot không trả lời thì báo `ROBOT_UNREACHABLE`).
   - Người đứng **trong tầm tay E-Stop**, vùng robot trống, giấy kẹp chặt, tốc độ thấp.
5. **DRY_RUN** (bút nhấc, cánh tay **chuyển động thật**), phải kết thúc `DRY_RUN_DONE`. Trong lúc chạy, nhìn đầu bút đi trên mép giấy để thấy khung giấy đúng chỗ.
6. **RUN** (viết thật). Có sự cố thì xử lý theo `ROBOT_REAL_TEST_RUNBOOK.md` mục 7.
7. **Kiểm chéo lần đầu:** sau khi viết xong, đo 4 góc theo cách cũ (DesktopApp → Vị trí giấy) và so với `probe_points` trong `calibration.block.json`. Gửi cả hai bộ số cho dự án. Lần thử này là tiêu chí nghiệm thu của phương pháp khối.

## 8. Về sau

| Tình huống | Làm gì |
|---|---|
| **Dời bàn** (khối và giấy đi cùng tấm) | `record --sockets-only` → `solve` → `transfer` → nạp file ở bước Hiệu chuẩn. Không đo lại giấy |
| **Đổi bút** (cùng vị trí gắn) | `record --sockets-only`, ở bước [3/3] chạm bút lên mặt khối. `pen_top_dz_mm` đạt thì bút đúng chiều dài |
| **Tháo hoặc kẹp lại gripper** | Làm lại từ bước 2, có pivot |
| **Đổi chặn giấy hay đổi khổ** | Làm lại bước 5 cho khổ đó |

## 9. Cách B: gắn bi ở chiều dài tuỳ ý, hiệu chuẩn xong mới gắn bút

Cách này dùng được, vì:
- Hệ khối là vị trí **vật lý** của khối trong hệ gốc robot. Nó không phụ thuộc bi gắn dài hay ngắn: script lấy tâm hốc từ **pose mặt bích cộng TCP pivot của bi**.
- Chức năng gắn bút đưa **TCP của tool slot dùng để viết** xuống đúng mặt giấy ở một góc, tính từ các góc giấy của job. Bạn lắp bút cho đầu bút vừa chạm giấy, nên đầu bút trùng TCP viết.
- Vì đầu bút được đặt **theo chính mặt giấy**, sai số chiều cao gần như triệt tiêu.

Các bước:
1. **Không đổi tool slot dùng để viết** (slot 2, TCP 179,62 mm ngày 2026-12-01), kể cả khi đang gắn bi.
2. Gắn bi ở chiều dài bất kỳ, miễn bi vào được hốc và robot nghiêng được tới 40°. Nên gần chiều dài bút: tay đòn càng dài thì sai số góc càng lớn.
3. Chạy `record` (pivot và 3 hốc). Ở bước [3/3] chưa có bút, gõ `n` để bỏ qua.
4. Chạy `solve` như mục 3, không cần thêm gì: script thấy TCP của slot không đứng yên khi pivot nên tự chuyển sang tính hốc từ mặt bích (`sockets_from: flange`).
   - Dòng so với `tcp_offset_mm` chuyển thành thông tin, không xét đạt hay không.
   - **Bắt buộc `euler_order_clear` ĐẠT**, vì cách này dựa vào góc rx, ry, rz robot báo.
5. **Lần đầu tiên chưa có góc giấy:** gắn bút theo cách đang làm hiện nay, rồi chạy `corners-record` (mục 5). Từ lần sau thì không cần.
6. `transfer` → nạp `calibration.block.json` vào job → DesktopApp, bước gắn bút (góc giấy) → robot hạ TCP viết xuống mặt giấy → tháo bi, lắp bút sao cho đầu bút vừa chạm giấy, lò xo chưa nén → mô phỏng / LOAD / DRY_RUN / RUN như mục 7.

Lưu ý:
- **Mỗi lần tháo bi ra rồi gắn lại, chiều dài đổi**, nên lần đo khối sau phải **pivot lại** (`record` đủ bước, thêm khoảng 5 phút).
- `record --sockets-only` kèm `solve ... --pivot-from <file .solved.json cũ>` chỉ đúng khi bi **chưa** bị tháo hay kẹp lại kể từ lần pivot đó.

Bước tiếp theo, chỉ làm khi chủ dự án đồng ý: lưu hệ khối và góc giấy theo hệ khối lên DB, và làm màn "Hiệu chuẩn khối" trong DesktopApp, thay cho các lệnh dòng lệnh ở trên.

## 10. Đo TCP bút ngay trong DesktopApp (2026-12-08, không cần trang web controller)

Chủ dự án duyệt Q1–Q4: app ghi TCP thẳng vào controller, có bản lưu, đọc lại và nút khôi phục (Q1); chỉ thay x, y, z, giữ rx, ry, rz của slot (Q2); ít nhất 4 điểm, nên 6–8, RMS ≤ 0,3 mm (Q3, số tự chọn); vẫn giữ ô đo chiều dài bằng thước (Q4).

Cách làm (DesktopApp → Robot → thẻ **TCP bút và hướng bút** → **Đo TCP bằng điểm cố định**):

1. Gắn bút (lò xo không nén). Chọn một điểm cố định để đầu bút tựa vào, ví dụ lỗ lõm hoặc hốc khối CNC.
2. Jog bằng tay dạy cho đầu bút nằm đúng điểm đó, rồi bấm **Ghi điểm**. App chỉ đọc toạ độ mặt bích, không làm robot chạy.
3. Làm lại với góc nghiêng khác, khoảng 10–30°, xoay cả hướng. Lấy 6–8 điểm.
4. Bấm **Tính**. Agent (`POST /api/robot/tcp-solve`, chỉ tính toán) giải pivot theo thứ tự Euler `zyx` và kiểm tra:
   - số điểm ≥ 4;
   - độ khác góc nghiêng ≥ 15°;
   - nghiêng nhiều nhất ≤ 40°;
   - RMS ≤ 0,3 mm.
   Nếu có điểm sai số lớn, xoá điểm đó rồi ghi lại.
5. Bấm **Ghi vào robot (slot N)** rồi xác nhận. Agent (`POST /api/robot/tcp-write`) làm theo thứ tự:
   - chỉ chạy tại máy trạm, khi bật `real` và agent không bận;
   - mở kết nối `inspect_only` + `tool_write`: mọi lệnh chuyển động bị từ chối, chỉ được gọi `SetToolCoord`;
   - đọc slot (phải là tool đang dùng, nếu không trả `TOOL_NOT_ACTIVE`);
   - ghi x, y, z kèm rx, ry, rz cũ, rồi đọc lại;
   - nếu đọc lại lệch quá 0,01 thì ghi lại số cũ và trả `TOOL_WRITE_UNVERIFIED`.
   Mỗi lần ghi để lại một file `runs/tcp_history/<thời điểm>_slot<N>.json` gồm số trước, số đã ghi, số đọc lại, kết quả tính và người ghi.
6. App đọc lại robot. Đo chiều dài bút bằng thước rồi bấm **Lưu TCP vào máy trạm này**. Phần này giữ nguyên như trước: kiểm tra lệch ≤ 1 mm, các toạ độ giấy cũ ngừng dùng.
7. **Khôi phục TCP trước** ghi lại slot như trước lần ghi gần nhất từ app (`POST /api/robot/tcp-restore`).

Thử trên robot thật (chưa làm). Người vận hành đứng tại máy; trong suốt quá trình robot chỉ chạy theo tay dạy.

1. **Slot trống trước.** Trên controller chọn một slot trống làm tool đang dùng, ví dụ slot 14, rồi ghi một TCP vào slot đó. Kiểm tra:
   - trang web controller (Base → Coordinate → TCP) hiện đúng x, y, z, còn rx, ry, rz giữ nguyên;
   - sau khi khởi động lại controller, số vẫn còn;
   - mục Ext. load không bị đổi ngoài ý muốn.
   Nếu bất kỳ điểm nào sai thì dừng và báo lại.
2. **Slot 2.** Chọn lại tool 2 rồi đo 6–8 điểm. So với lần dạy bốn điểm gần nhất (-9,311, 3,933, 174,722): x, y, z nên lệch dưới khoảng 1 mm. Ghi vào robot, rồi đo thước và Lưu.
3. **Thử bằng jog.** Ở chế độ Tool, xoay Rx/Ry khoảng 10° quanh điểm cố định: đầu bút phải gần như đứng yên. Sau đó đo lại toạ độ giấy (hoặc tính từ khối CNC) và chạy thử REAL nhấc bút trước khi viết.

