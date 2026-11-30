# 10 — Audit bổ sung (2026-11-30): phần chưa audit và code thêm sau mốc audit

Phạm vi: nhánh `BE` tại `f7f607e`. Gồm (1) các phần mà đợt audit 2026-11-27 ghi "chưa đọc" (`00_EXECUTIVE_SUMMARY.md` mục 8) và (2) toàn bộ code thêm sau mốc audit `691f361`: 100 commit, khoảng 7.200 dòng ở `BE/app`, `BE/migrations`, `robot_agent/vhrs_agent` (21 commit của Khoa-213, 13 của DuyNguyen459).

Cách làm: chỉ đọc. Không sửa code, không đổi schema, không commit. Trên Supabase chỉ chạy truy vấn đọc trong giao dịch `read only`. Không gửi lệnh nào tới robot hay cổng thanh toán.

## 1. Kết luận

Không thấy lỗi bảo mật nghiêm trọng mới. Có **2 vấn đề quan trọng**, cả hai nằm trong code tôi viết ngày 2026-11-30 (chế độ bảo trì và công tắc hệ thống), và 8 điểm nhỏ hơn. Hợp đồng API giữa web, DesktopApp và BE khớp ở mức đường dẫn và phương thức; Supabase không có bảng nào lộ qua khoá công khai.

## 2. Phát hiện

| Mã | Mức | Vấn đề | Đề xuất |
|---|---|---|---|
| FU-01 | **Quan trọng** | Chế độ bảo trì mức `all` chặn mọi request đã đăng nhập trừ Admin, kể cả lệnh **PAUSE / STOP robot** mà Technical Staff (`POST /technician/robot-commands`) và Manager (`POST /manager/robots/{id}/robot-commands`) gửi qua máy chủ. Nếu bật bảo trì khi robot đang viết, người vận hành không dừng được robot từ app / web; chỉ còn nút dừng khẩn trên robot và trang máy trạm cục bộ. (`api/deps.py` `_maintenance_gate`) | Cho lệnh dừng (PAUSE, STOP) đi qua cổng bảo trì với mọi vai trò được phép dừng robot. Có thể cho Technical Staff đi qua hẳn ở mức `all` nếu chủ dự án muốn robot đang chạy được làm nốt. |
| FU-02 | **Quan trọng** | Một số công tắc làm **yếu lớp bảo vệ** nhưng không cần nhập lại mật khẩu: `motion_validation_required` (máy chủ tự kiểm quỹ đạo robot trước khi ghi mô phỏng đạt), `max_failed_logins` (lên 20), `lockout_minutes` (xuống 1), `refresh_token_ttl_days` (lên 90), `access_token_ttl_min` (lên 240), bốn giới hạn OTP. Một phiên Admin bị lộ có thể tắt kiểm quỹ đạo hoặc nới khoá đăng nhập mà không cần mật khẩu. (`core/runtime_switches.py`) | Đánh dấu các công tắc này là cần mật khẩu + lý do (như `rate_limit_enabled`). |
| FU-03 | Trung bình | Báo cáo doanh thu của Manager cộng mọi giao dịch `SUCCESS`, **kể cả giao dịch giả lập / sandbox** (`gateway_payload.mode` = `MOCK` / `SANDBOX`). Từ khi Admin đổi được chế độ thanh toán lúc chạy, tiền thật và tiền thử có thể lẫn trong cùng DB. Hiện trên Supabase chỉ có 26 giao dịch `LIVE` qua payOS, chưa bị lẫn. (`services/reports.py`) | Chỉ tính `LIVE` vào doanh thu, hoặc tách cột "giao dịch thử". |
| FU-04 | Thấp | Mã giao dịch payOS = giây hiện tại × 10^6 + số ngẫu nhiên dưới 10^6. Hai giao dịch tạo trong cùng một giây trùng mã với xác suất 1/10^6; nếu trùng, khách gặp lỗi 500 một lần. Đây là nguyên nhân test `test_txn_ids_are_integers_in_the_safe_range_and_distinct` thỉnh thoảng hỏng (200 mã trong cùng giây: khoảng 2%). (`integrations/payos.py` `new_txn_id`) | Thêm bộ đếm tăng dần trong tiến trình, hoặc thử lại khi trùng. |
| FU-05 | Thấp | Công tắc hệ thống được đọc từ DB **đồng bộ** ở lần đọc đầu sau khi khởi động và sau mỗi lần Admin đổi công tắc trên chính tiến trình đó. Một người đọc là middleware `_docs_gate` (async), nên một truy vấn DB chạy trên event loop. Ảnh hưởng: một request chậm thêm vài chục ms. (`core/runtime_switches.py` `_refresh`) | Nạp sẵn lúc khởi động và khi đổi, hoặc gọi qua threadpool ở middleware. |
| FU-06 | Thấp | Thông báo chung có kèm email gửi tuần tự trong một luồng sau khi lưu. Gửi tới nhiều khách có thể chạm giới hạn ngày của nhà cung cấp SMTP; email lỗi được tác vụ nền gửi lại trong 24 giờ. (`services/notifications.broadcast`) | Giới hạn số người nhận email mỗi lần hoặc báo trước trên form. |
| FU-07 | Thấp | Hồ sơ vật tư: cùng một Manager được vừa đo vừa xác nhận (chỉ ghi lại `same_person_as_measurer`, không chặn). (`services/material_profiles.py`) | Giữ nguyên nếu xưởng chỉ có một Manager; nếu không, chặn tự xác nhận. |
| FU-08 | Thấp, có sẵn | Web lưu access token và refresh token trong `localStorage`; một lỗi XSS sẽ lấy được phiên. Đã quét: không có `dangerouslySetInnerHTML`, `innerHTML`, `eval`; địa chỉ `next` sau đăng nhập bị chặn ra ngoài site. | Ghi nhận; đổi sang cookie `HttpOnly` là việc lớn, không làm trước buổi bảo vệ. |
| FU-09 | Thấp | Máy chủ cục bộ của robot agent không kiểm tra header `Host` (DNS rebinding). Tác động hạn chế: các lệnh điều khiển cần phiên đăng nhập, mã đăng nhập từ app dài ít nhất 16 ký tự, mật khẩu và refresh token được app truyền qua biến môi trường, không qua dòng lệnh. | Thêm kiểm tra `Host` thuộc `127.0.0.1` / `localhost`. |
| FU-10 | Ghi nhận | Dòng kẻ và lề của giấy viết thư (giấy kraft, vintage, lavender, hoa hồng) là ước lượng từ ảnh nhà bán (`source = ASSUMED`). Phác thảo đặt chữ lên các dòng đó và robot viết theo phác thảo, nên số sai thì chữ trượt khỏi dòng kẻ trên giấy thật. Đã ghi ở `docs/FE_API_GUIDE.md` 7z-15. | Đo tờ thật và scan trước khi sản xuất trên giấy có dòng kẻ. |

## 3. Đã kiểm và thấy ổn

- **Hợp đồng API**: 245 lời gọi của web (`FE/src`) khớp route và phương thức của BE (2 chỗ máy báo lệch là đường dẫn ghép chuỗi, đã đọc tay, đúng). Các đường dẫn API trong DesktopApp đều có route tương ứng.
- **Route không cần token**: 34 / 377 thao tác. Đều là loại phải công khai: đăng nhập / đăng ký / quên mật khẩu, danh mục và xem trước mẫu chữ, chính sách, xác thực sản phẩm, mô hình 3D robot, webhook của cổng thanh toán và hãng vận chuyển (có chữ ký), route của robot agent (khoá agent ở header), luồng thông báo (token ở query), trình xem 3D (vé tạm).
- **Webhook thanh toán giả lập**: chỉ mở khi `payment_mode = mock` và cho phép thanh toán thử, có chữ ký HMAC.
- **Supabase**: 57 / 57 bảng bật RLS, vai trò `anon` / `authenticated` không được cấp quyền trên bảng hay view nào, kho ảnh khách (`order-inputs`) là kho riêng tư, kho danh mục (`catalog-media`) công khai và chỉ chứa ảnh sản phẩm / mặt giấy / ảnh xem trước.
- **Đường chạy robot (DuyNguyen459, `linear_motion.segments`)**: gộp điểm gần thẳng hàng thành một MoveL; mọi điểm bị gộp vẫn trong 0,05 mm quanh đường thẳng (giới hạn cứng 0,1 mm), phải đi tới, giới hạn tốc độ / gia tốc / độ dài đoạn không đổi. Chưa thử trên robot thật (chính commit đó đã ghi).
- **Nắn bốn góc giấy (DuyNguyen459, `motion.frame.fit_sheet`, 0038)**: điểm đo vẫn qua kiểm tra mặt phẳng (lệch ≤ 1 mm) trước khi nắn; góc lệch > 3 mm bị từ chối và chỉ ra góc đáng ngờ; chỉ xoay và dời, không co giãn.
- **Kho vật tư (0033)**: mọi thay đổi tồn kho đi qua `Ledger.move` có khoá dòng; không chỗ nào khác ghi thẳng `stock_qty`.
- **Biểu đồ robot**: Technical Staff chỉ xem được robot của mình (được giao, hoặc có job đang chạy).
- **Phiên của robot agent (`session_key.py`, đồng đội sửa 2026-11-29)**: mật khẩu và refresh token chỉ ở bộ nhớ / biến môi trường của tiến trình con; mật khẩu bị từ chối một lần thì không gửi lại (tránh khoá tài khoản).
- **DesktopApp**: token lưu bằng `flutter_secure_storage`; mật khẩu chỉ giữ trong bộ nhớ để khởi động agent.
- **Trang xác thực công khai (`/verify/{code}`)**: không trả thông tin khách hay nội dung thư; mã 31^8 tổ hợp; giới hạn 30 lần / phút.
- **Báo cáo**: SQL ghép chuỗi chỉ chèn hằng số; giá trị người dùng đều là tham số; `group` được kiểm trước.
- **Công tắc hệ thống tới tích hợp**: SMS, vận chuyển, cổng thanh toán, nhà cung cấp AI đều đọc cấu hình mỗi lần dùng, nên đổi công tắc có tác dụng ngay (không có đối tượng nào giữ cấu hình từ lúc khởi động, trừ CORS và cảnh báo độ dài JWT_SECRET, không phải công tắc).
- **Test**: BE 1.292 đạt / 5 bỏ qua, robot agent 233 đạt / 3 bỏ qua (Postgres cục bộ, cùng ngày).

## 4. Chưa làm trong đợt này

- Đối chiếu từng trường request / response giữa web và BE (mới đối chiếu đường dẫn và phương thức).
- Phần giao diện của DesktopApp (`DesktopApp/lib`, khoảng 18.300 dòng): mới đọc phần lưu token, mật khẩu và khởi động agent.
- Migration 0002–0032 từng file: thay bằng kiểm trạng thái thật trên Supabase (RLS, quyền) như trên.
- Thân các file test.
- Chạy thật: robot, cổng thanh toán, SMTP, SMS, nhà cung cấp AI; bộ test trên Supabase.

## 5. Đã xử lý (cùng ngày, chủ dự án duyệt "sửa hết đi")

| Mã | Kết quả | Sửa ở đâu |
|---|---|---|
| FU-01 | Đã sửa. Lúc bảo trì, Technical Staff và Manager vẫn gửi được PAUSE / STOP (và xem lại lệnh đó); lệnh khác vẫn bị chặn `503 MAINTENANCE`. Chủ dự án chọn: chỉ cho lệnh dừng đi qua. | `api/deps.py` (`_HALT_ROUTES`, `maintenance_allows`), `api/v1/robot_link.py` |
| FU-02 | Đã sửa. 9 công tắc đăng nhập / OTP / kiểm quỹ đạo cần mật khẩu + lý do. | `core/runtime_switches.py` |
| FU-03 | Đã sửa. Doanh thu chỉ tính tiền thật; giao dịch giả lập / sandbox và hoàn tiền của chúng tách ra `revenue.test_payments_excluded`. | `services/reports.py` |
| FU-04 | Đã sửa trong một tiến trình: mã sau luôn lớn hơn mã trước. Hai tiến trình (nhiều worker) vẫn có xác suất trùng 1/10^6 nếu cùng giây; Render hiện chạy một tiến trình. | `integrations/payos.py` |
| FU-05 | Đã sửa. Nạp công tắc lúc khởi động (threadpool); middleware tài liệu API đọc công tắc qua threadpool. | `main.py` |
| FU-06 | Đã sửa. Thông báo chung có email: tối đa 300 người nhận mỗi lần (giới hạn chọn, không phải số đo), quá thì `422 TOO_MANY_EMAIL_RECIPIENTS`. | `services/admin_system.py` |
| FU-07 | Giữ nguyên theo quyết định của chủ dự án (xưởng có thể chỉ có một Manager); cờ `same_person_as_measurer` vẫn ghi lại. | (không đổi) |
| FU-08 | Chưa sửa: đổi sang cookie `HttpOnly` là thay đổi lớn ở cả BE và web. | (không đổi) |
| FU-09 | Đã sửa. Máy trạm chỉ trả lời `localhost`, địa chỉ IP, hoặc tên trong `allowed_hosts` của `agent.json` (`421 HOST_NOT_ALLOWED`). | `robot_agent/vhrs_agent/server.py` |
| FU-10 | Có đường sửa: Manager nhập lề và dòng kẻ đo trên tờ thật (`writing` khi thêm / sửa giấy, `source = MEASURED`; form vùng viết của 0040); dữ liệu hiện có vẫn là ước lượng cho tới khi đo. | `services/manager_catalog.py` |

Test: `tests/test_paper_sheet_and_forms.py` (FU-01, 02, 04, 06), `tests/test_api_admin_reports.py` (FU-03), `robot_agent/tests/test_server_api.py` (FU-09). Chạy trên Postgres cục bộ; chưa chạy trên Supabase.
