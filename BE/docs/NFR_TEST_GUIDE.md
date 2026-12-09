# Hướng dẫn đo NFR-01 → NFR-04 cho Report §5

Làm theo đúng thứ tự dưới đây. Hai bài đầu không cần robot (làm ở bất kỳ máy nào có `BE/.venv`). Hai bài sau cần FR3 tại
máy trạm, người vận hành (Duy) đứng cạnh nút E-Stop; NFR-03 (an toàn) làm trước NFR-04.

Mọi file kết quả nằm ở `BE/docs/nfr_results/`. Mỗi script in bảng ra màn hình **và** ghi file `.md`; dán bảng đó vào §5,
đường dẫn script vào cột Evidence.

| Thứ tự | NFR | Cần robot | Script | File kết quả |
|---|---|---|---|---|
| 1 | NFR-01 thời gian phản hồi | Không | `BE/scripts/nfr01_run5.py` | `NFR01_<ngày_giờ>.md` + `.json` |
| 2 | NFR-02 tách nét (OBJ-01) | Không | `BE/scripts/benchmark_ot1v2.py` + `BE/scripts/nfr02_report.py` | `NFR02_<ngày_giờ>.md` |
| 3 | NFR-03 dừng khẩn cấp (DS-03b) | Có | `robot_agent/scripts/nfr03_estop_report.py` | `NFR03_<ngày_giờ>.md` |
| 4 | NFR-04 chất lượng chữ (OBJ-02) | Có | `BE/scripts/nfr04_quality.py` (plan / photos / logs) | `NFR04_<ngày>.md` |

---

## Bước 1 – NFR-01 thời gian phản hồi (không cần robot)

Ngưỡng: ước tính giá ≤ 1 s, sketch OT-3 một trang A4 ≤ 5 s, phục hồi OT-1 ảnh A5 ≤ 15 s, gói job ≤ 10 s.
Báo cáo yêu cầu: 1 người dùng, 5 lần, lấy lần chậm nhất.

1. Đóng mọi phiên pytest khác (hai phiên cùng lúc sẽ xoá dữ liệu `pytest_*` của nhau). Không chạy việc nặng khác trên máy
   trong lúc đo (sẽ làm số chậm đi).
2. Chạy:

   ```powershell
   cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\nfr01_run5.py --runs 5 --where "Laptop <tên máy> -> Supabase Singapore qua Internet"
   ```

   Script chạy `RUN_PERF=1 pytest tests/test_nfr01_performance.py -s` 5 lần liên tiếp, gom số giây từng phép đo, lấy lần
   **chậm nhất**, so ngưỡng. Mất khoảng vài phút.
3. Mở `BE/docs/nfr_results/NFR01_<ngày_giờ>.md`. Bảng có hai lớp:
   - **Tính toán (không DB)**: phần server tự làm (sinh sketch, phục hồi, băm + kiểm tra gói).
   - **API đầu-cuối (có DB)**: gọi qua API thật, có đọc/ghi database và kho lưu trữ.
4. Ghi vào §5: số giây chậm nhất từng phép đo, máy đã dùng (dòng "Máy chạy / đường tới DB"), và câu: *"Đo từ laptop tới
   Supabase (Singapore) nên số API có thêm độ trễ mạng Internet; server Render cùng vùng sẽ không phải trả phần này."*
5. Gói job chỉ có số tính toán: đo đầu-cuối cần một job đã xếp lịch lên robot. Ghi rõ điều này.

Muốn đo "trên test server" đúng nghĩa: chạy cùng lệnh trên máy cùng vùng với database (ví dụ Render shell), sửa `--where`.

---

## Bước 2 – NFR-02 độ chính xác tách nét (OBJ-01, offline)

Ngưỡng: Stroke IoU ≥ 80 % và cao hơn baseline (Zhang–Suen + polyline).

Script đã có trong repo (đây là đường dẫn cho cột Evidence):
- `BE/scripts/benchmark_ot1v2.py`: dựng tập nhiễu tổng hợp có mặt nạ mực chuẩn (ground truth) từ trang chữ viết tay thật,
  chạy engine và đo. Engine `v1` chính là baseline Zhang–Suen skeleton + polyline; `v2` là pipeline hiện tại.
- `BE/scripts/nfr02_report.py`: gom kết quả hai engine thành bảng §5.

**2a. Lấy bảng từ kết quả đã đo (vài giây):**

```powershell
cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\nfr02_report.py --baseline results_v1_R0.json --pipeline results_v2_R5d.json
```

**2b. Đo lại trên code hiện tại (nên làm trước khi nộp; nặng, chạy riêng, không chạy cùng lúc với Bước 1):**

```powershell
cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\benchmark_ot1v2.py measure --engine v1 --tag NFR02
```

```powershell
cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\benchmark_ot1v2.py measure --engine v2 --tag NFR02
```

```powershell
cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\nfr02_report.py --baseline results_v1_NFR02.json --pipeline results_v2_NFR02.json
```

**2c. Điều kiện "writer-disjoint" – phải ghi trung thực trong §5:**
- Tập hiện có là 22 trang của bộ UIT-HWDB/Cinnamon (qua `5CD-AI/Viet-Handwriting-gemini-VQA`), mỗi trang 10 kiểu nhiễu.
  Bộ dữ liệu này **không kèm mã người viết**, nên không chứng minh được 22 trang thuộc 22 người khác nhau.
- Pipeline không học từ dữ liệu (không có tập train), nhưng các tham số v2 đã được chỉnh qua các vòng R1–R5 **trên chính tập
  này**. Vì vậy đây là tập phát triển, chưa phải tập kiểm thử giữ riêng.
- Để có tập writer-disjoint thật: lấy 10–20 trang chữ của **người chưa có trong tập** (ví dụ mỗi thành viên nhóm / người quen
  viết 1–2 trang, chụp/scan sạch), để vào một thư mục, rồi:

  ```powershell
  cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\benchmark_ot1v2.py build-extra --src D:\holdout_pages --set holdout
  ```

  sau đó chạy lại 2b với thêm `--set holdout` cho cả hai lệnh `measure`, và `nfr02_report.py ... --set-note "holdout, N người viết mới"`.

---

## Bước 3 – NFR-03 dừng khẩn cấp E-Stop (DS-03b, cần FR3, Duy vận hành)

Ngưỡng: 100 % số lần dừng, thời gian dừng ≤ 1 s. Số lần: chọn **10 lần** và ghi trong §5.

**Lưu ý trước khi đo (cần chốt với chủ dự án):** yêu cầu ghi "dừng **và nhấc bút**". Nút E-Stop cứng của FR3 cắt chuyển động
ngay tại chỗ: tay robot đứng yên, bút **không** tự nhấc lên (phần mềm cũng không gửi được lệnh nào khi E-Stop đang giữ). Bút
chỉ nhấc khi người vận hành reset E-Stop rồi nâng bút. Vì vậy cột "Bút nhấc" sẽ là "không" ở mọi lần; hãy ghi trung thực, và
nếu nhóm hiểu "nhấc bút" là việc sau khi reset thì ghi rõ cách hiểu đó trong §5.

Chuẩn bị:
1. Một job test viết dài (ví dụ đoạn văn 1 trang). Tạo bằng `robot_agent\scripts\create_test_job.py --text "..."` nếu chưa có.
2. Điện thoại quay **slow motion 120 hoặc 240 fps**, khung hình thấy được cả nút E-Stop và đầu bút.
3. Tạo file `robot_agent\nfr03_trials.csv` với dòng tiêu đề:

   ```
   trial,log,video_stop_s,pen_lifted,note
   ```

Mỗi lần thử (lặp 10 lần):
1. Đặt tờ giấy mới, chạy job bình thường bằng nút trên DesktopApp (hoặc `scripts\write_job.ps1`).
2. Khi robot **đang viết** (bút trên giấy, giữa một nét), bấm E-Stop. Đổi thời điểm bấm giữa các lần (đầu nét, giữa nét, lúc
   đang di chuyển giữa hai nét).
3. Quan sát: robot có dừng không, bút có nhấc không.
4. Reset E-Stop theo quy trình của trạm, nâng bút.
5. Lấy file log của lần đó: file `run-*.jsonl` mới nhất trong `robot_agent\runs\job<id>\`.
6. Mở video, tìm khung hình nút bắt đầu lún xuống và khung hình đầu tiên bút không còn di chuyển; thời gian dừng =
   (số khung hình chênh) / fps. Ví dụ 240 fps, chênh 60 khung = 0,25 s.
7. Thêm một dòng vào CSV, ví dụ:

   ```
   1,runs/job6391/run-20261209-091500-j6391-abcd12.jsonl,0.25,no,giữa nét 12
   ```

Sau 10 lần:

```powershell
cd D:\K9\AI-VHRS\robot_agent; .simenv\python.exe -X utf8 scripts\nfr03_estop_report.py --trials nfr03_trials.csv
```

Script đọc từng log: mã lỗi agent thấy (`CONTROLLER_SAFETY_FAULT`), trạng thái cuối (`STOPPED`/`FAULT`), nét đang viết, độ trôi
của TCP sau khi dừng (`stop_verified.moved_mm` so với dung sai), ghép với thời gian dừng từ video, rồi kết luận ĐẠT khi 10/10
lần dừng và thời gian dừng lớn nhất ≤ 1 s. Nguồn số liệu ghi trong §5: log Robot Agent + video.

---

## Bước 4 – NFR-04 chất lượng chữ viết với / không giới hạn jerk (OBJ-02, cần FR3)

Ngưỡng OBJ-02: có giới hạn jerk thì độ lệch (mm) và RMS jerk thấp hơn không giới hạn; kèm chi phí thời gian viết.

**4a. Jerk của quỹ đạo (không cần robot, làm trước để chọn giá trị j_max):**

```powershell
cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\nfr04_quality.py plan --sample --j-max 50000 --v-max 30 --a-lat 400 --a-tan 200
```

(`--a-lat 400 --a-tan 200` là số trong khối `motion` của `robot_agent/calibration.json` hiện tại; `--v-max` là v_max của bút.)
Thử vài giá trị `--j-max` và chọn một giá trị giảm jerk rõ mà chi phí thời gian chấp nhận được. Đã thử trên trang mẫu
(2026-12-08): 100 000 / 50 000 / 20 000 chỉ cắt đỉnh jerk, **RMS jerk không giảm**; 10 000 giảm RMS 53 % (+37 % thời gian
viết); 5 000 giảm 75 % (+60 %). Đề xuất dùng **10 000 mm/s³** cho NFR-04. Khi đã có
job mẫu ở 4b, chạy lại với `--job <id>` thay cho `--sample` để có số cho đúng trang robot viết.

RMS jerk ở đây là jerk **lệnh** của kế hoạch (cùng hàm `jerk_of` của BE). Agent chỉ ghi TCP khoảng 10 lần/giây, quá thưa để
đạo hàm ba lần ra jerk thật; ghi rõ điều này trong §5.

**4b. Viết thật 2 × 5 tờ:**
1. Tạo một job mẫu cố định (ví dụ câu chúc dài 2–3 dòng, cỡ 8 mm) bằng `create_test_job.py`. Dùng **cùng job** cho cả 10 tờ.
2. Điều kiện **off** (không giới hạn): khối `frame_transform.motion` trong `calibration.json` **không** có `j_max_mm_s3`.
   Viết 5 tờ, mỗi tờ một tờ giấy mới (nút "Viết lại trên tờ mới" sau lượt DONE). Đánh số tờ off-1 … off-5.
3. Điều kiện **on**: thêm `"j_max_mm_s3": <giá trị đã chọn ở 4a>` vào khối `motion` (chỉ Duy sửa, tại máy trạm). Kế hoạch đổi nên
   agent sẽ yêu cầu chạy thử pen-up lại; làm đúng quy trình. Viết 5 tờ on-1 … on-5.
4. Sau đó bỏ `j_max_mm_s3` để trạm về như cũ (nếu nhóm chưa quyết định bật lâu dài).
5. Ghi lại tên 10 file `run-*.jsonl` (5 off, 5 on) trong `robot_agent\runs\job<id>\`.

**4c. Chụp ảnh và đo độ lệch:**
1. Chụp từng tờ thẳng từ trên xuống, đủ 4 góc giấy, đủ sáng, gần để tờ giấy chiếm phần lớn khung (như ảnh QC).
2. Để ảnh vào `D:\nfr04_photos\off\` và `D:\nfr04_photos\on\`.
3. Chạy:

   ```powershell
   cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\nfr04_quality.py photos --job <id> --dir D:\nfr04_photos
   ```

   Script đọc phác thảo đã duyệt của job từ kho lưu trữ (chỉ đọc), đo mỗi ảnh bằng Service G (`quality_eval`): độ lệch chamfer
   (mm), độ phủ nét, mực thừa; in trung bình ± SD cho off và on.

**4d. Chi phí thời gian viết từ log:**

```powershell
cd D:\K9\AI-VHRS\BE; .venv\Scripts\python.exe -X utf8 scripts\nfr04_quality.py logs --off <5 file off> --on <5 file on>
```

(đường dẫn đầy đủ tới các file `robot_agent\runs\job<id>\run-*.jsonl`). Script lấy `writing_s` (thời gian bút trên giấy) của
từng lượt DONE và tính % tăng.

Ba bảng 4a/4c/4d cùng nằm trong `BE/docs/nfr_results/NFR04_<ngày>.md`; dùng cho §5 và Final Report.

---

## Kết quả đã chạy

Xem `BE/docs/nfr_results/RESULTS_SUMMARY.md`.
