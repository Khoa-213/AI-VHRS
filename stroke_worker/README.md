# stroke_worker

Chương trình chạy trên **máy có GPU**. Nó tìm thứ tự và chiều viết của từng nét trong một phác thảo AI-VHRS, dùng InkSight
làm nét dẫn đường. Kết quả gồm id nét theo thứ tự mới, id những nét cần đảo chiều, và cách cắt, nối nét thành các nét bút như tay người;
hình nét vẫn là của phác thảo. Riêng đơn OT-1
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
| `POST /jobs/{id}/result` | gửi thứ tự, nét đảo chiều và nét bút; BE kiểm lại từng nét, sai thì ghi `FAILED` và bỏ kết quả |
| `POST /jobs/{id}/fail` | báo không làm được |

Máy không có GPU thì `run` từ chối (trừ khi thêm `--allow-cpu`). Khoá sai thì chương trình dừng và báo rõ.

## Xem thử, không cần BE

```bash
python -m vhrs_strokes offline --document document.json --trajectory trajectory.json --out ket_qua
```

Ra `result.json`, `ink.json` (nét InkSight đã làm mượt) và ba ảnh cho mỗi trang: `page1_before.png`, `page1_after.png` (nét đánh số trong từng từ, chấm xanh là chỗ hạ
bút, mũi tên là chỗ nhấc bút) và `page1_inksight.png` (nét InkSight vẽ).

## Cắt và nối nét (`trace.py`)

Phác thảo sinh từ đường xương nên nét bị ngắt ở mọi chỗ giao nhau. Máy cho bút của InkSight "chạy" trên mạng nét của phác thảo rồi trả
lời bằng các đoạn `[id nét, từ, đến]`, không có tọa độ. Bút được đi lại trên nét cũ như tay người (thân chữ "n", chữ "i" sau "h").
Dấu viết sau chữ, từ trái sang phải. BE tự dựng điểm từ nét của mình và so hình (`BE/app/services/pen_lines.py`): đủ nét, chỗ nối hở
không quá 0,5 mm, đường bút không dài quá 1,6 lần. Từ nào không đạt thì chỉ xếp thứ tự nét nguyên.

Dạng kết quả là `vhrs-stroke-order/3`. BE mới nhận cả `/2` của máy chưa cập nhật; BE cũ thì không nhận `/3`, nên **cập nhật BE trước,
máy GPU sau**.

## Dòng dài và tốc độ

- Chữ viết liền có khi cả dòng thành một "từ". Từ rộng hơn 2,5 lần chiều cao được cắt thành cụm (`pieces.py`) ở chỗ hở rộng nhất;
  cụm nào không khớp thì giữ thứ tự cũ, các cụm khác vẫn dùng.
- Sai số đo theo chiều cao chữ, không theo chiều dài dòng. Bản trước đo theo chiều dài nên nhận cả chữ InkSight viết sai; vì vậy
  BE từ chối dạng kết quả `/1`.
- Mỗi lượt gọi mô hình một cụm (`--batch`, mặc định 1). Gộp nhiều cụm chậm hơn trên cả hai loại card đã đo.
- **Nhiều card:** `run` tự tìm các card (`nvidia-smi`) và chia các cụm của một phác thảo cho mọi card; card nào rảnh thì lấy cụm tiếp.
  Chỉ chạy **một** chương trình cho cả máy, tên máy cũng chỉ cần một. Card hỏng giữa chừng thì card còn lại làm tiếp; hết card thì
  chương trình dừng và BE giao lại việc. Muốn giới hạn card: `CUDA_VISIBLE_DEVICES=0 python -m vhrs_strokes run`.

- **Nhớ kết quả:** cụm đã vẽ thì không chạy lại (giữ trong bộ nhớ tới khi tắt chương trình). Staff sửa một từ thì chỉ từ đó phải chạy.
- **`bench`:** thử lần lượt các cách chạy trên chính máy này (vòng lặp nằm trên card, 2 đến 4 tiến trình mỗi card), rồi giữ cách nhanh nhất
  **mà nét vẽ ra giống hệt cách thường, từng điểm một**, vào `speed.json`. `run` đọc file này lúc khởi động. Đổi card, driver hay TensorFlow
  thì chạy lại. Dừng `run` trước khi đo:

```bash
python -m vhrs_strokes bench --document document.json     # ghi bench.txt
```

Đo tốc độ, không cần BE (dòng cuối in `model_ms`, thời gian chạy mô hình):

```bash
CUDA_VISIBLE_DEVICES=0 python -m vhrs_strokes offline --document document.json --out mot_card
python -m vhrs_strokes offline --document document.json --out moi_card
```

## Đã đo (2026-12-23, 2026-12-24)

Thời gian chạy mô hình, giây; hai trang chữ viết tay, một card:

| Card | Cụm mỗi lượt | `hw_18` (17 từ, 36 cụm) | `hw_08` (20 từ, 23 cụm) |
|---|---|---|---|
| RTX 4060 Laptop 8 GB | 1 / 8 / 16 | 405 / 521 / 673 | 162 / 213 / 448 |
| RTX 4070 Ti 12 GB | 1 / 8 | 238 / 379 | 79 / 178 |

- Từng cụm một thì mọi từ của hai trang đều dùng được; gộp 8 hoặc 16 thì `hw_08` mất 1 đến 2 từ. Chưa rõ vì sao gộp lại chậm hơn.
- Hai RTX 4070 Ti cùng làm một phác thảo: `hw_18` 126 giây, `hw_08` 43 giây, mọi từ giống hệt khi chạy một card.
- Các cách chạy trong `bench`: **chưa đo trên card thật**.
- RTX 4060 Laptop, bản đầu (chưa cắt dòng dài): 244 và 160 giây, nhưng ở dòng dài InkSight viết sai chữ.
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
| `trace.py` | Cắt và nối nét thành nét bút |
| `redraw.py` | Làm mượt nét InkSight cho bản để Staff chọn |
| `cards.py` | Chia một phác thảo cho nhiều card, mỗi card một hay nhiều tiến trình |
| `speed.py` | Nhớ kết quả cũ; chọn cách chạy nhanh nhất cho máy này |
| `weights.py`, `model.py` | Trọng số đã ghim; InkSight (chỗ duy nhất cần TensorFlow) |
| `link.py`, `config.py` | Gọi BE; cấu hình |
| `numbered.py` | Ảnh đánh số nét |

Test không cần TensorFlow, không tải trọng số: `pip install -r requirements-dev.txt && python -m pytest -q`
