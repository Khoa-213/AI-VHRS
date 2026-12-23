# stroke_worker

Chương trình chạy trên **máy có GPU**. Nó tìm thứ tự và chiều viết của từng nét trong một phác thảo AI-VHRS, dùng InkSight
làm nét dẫn đường. Kết quả gồm id nét theo thứ tự mới và id những nét cần đảo chiều; hình nét vẫn là của phác thảo. Riêng đơn OT-1
chế độ hỗ trợ, máy gửi thêm nét của chính InkSight (đã làm mượt) để Staff xem và chọn; BE quyết định từ nào dùng được.

> Phía BE cần có `/api/v1/stroke-worker/...` (migration 0047) và `STROKE_WORKER_KEY`. Chưa có thì `run` báo chưa liên lạc được rồi
> thử lại; `check` và `offline` dùng được ngay, không cần BE.

## Ba máy, ba việc

| Máy | Làm gì | Nối với nhau |
|---|---|---|
| Máy GPU (chương trình này) | Chạy InkSight | Tự gọi ra BE bằng HTTPS |
| Máy trạm robot (`robot_agent`) | Điều khiển robot | Tự gọi ra BE bằng HTTPS, khoá riêng |
| Máy của lập trình viên | `offline` để xem thử | Không nối, không nhận việc |

Máy GPU và máy trạm robot không nói chuyện trực tiếp với nhau. Máy GPU **không mở cổng, không cần IP tĩnh hay VPN**, chỉ cần vào
được internet. Nó hỏi việc mỗi 3 giây, báo còn sống mỗi 10 giây, tự nối lại khi mất mạng. Máy tắt thì BE vẫn chốt phác thảo
với thứ tự nét cũ. Mỗi việc chỉ có nét, từ và id: không tên, địa chỉ, nội dung chữ hay ảnh của khách.

## Cài đặt

Cần card NVIDIA, Python 3.10 đến 3.13, khoảng 10 GB đĩa trống (ước lượng).

- **Windows:** cài driver NVIDIA bản mới trên Windows, rồi trong PowerShell (quyền Administrator) chạy `wsl --install -d Ubuntu-24.04`.
  Làm mọi bước dưới đây **trong Ubuntu**. Không cài driver NVIDIA bên trong WSL.
- **Linux:** cài driver NVIDIA của bản phân phối.

`nvidia-smi` phải hiện tên card trước khi đi tiếp.

```bash
sudo apt install -y python3-venv git
cd stroke_worker
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m vhrs_strokes download      # khoảng 690 MB, đúng một revision đã ghim, kiểm SHA-256 từng file
python -m vhrs_strokes check         # phải ghi "ready ... on <tên card>", không phải "on CPU"
```

## Nối với BE (chỉ trên máy nhận việc)

```bash
cp worker.example.json worker.json                     # sửa backend_url và name
read -rs VHRS_STROKE_WORKER_KEY && export VHRS_STROKE_WORKER_KEY   # dán khoá, cùng giá trị với BE; không ghi vào file cấu hình
python -m vhrs_strokes run
```

Khoá do người vận hành tự tạo một lần, ví dụ `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`, rồi đặt cùng một giá trị ở
hai nơi: `STROKE_WORKER_KEY` trên BE (Render) và `VHRS_STROKE_WORKER_KEY` trên máy này. Khoá chỉ mở nhóm `/stroke-worker/*`.

| Gọi tới BE (`/api/v1/stroke-worker`) | Khi nào |
|---|---|
| `POST /heartbeat` | mỗi 10 giây; đang làm việc nào thì gia hạn việc đó (lease 3 phút) |
| `POST /claim` | mỗi 3 giây khi rảnh; nhận nét, từ và id, không có tên, địa chỉ, chữ hay ảnh của khách |
| `POST /jobs/{id}/result` | gửi thứ tự và nét đảo chiều; BE kiểm lại từng nét, sai thì ghi `FAILED` và bỏ kết quả |
| `POST /jobs/{id}/fail` | báo không làm được |

Máy không có GPU thì `run` từ chối (trừ khi thêm `--allow-cpu`). Khoá sai thì chương trình dừng và báo rõ.

## Xem thử, không cần BE

```bash
python -m vhrs_strokes offline --document document.json --trajectory trajectory.json --out ket_qua
```

Ra `result.json`, `ink.json` (nét InkSight đã làm mượt) và ba ảnh cho mỗi trang: `page1_before.png`, `page1_after.png` (nét đánh số trong từng từ, chấm xanh là chỗ hạ
bút, mũi tên là chỗ nhấc bút) và `page1_inksight.png` (nét InkSight vẽ).

## Đã đo (2026-12-23, Mac M4 Pro, chỉ CPU)

- Thời gian tỉ lệ với số token InkSight viết ra: khoảng 0,27 giây một token, tức 6 đến 100 giây một từ. **Chưa đo trên GPU.**
- 5 từ chữ viết tay thật: cả 5 khớp, nét InkSight lệch 0,2 đến 0,3 % cạnh dài của từ. Chưa có dữ liệu ghi lại thứ tự viết thật
  để đối chiếu, nên đây chưa phải bằng chứng thứ tự đúng như người.
- InkSight có lúc bị lặp ở một chỗ tới khi hết token (1 trong 5 từ, mất 268 giây); nét lặp bị bỏ khi khớp.
- Gộp nhiều từ vào một lượt gọi cho câu trả lời khác với chạy từng từ, nên worker chạy từng từ.

## Trong code

| File | Việc |
|---|---|
| `thresholds.py` | Mọi ngưỡng; là giá trị khởi đầu |
| `picture.py`, `tokens.py` | Vẽ một từ thành ảnh 224x224; đọc `<ink_token_N>` thành nét |
| `match.py`, `sketch.py` | Khớp nét, xếp thứ tự, khi nào giữ nguyên |
| `redraw.py` | Làm mượt nét InkSight cho bản để Staff chọn |
| `weights.py`, `model.py` | Trọng số đã ghim; InkSight (chỗ duy nhất cần TensorFlow) |
| `link.py`, `config.py` | Gọi BE; cấu hình |
| `numbered.py` | Ảnh đánh số nét |

Test không cần TensorFlow, không tải trọng số: `pip install -r requirements-dev.txt && python -m pytest -q`
