# Thứ tự nét giống người viết (InkSight): việc cho FE

BE đã có các API dưới đây (2026-12-23). Màn hình hiện tại vẫn chạy đúng khi chưa làm gì: chốt xong danh sách phiên bản tự tải lại.
Phần "bản InkSight cho Staff chọn" (mức 2) chưa có ở BE, sẽ ghi thêm vào đây.

## Chuyện gì xảy ra khi Staff bấm chốt

Hình chữ không đổi, chỉ đổi nét nào viết trước và viết từ đầu nào. Bước này không bao giờ chặn hẳn việc chốt.

`POST /workshop/orders/{order_id}/sketches/{version}/finalize`

| Kết quả | Khi nào | FE làm gì |
|---|---|---|
| `200`, `version` bằng bản đã bấm | Không dùng bước này, hoặc không có kết quả | Như hiện nay |
| `200`, `version` **lớn hơn** bản đã bấm | Đã tạo bản mới theo thứ tự nét mới và chốt bản đó | Dùng `version` trong phản hồi; tải lại danh sách |
| `409 STROKE_ORDER_PENDING` | Máy GPU đang làm và còn trong thời gian chờ | Xem mục 1 |

```json
{"error": {"code": "STROKE_ORDER_PENDING",
           "message": "Máy đang xếp thứ tự nét cho giống người viết. Vui lòng bấm chốt lại sau ít giây.",
           "details": {"retry_after_seconds": 5, "seconds_left": 42}}}
```

## Việc cần làm

### 1. Nút chốt ở `SketchPanel.tsx`
- Gặp `STROKE_ORDER_PENDING`: hiện trạng thái đang chờ kèm `seconds_left`, tự gọi lại sau `retry_after_seconds` giây. Rời trang thì dừng.
- Thêm nút "Chốt ngay, không chờ": gọi `POST .../finalize?skip_stroke_order=true`.
- Khi `version` trả về lớn hơn bản đã bấm: báo ngắn, ví dụ "Đã chốt bản v4, cùng hình với v3, thứ tự nét được xếp lại".

### 2. Trạng thái của một phiên bản
`GET /workshop/orders/{order_id}/sketches/{version}/stroke-order` (Staff, Manager)

```json
{"state": "READY", "mode": "inksight", "reason": null, "worker_alive": true, "seconds_left": null,
 "words": 20, "words_applied": 17, "words_changed": 12, "words_kept": 3, "kept_reasons": {"TOO_FAR": 3},
 "applied_version": null}
```

| `state` | Ý nghĩa |
|---|---|
| `OFF` | Tính năng đang tắt; ẩn phần này |
| `NOT_APPLICABLE` | Không áp dụng cho bản này; `reason`: `ORDER_TYPE`, `ALREADY_ORDERED` (bản này đã xếp rồi), `NO_JOB`, `NEWER_VERSION`, `SKIPPED`, `NO_WORKER`, `WAIT_EXCEEDED`, `TURNED_OFF`, `NOT_NEEDED` |
| `PENDING`, `RUNNING` | Đang chờ / đang làm; `seconds_left` là thời gian còn được chờ khi chốt |
| `READY` | Có kết quả; `applied_version` là bản đã tạo từ kết quả này (null = chưa chốt) |
| `FAILED` | Không có kết quả; `reason`: `WORKER`, `WORKER_LOST`, `REJECTED`, `FILE_MISSING`... Chốt vẫn được, giữ thứ tự cũ |

- Chỉ hỏi lại định kỳ (khoảng 5 giây) khi `PENDING` hoặc `RUNNING` và `worker_alive` là `true`.
- `mode = "shadow"`: chỉ chạy thử, chốt không đổi gì. Không cần hiện cho Staff.
- Gặp `reason` lạ thì hiện câu chung, đừng hiện mã.

### 3. Nút "Thử lại"
`POST /workshop/orders/{order_id}/sketches/{version}/stroke-order/retry` (Staff), trả cùng dạng như mục 2. Hiện khi `FAILED`, hoặc
`NOT_APPLICABLE` với `NO_JOB`, `NEWER_VERSION`, `TURNED_OFF`. Lỗi: `409 SKETCH_ALREADY_FINAL`, `409 STROKE_ORDER_NOT_APPLICABLE`,
`409 ORDER_NOT_ACCEPTED`.

### 4. Trang Cài đặt của Admin (`Settings.tsx`)
Xếp 3 khoá vào nhóm `ai`, thêm nhãn `st.<key>` và `st.help.<key>`: `stroke_order_engine` (`inksight` / `shadow` / `off`),
`stroke_order_types`, `stroke_order_wait_seconds` (0 đến 600).

### 5. Chữ
Mọi câu mới phải có đủ en, ja, vi. Không viết "đúng như người viết": thứ tự nét chưa được đo với chữ viết tay thật.
Hai mã lỗi mới nên có câu dịch riêng: `STROKE_ORDER_PENDING`, `STROKE_ORDER_NOT_APPLICABLE`.
