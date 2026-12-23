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

## Dòng dài và tốc độ

- Chữ viết liền có khi cả dòng thành một "từ". Từ rộng hơn 2,5 lần chiều cao được cắt thành cụm (`pieces.py`) ở chỗ hở rộng nhất;
  cụm nào không khớp thì giữ thứ tự cũ, các cụm khác vẫn dùng.
- Sai số đo theo chiều cao chữ, không theo chiều dài dòng. Bản trước đo theo chiều dài nên nhận cả chữ InkSight viết sai; vì vậy
  dạng kết quả là `vhrs-stroke-order/2` và BE từ chối bản `/1`: **máy chưa cập nhật thì kết quả bị bỏ, phác thảo giữ thứ tự cũ**.
- Mỗi lượt gọi mô hình gồm nhiều cụm (`--batch`, mặc định 8). Card thiếu bộ nhớ thì tự giảm một nửa.

Đo tốc độ, không cần BE (dòng cuối in `model_ms`, thời gian chạy mô hình):

```bash
python -m vhrs_strokes --batch 1 offline --document document.json --out do_1
python -m vhrs_strokes --batch 8 offline --document document.json --out do_8
```

## Đã đo (2026-12-23)

- RTX 4060 Laptop 8 GB, **bản cũ** (từng từ một, chưa cắt dòng): 244 giây cho trang 17 từ, 160 giây cho trang 20 từ. Bản này chưa đo
  trên GPU.
- Bản này, một trang 17 từ (`hw_18`, 36 cụm) trên CPU: cả 36 cụm khớp, trung vị sai số từng từ 0,4 đến 1,3 %, che phủ từ 98,5 % trở lên.
- Mac M4 Pro, chỉ CPU: khoảng 0,27 giây một token. InkSight có lúc lặp ở một chỗ tới khi hết token; nét lặp bị bỏ khi khớp.
- Gộp nhiều ảnh vào một lượt cho câu trả lời hơi khác chạy từng ảnh, nên mọi câu trả lời đều được so lại với phác thảo.
- Chưa có dữ liệu ghi lại thứ tự viết thật để đối chiếu, nên chưa có bằng chứng thứ tự đúng như người.

## Trong code

| File | Việc |
|---|---|
| `thresholds.py` | Mọi ngưỡng; là giá trị khởi đầu |
| `picture.py`, `tokens.py` | Vẽ một từ thành ảnh 224x224; đọc `<ink_token_N>` thành nét |
| `pieces.py` | Cắt dòng dài thành cụm |
| `match.py`, `sketch.py` | Khớp nét, xếp thứ tự, khi nào giữ nguyên |
| `redraw.py` | Làm mượt nét InkSight cho bản để Staff chọn |
| `weights.py`, `model.py` | Trọng số đã ghim; InkSight (chỗ duy nhất cần TensorFlow) |
| `link.py`, `config.py` | Gọi BE; cấu hình |
| `numbered.py` | Ảnh đánh số nét |

Test không cần TensorFlow, không tải trọng số: `pip install -r requirements-dev.txt && python -m pytest -q`
