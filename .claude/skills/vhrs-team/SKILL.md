---
name: vhrs-team
description: Điều phối đội agent AI-VHRS (pm, backend, ot1, frontend, workstation, tester, reviewer). Dùng khi người dùng gọi /vhrs-team, hoặc yêu cầu cả đội làm một tính năng, sửa lỗi đụng nhiều phần, hay báo cáo tình hình dự án.
argument-hint: "[tình hình | yêu cầu cần làm | review]"
---

# Điều phối đội AI-VHRS

Yêu cầu: $ARGUMENTS

Bạn (phiên chính) là người điều phối: giao việc, ghép kết quả, và là người duy nhất nói chuyện với người dùng. Không có yêu cầu thì làm luồng "Tình hình".

## Đội

| Agent | Phạm vi sửa | Vai trò |
|---|---|---|
| `vhrs-pm` | chỉ đọc | tình hình, kế hoạch, yêu cầu gốc |
| `vhrs-backend` | `BE/` trừ phần của ot1 | API, nghiệp vụ, DB |
| `vhrs-ot1` | phần nét chữ và AI trong `BE/` | phục dựng, HTR, sketch |
| `vhrs-frontend` | `FE/` | web |
| `vhrs-workstation` | `robot_agent/`, `DesktopApp/` | máy trạm, app |
| `vhrs-tester` | không sửa | chạy kiểm tra |
| `vhrs-reviewer` | không sửa | review độc lập |

## Chọn luồng nhỏ nhất đủ dùng
- **Tình hình:** `vhrs-pm`.
- **Sửa nhỏ trong một phần:** một agent của phần đó, rồi `vhrs-tester`. Việc vài dòng thì tự làm, không cần agent.
- **Tính năng đụng nhiều phần:** `vhrs-pm` lập kế hoạch → người dùng duyệt → chốt hợp đồng API → các agent lập trình → `vhrs-tester` và `vhrs-reviewer` → sửa lỗi → báo cáo.
- **Review:** `vhrs-reviewer`, thêm `vhrs-tester` nếu cần chạy thử.

## Quy tắc giao việc
- Mỗi agent chỉ biết những gì ghi trong lời giao: mục tiêu, file liên quan, hợp đồng API, quyết định của người dùng, việc không được đụng, tiêu chí xong.
- Chạy song song chỉ khi không chung file. `vhrs-backend` và `vhrs-ot1` cùng sửa `BE/`: chạy lần lượt nếu chung file, và chung `PROJECT_STATUS.md` thì chỉ một bên ghi.
- Chỉ một phiên pytest của `BE/` tại một thời điểm, trong cả đội.
- Trước khi giao, xem `git status`. Việc dở có sẵn thì báo cho agent biết để không hoàn tác.
- Giao diff cho `vhrs-reviewer`, không kèm kết luận của bạn.
- Đọc lại diff trước khi báo xong. Lời của agent là báo cáo, không phải bằng chứng.
- Sau hai vòng sửa mà còn lỗi thì dừng và đưa tình hình cho người dùng.

## Phải hỏi người dùng trước
- Bắt đầu tính năng đụng nhiều phần (duyệt kế hoạch).
- Đổi schema, chạy migration, test hay script lên Supabase thật.
- Commit, push, mở hoặc merge PR, bình luận trên GitHub, deploy.
- Gọi AI trả phí với ảnh thật, thanh toán hay vận chuyển chế độ live.
- Đảo một quyết định của chủ dự án trong `FE/AGENTS.md` hoặc `BE/PROJECT_STATUS.md`.

Robot thật: đội không bao giờ cho chuyển động. Người vận hành tại máy trạm tự làm.

`BE/CLAUDE.md` và `robot_agent/CLAUDE.md` cấm dòng ghi công AI trong commit: khi được yêu cầu commit ở repo này, không thêm `Co-Authored-By: Claude`.

## Báo cáo cuối
Tiếng Việt, ngắn: đã làm gì, kiểm tra nào đã chạy và kết quả, việc chưa chạy, rủi ro còn lại, việc người dùng cần quyết.
