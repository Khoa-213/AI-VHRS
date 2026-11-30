# Phục dựng OT-1: thử mô hình tách mực học sâu (2026-11-30)

Chủ dự án hỏi: tính năng phục dựng còn phát triển được để tăng độ chính xác không, hay có phương pháp nào tốt hơn. Chủ dự án chọn hướng thử "mô hình tách mực học sâu". Đây là **thí nghiệm**: không có gì được đưa vào sản phẩm.

## 1. Kết luận

**Không tích hợp.** Mô hình học sâu tốt nhất tìm được chỉ hơn bản hiện tại (OT-1 v2, cổ điển) **0,12 điểm F1** khi dùng để lọc, nhưng **chậm gấp khoảng 48 lần** và cần bộ nhớ vượt máy chủ Render hiện tại. Khi dùng nó thay hẳn bước tách mực, kết quả **kém hơn 4,3 điểm**.

Hướng đáng làm hơn nằm ở mục 5.

## 2. Cách đo

- Bộ benchmark có sẵn của OT-1 v2 (`BE/scripts/benchmark_ot1v2.py`): 22 trang nguồn × 10 kiểu hư hại (gấp, rách, ố, nền, dòng kẻ, độ phân giải thấp, trộn nhiều lỗi...). Chỉ số là F1 trên nét (P = 1 − tỉ lệ nhiễu, R = độ phủ nét).
- **Lưu ý về dữ liệu**: máy này không có `HF_TOKEN` nên không tải được mẫu chữ viết tay thật trên HuggingFace mà benchmark từng dùng. Trang nguồn được tạo từ **các font viết tay của xưởng** (chữ tiếng Việt, mực tối trên nền trắng, hơi lệch dòng). Đây **không phải chữ viết tay thật**: số liệu dùng để so các cách với nhau, **không so được với con số 94,9 % trước đây**.
- Vì mô hình chậm trên CPU nên chỉ chạy 50 ảnh (nguồn 00–04 × 10 kiểu). Bản hiện tại trên đủ 220 ảnh: F1 96,98 %; trên cùng 50 ảnh: 96,21 %.
- Mô hình: [DiTo97/binarization-segformer-b3](https://huggingface.co/DiTo97/binarization-segformer-b3) (SegFormer-B3, 47 triệu tham số, huấn luyện cho tách chữ khỏi nền tài liệu, nhãn {0: nền, 1: chữ}), chạy theo ô 512 px chồng 64 px.
- Hai cách gắn vào OT-1 v2 (thay hàm `_binarise`):
  - **lọc (veto)**: giữ mực của bản cổ điển chỉ ở chỗ mô hình cũng thấy mực (nới 2 px);
  - **thay thế (replace)**: mặt nạ mực lấy thẳng từ mô hình (xác suất > 0,5).
- Ảnh phóng to cho chữ nhỏ (> 2,5 triệu điểm ảnh) vẫn dùng bản cổ điển.

## 3. Kết quả (50 ảnh)

| Kiểu hư hại | Hiện tại F1 | Lọc F1 | Thay thế F1 |
|---|---|---|---|
| sạch | 98,06 | 98,05 | 93,10 |
| dòng kẻ | 97,82 | 97,94 | 92,62 |
| dòng kẻ cùng màu mực | 97,39 | 97,35 | 93,90 |
| nếp gấp | 97,81 | 97,91 | 94,37 |
| rách | 91,46 | 92,07 | 88,60 |
| nền | 96,36 | 96,37 | 92,89 |
| vết ố | 98,21 | 98,23 | 93,64 |
| độ phân giải thấp | 98,04 | 98,06 | 91,18 |
| trộn nhiều lỗi | 90,03 | 90,05 | 87,79 |
| dòng kẻ khó | 96,89 | 97,26 | 90,79 |
| **Tất cả** | **96,21** (P 96,95, R 95,58) | **96,33** (P 97,20, R 95,56) | **91,89** (P 93,84, R 90,13) |
| Giây / ảnh | 0,46 | 22,2 | 20,0 |

- Cách lọc chỉ cải thiện rõ ở trang rách (+0,6) và dòng kẻ khó (+0,4), nơi bản cổ điển nhận nhầm bóng hoặc mép rách là mực. Các kiểu khác gần như không đổi.
- Cách thay thế làm nét mỏng và đứt (R giảm khoảng 5 điểm). Mô hình được huấn luyện trên ảnh tài liệu in và chép tay cổ, không phải nét bút bi trên thiệp.

## 4. Chi phí chạy

| Cách chạy (2 nhân CPU) | Thời gian / ô 512 px | Một trang A5 (khoảng 12 ô) |
|---|---|---|
| PyTorch fp32 | 0,97 s | khoảng 12 s |
| ONNX fp32 | 0,38 s | khoảng 4,6 s |
| ONNX int8 | 0,46 s (48 MB) | không nhanh hơn |

Máy chủ Render hiện tại có khoảng 200 MB bộ nhớ trống; chỉ riêng mô hình và bộ chạy ONNX đã vượt mức đó. Muốn dùng thì phải chọn một trong ba: nâng gói máy chủ (tốn tiền), chạy ở máy trạm, hoặc tự huấn luyện một mô hình nhỏ. Với mức cải thiện 0,12 điểm, cả ba đều không đáng.

## 5. Hướng đáng làm hơn (chưa làm, cần chủ dự án chọn)

1. **Dữ liệu thật trước tiên.** Có `HF_TOKEN`, hoặc 20–30 ảnh chụp thư tay thật của xưởng đã đánh dấu nét, thì mới biết OT-1 v2 đang thua ở đâu trên chữ viết tay thật. Mọi số liệu ở đây đều trên font.
2. **Sửa đúng hai kiểu yếu nhất bằng cách cổ điển**: trang rách (91,5) và trộn nhiều lỗi (90,0) kém các kiểu khác 6–8 điểm. Kết quả lọc cho thấy lỗi nằm ở bóng và mép rách bị nhận nhầm là mực. Tìm mép rách (cạnh sáng dài, không có độ dày nét) rồi loại trước khi tách mực rẻ hơn nhiều so với một mô hình.
3. **Tự huấn luyện một mô hình nhỏ** (U-Net vài trăm nghìn tham số) trên chính bộ tạo hư hại của benchmark. Cách này chạy được trên Render, nhưng cần GPU để huấn luyện, và vẫn cần dữ liệu thật để kiểm.
4. **Phục dựng quỹ đạo nét** (thứ tự và hướng nét, không chỉ hình nét) là phần các nghiên cứu mới tập trung: khuếch tán ([2607.03422](https://arxiv.org/abs/2607.03422)), tự hồi quy theo thứ tự nét ([2609.02251](https://arxiv.org/pdf/2609.02251)), PEN-Net ([2210.15879](https://arxiv.org/pdf/2210.15879.pdf)), TRACE ([2105.11559](https://arxiv.org/abs/2105.11559v1)), encoder-decoder ([1801.07211](https://arxiv.org/pdf/1801.07211)), chữ Kanji ([2009.04284](https://arxiv.org/abs/2009.04284v1)). Đều cần GPU và dữ liệu nét có thứ tự (online handwriting) của tiếng Việt, mà hiện chưa có. Thứ tự nét hiện đã chốt theo thứ tự đọc (2026-11-29).

Tham khảo về tách chữ khỏi nền:

- [Khảo sát binarization](https://arxiv.org/pdf/2112.02719v4.pdf)
- [Tổng quan MDPI](https://www.mdpi.com/2313-433x/11/5/133)
- [Đánh giá công bằng](https://arxiv.org/pdf/2401.11831)
- [Mạng ba tầng](https://arxiv.org/pdf/2211.16098v4) và [bản 2024](https://arxiv.org/html/2407.04231v1)
- [SBB binarization](https://huggingface.co/SBB/sbb_binarization)
- [robin](https://github.com/masyagin1998/robin)
- [ajgallego](https://github.com/ajgallego/document-image-binarization)

## 6. Tái lập

- Script thí nghiệm (cần torch, transformers và onnxruntime; không có trong `requirements.txt`) được giữ ngoài repo.
- Cách làm: thay `recovery._binarise` bằng hàm ở mục 2 rồi gọi `benchmark_ot1v2.measure("v2", tag)` trên 50 mục đầu của manifest.
- Kết quả thô: `BE/benchmarks/data/ot1v2/results_v2_DL_VETO.json` và `results_v2_DL_REPLACE.json` (thư mục dữ liệu không commit).
