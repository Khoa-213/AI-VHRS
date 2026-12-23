# AI Playbook – cách làm việc trên dự án AI-VHRS (BE)

> Dành cho **mọi AI agent** (và người dùng Claude trên máy khác) tham gia dự án. Đây là bộ "kỹ năng" đã được kiểm chứng trong
> các phase trước: bám theo để làm nhanh, ít lỗi, không lan man. **Có kỹ năng/bài học mới thì bổ sung thẳng vào file này
> (mục 8) trong cùng lượt làm việc.** Trạng thái dự án nằm ở `PROJECT_STATUS.md`; hợp đồng API cho FE ở `docs/FE_API_GUIDE.md`.

## 0. Bắt đầu mỗi phiên (5 phút, bắt buộc)

1. Đọc `PROJECT_STATUS.md` (đang ở phase nào, việc chờ ai, giả định chưa xác nhận) và file này.
2. `git status`, `git log --oneline -10`, nhánh hiện tại (làm trên nhánh `BE`).
3. Có `BE/.env` chưa? (không in nội dung). Thiếu → xin chủ dự án, **không** giả lập dữ liệu.
4. Cần luật nghiệp vụ/ý nghĩa mã BR/FR/UC/MSG/LI? Đọc `docs/source/README.md` (bản chép Report 1–3 + danh sách FR bản 2, kèm bảng "đã override" và "điểm còn mơ hồ") và `grep -rn "BR-xx" docs/source` **trước khi hỏi chủ dự án**.
5. Muốn biết code đang có gì: đọc `PROJECT_STATUS.md` mục 4 rồi mở đúng file; không quét cả repo.
6. Nếu yêu cầu của người dùng mâu thuẫn với file này hoặc `PROJECT_STATUS.md` mục 5 (quyết định đã chốt) → nêu rõ mâu thuẫn và hỏi, đừng âm thầm đổi.

## 1. Luật không thương lượng

- Giao tiếp **tiếng Việt**, giữ thuật ngữ kỹ thuật tiếng Anh. Báo cáo trung thực: cái gì **đã chạy**, cái gì **chưa chạy**, cái gì **không chắc**.
- **Chỉ làm `BE/`.** Không sửa `FE/`, `Mobile/`, root repo (trừ khi được yêu cầu rõ).
- **Kết nối robot thật (SDK Fairino, Robot Agent, serial/IoT) thuộc phạm vi BE nhưng CHƯA làm: chỉ làm khi chủ dự án yêu cầu rõ.** Mặc định chừa lại, làm các luồng tương tác với web app trước. Trong lúc chưa kết nối: không gọi SDK/serial/lệnh chuyển động, kết quả mô phỏng và dữ liệu lực/tiến độ do client báo lên (hoặc nhập thủ công) và BE chỉ ghi nhận. Cổng thanh toán/vận chuyển dùng adapter **MOCK** có `mode=MOCK`; không bao giờ trình bày mô phỏng như thao tác thật.
- **Dữ liệu phải thật**: dữ liệu mẫu seed thẳng vào Supabase bằng script idempotent; không hard-code dữ liệu giả trong code. AI là AI thật (xem `services/stroke_ai/`), không giả vờ.
- Admin = quản trị hệ thống (không đụng đơn/giá/sản xuất); Manager = đơn/sản xuất/giá/vật tư.
- **Không đổi schema/migration, không chạy lệnh DB phá huỷ khi chưa được duyệt.** Cần đổi → nêu giới hạn hiện tại, SQL đề xuất, ảnh hưởng, cách rollback.
- **Không commit/push khi chưa được yêu cầu.** Không `git push --force` lên nhánh dùng chung (`main`, `BE`) – làm hỏng người khác; hệ thống cũng sẽ chặn. **Không thêm dòng `Co-Authored-By: Claude`** (hay chữ ký AI) vào commit/PR: chủ dự án không muốn "claude" xuất hiện là contributor.
- **Không in/commit secret** (`.env`, `service_role` key, mật khẩu). Nếu người dùng dán secret vào chat: ghi vào `.env`, đừng nhắc lại, và nhắc họ xoay key.
- Không xoá/đổi tên chức năng hay field đang chạy; ưu tiên mở rộng; không đổi stack; không refactor ngoài phạm vi.

## 2. Quy trình mỗi phase / tính năng

`READ → AUDIT → COMPARE → PROPOSE → ASK → CONFIRM → CODE → TEST → REVIEW → REPORT → CẬP NHẬT TÀI LIỆU`

1. **Trước khi code phase mới:** trình bày kế hoạch (phạm vi FR/UC/BR, endpoint, entity, file sẽ đổi, test, tiêu chí hoàn thành, giả định) và **chờ chủ dự án "duyệt"**. Khi người dùng đã giao toàn quyền trong phạm vi một phase ("cứ làm cái hợp lý") thì làm theo mặc định khuyến nghị nhưng **ghi rõ mọi giả định**.
2. Gặp mơ hồ: dừng phần bị ảnh hưởng và hỏi bằng 2 phương án + khuyến nghị + tác động. Đừng im lặng quyết định chuyện lớn.
3. **Định nghĩa "xong"** (tất cả phải đạt, xem skill S06–S07): code chạy · test mới viết · **test chạy trên Supabase thật và pass** · toàn bộ suite không hồi quy · tài liệu cập nhật (S14) · báo cáo trung thực (S15).
4. Chạy test nặng ở **nền** (`run_in_background`), không poll; làm việc khác không đụng DB trong lúc chờ.

## 3. Bộ kỹ năng (skill cards)

### S01 · DB là nguồn sự thật – đọc schema và trigger trước khi code
Đọc `migrations/sql/AI-VHRS_database_postgresql.sql` + `versions/0002_fixes.py` (trigger `fn_order_state_guard` bản mới nhất ở 0002) **trước** khi viết service. Nhiều luật đã nằm trong DB (CHECK, EXCLUDE, unique index một phần, trigger). Đừng tái cài đặt; hãy dựa vào đó và viết test chứng minh DB chặn.
*Ví dụ:* `ex_job_robot_overlap` (không trùng lịch robot), `ux_payments_one_success_per_type`, `chk_orders_privacy_before_quote`.

### S02 · Đổi trạng thái đơn = UPDATE + `set_actor`, để trigger phán
Service chỉ gán `order.order_status = ...`, `session.flush()`; lỗi `P0409` tự thành 409 `STATE_CONFLICT`. **Gọi `set_actor(session, account_id, reason)` ngay trước mỗi UPDATE đổi trạng thái** (GUC chỉ sống trong 1 transaction: gọi lại sau mỗi `commit`). Trigger có ràng buộc ghép (ví dụ cọc thành công phải đổi `order_status=CONFIRMED` **và** `production_status=PENDING_SCHEDULE` trong cùng một UPDATE). Ghi đè cùng trạng thái là no-op nên phải tự chặn bằng 409. Trạng thái báo giá/job không có trigger → service tự kiểm tra và có test.

### S03 · Lỗi làm rollback cả request – cái cần giữ phải `commit` trước khi `raise`
`get_session` rollback khi có exception. Việc đáng giữ dù request thất bại (đánh dấu báo giá hết hạn, audit `PAYMENT_MISMATCH`) phải `session.commit()` rồi mới `raise AppError`. Đã dính 2 lần (Phase 3). Sau `commit`, khoá `FOR UPDATE` và `set_actor` đều mất: lấy lại nếu còn ghi tiếp.

### S04 · Phân quyền: token → vai trò → ma trận, và 403 vs 404
**Mọi route phải có quy tắc trong `tests/test_permission_matrix.py::RULES`** (route mới không khai báo sẽ làm test đỏ). Vai trò luôn lấy từ DB theo token, không tin claim trong token. Manager chỉ đọc đơn/duyệt giá/quản trị xưởng; ghi trên đơn là của Staff. Sau khi thêm/đổi endpoint: cập nhật RULES + bảng quyền trong `docs/FE_API_GUIDE.md`.

Sai vai trò → 403 (`require_roles`). Đúng vai trò nhưng bản ghi không phải của mình → **404** (không lộ tồn tại). Staff: `WorkshopAccess.order(...)`; khách: `get_owned`. Mọi endpoint mới phải có test cho: 401, 403 (4 vai trò còn lại), 404 (người khác), thành công.

### S05 · Tiền, số thập phân, JSON
Tiền = VND số nguyên, làm tròn 100đ; **cọc làm tròn LÊN** (`payment_rules.resolve_deposit`). API trả Decimal dạng chuỗi. `Decimal`/`Enum` **không** tự serialize vào JSONB (audit, `discount_tiers`): đổi sang `str`/`.value`/số trước (`manager_catalog._plain`). Pricing Engine là hàm thuần (`services/pricing.py`) – đừng tính giá ở chỗ khác.

### S06 · Kiểm chứng trên Supabase thật (bắt buộc sau khi code xong)
```bash
cd BE && source .venv/bin/activate
python -m pytest tests/test_<file>.py -q -p no:cacheprovider      # file mới trước
python -m pytest -q -p no:cacheprovider                           # rồi TOÀN BỘ suite (≥15 phút → chạy nền)
```
Test chạy bằng `TestClient` nhưng nói chuyện với DB Supabase thật, trigger thật, AI thật, PDF thật; chỉ Storage dùng `InMemoryStorage` (trừ `test_storage_live.py`). Sau khi chạy: kiểm tra DB **không còn** bản ghi `pytest_*` và cấu hình thật (bảng giá active, `order_types_enabled`) còn nguyên. Ngoài test, thử vài lệnh gọi API thật qua Swagger/`TestClient` bằng tài khoản demo khi đổi hành vi quan trọng. Nếu **không chạy được** (thiếu `.env`, mất mạng) phải nói rõ là chưa kiểm chứng, không viết "đã pass".

### S07 · Thiết kế test trên DB dùng chung
- Mọi dữ liệu test mang tiền tố `pytest_` (email `pytest_*@example.com`, mã `pytest_*`) để `conftest._cleanup` xoá. **Thêm bảng mới ⇒ cập nhật `_cleanup`.** Bảng tham chiếu `orders` **không cascade** (ví dụ `payments`, `production_jobs`) phải xoá **trước** `orders`; robot/pricing test xoá sau job.
- Test nào đổi cấu hình toàn cục (bảng giá active, `system_settings`) phải có fixture **khôi phục** (xem `pricing_guard`); `_cleanup` còn tự kích hoạt lại phiên bản thật.
- **Không chạy 2 phiên pytest song song** trên cùng DB (cleanup đầu/cuối phiên xoá dữ liệu của nhau). **Ngoại lệ duy nhất (chủ dự án duyệt 2026-11-21, T2):** `scripts/run_tests_sharded.py` chạy các nhóm (shard) cùng lúc; mỗi nhóm có tiền tố riêng `pytest_s<k>_` và chỉ dọn tiền tố của mình, bộ chạy giữ khoá suite suốt lượt nên `pytest` thường không chen vào được (và ngược lại). Toàn suite Supabase: dùng bộ chạy này (~65 phút) thay `python -m pytest -q` (~2 giờ).
- Mỗi test tạo robot/kỹ thuật viên riêng để không đụng robot/người thật và không xung đột nhau.
- Mỗi tính năng cần: unit (luật thuần) + API + phân quyền + chuyển trạng thái + validation + idempotency/đồng thời (dùng nhiều `TestClient` trong `ThreadPoolExecutor`).
- Giả lập thời gian bằng cách sửa cột trong DB (ví dụ `valid_until` về quá khứ), không `sleep`.
- Test mô phỏng bước của phase sau (Technical Staff…) bằng `UPDATE` hợp lệ trực tiếp vào DB, ghi chú rõ lý do.

### S08 · Adapter tích hợp có nhãn MOCK
Cổng ngoài (thanh toán, vận chuyển, email, SMS) đi qua một "port" trong `integrations/` + adapter MOCK. Mọi output mang `mode="MOCK"`; kết quả tới hệ thống **qua cùng đường như bản thật** (ví dụ webhook ký HMAC, idempotent theo `(gateway, gateway_txn_id)`; nút mock chỉ phát lại webhook ấy). Khi thêm cổng thật: chỉ thêm adapter + khoá riêng, không đổi nghiệp vụ.

### S09 · Audit và thông báo
Mọi thay đổi quan trọng gọi `services.audit.record(actor_id, action, entity_type, entity_id, old, new, reason, ip)`; `actor_id=None` cho hệ thống. Thông báo gọi `services.notifications.notify(...)` (hiện chỉ log; Phase 4 gửi thật) – giữ nguyên chữ ký để sau không phải sửa chỗ gọi.

### S10 · Lớp ORM và Pydantic – các bẫy đã gặp
- Cột Postgres `ENUM` phải khai bằng `ENUM(..., name=..., create_type=False)` trong ORM (psycopg3 không tự ép `varchar` → enum khi INSERT/UPDATE).
- Cột `GENERATED` (`quotations.final_total`, `adjustment_pct`): khai `FetchedValue`, **không bao giờ set**, `refresh()` sau khi ghi.
- PATCH: `model_dump(exclude_unset=True)` vẫn chứa giá trị `null` người dùng gửi; quy ước dự án: **`null` = không đổi** (`_apply` bỏ qua `None`). Muốn xoá chuỗi → gửi `""`.
- Gán `out.options = [dict…]` sau `model_validate` gây `PydanticSerializationUnexpectedValue`: dựng đúng model con.
- Python 3.11 (Docker) vs 3.14 (local): method tên `list` che builtin trong annotation → dùng `from __future__ import annotations`.
- FastAPI `Query(alias="status")` cho tham số trùng tên builtin/biến.

### S11 · Seed dữ liệu thật
`scripts/seed_workshop_data.py`: `ON CONFLICT DO NOTHING`, có `--dry-run` (rollback), chạy 2 lần không ghi gì thêm, không ghi đè thứ Manager đã sửa. Thêm dữ liệu khởi điểm → ghi giả định ở đầu script **và** mục 8 của `PROJECT_STATUS.md`.

### S12 · Git hygiene
Chỉ commit khi được yêu cầu; commit thông điệp tiếng Anh `feat:/fix:/docs:` mô tả phạm vi, **không** thêm trailer AI. Không `git add -A` bừa (tránh `.env`, `.vscode/`). Không viết lại lịch sử đã đẩy lên `origin`; nếu lỡ lệnh `--force` cần thiết thì tạo nhánh backup trước, dùng `--force-with-lease=<ref>:<sha>` và hỏi chủ dự án. Mọi thay đổi trên GitHub phải **không bắt đồng đội chạy thêm lệnh**: nếu lỡ làm thì khôi phục về đúng SHA cũ.

### S13 · Hỏi người dùng đúng lúc
Hỏi khi: đổi schema, thiếu secret/tài liệu nguồn, quy tắc nghiệp vụ mơ hồ ảnh hưởng tiền/trạng thái, hành động không thể hoàn tác. **Không** hỏi khi có mặc định hợp lý: chọn, làm, và ghi vào danh sách giả định. Câu hỏi gồm 2 phương án + khuyến nghị + tác động.

### S14 · Đồng bộ tài liệu sau mỗi thay đổi (không được quên)
Sau khi code xong, cập nhật **trong cùng lượt**:
1. `PROJECT_STATUS.md`: mục 1 (trạng thái/ngày), 3 (bảng phase), 6 (kết quả test thật), 7 (dữ liệu DB nếu đổi), 8 (giả định mới), 9 (changelog), 10 (việc kế tiếp).
2. `docs/FE_API_GUIDE.md` nếu endpoint/field/luồng/mã lỗi đổi (FE đọc file này). Swagger: mỗi endpoint phải có `summary` tiếng Việt kèm mã FR/UC.
3. `README.md` (kiến trúc/lệnh chạy) nếu có đổi.
4. File này nếu rút ra kỹ năng/bài học mới (mục 8).
5. Bộ nhớ riêng của AI (nếu có) chỉ ghi điều **không** suy ra được từ repo.

### S15 · Mẫu báo cáo cuối phase (trung thực)
Yêu cầu đã làm · file tạo/sửa · test đã chạy + kết quả (số passed/failed, môi trường) · test **chưa** chạy · giới hạn · việc tồn · giả định cần xác nhận · việc người dùng cần làm. Không nói "hoàn hảo/không lỗi"; nói "đã kiểm chứng X bằng Y".

### S16 · Môi trường và công cụ
- Chạy lệnh trong `BE/` (uvicorn, pytest, alembic, seed). Từ thư mục gốc repo sẽ lỗi `No module named 'app'`.
- venv: `BE/.venv` (Linux: `source .venv/bin/activate`; Windows: `.venv/Scripts/python.exe`). Python 3.14 local, 3.11 khi deploy: tránh cú pháp/thư viện chỉ có ở bản mới.
- Heredoc có dấu nháy trên Windows/Git Bash dễ lỗi: dùng công cụ ghi file thay vì `cat <<`.
- Test nặng (Supabase pooler; DB chuyển từ Tokyo sang Singapore ngày 2026-11-19, số "~1 giây/lệnh gọi" đo khi còn ở Tokyo) → chạy nền, kiên nhẫn; đừng chạy lại cả suite vì một lỗi nhỏ: sửa rồi chạy riêng test đó, cuối cùng mới chạy toàn bộ.
- Xem route thật: `python -c "from app.main import app; print(sorted(app.openapi()['paths']))"` (không cần DB).

### S17 · Khi test fail
Đọc lỗi → xác định là **lỗi code** hay **lỗi test** (sai giả định). Lỗi code: sửa gốc, thêm test chặn tái diễn, ghi vào mục 8 nếu là bài học. Không "sửa" bằng cách nới lỏng assert; không xoá test. Test xung đột dữ liệu thật → dừng và hỏi.

## 4. Checklist trước khi nói "xong"

- [ ] Kế hoạch đã được duyệt (hoặc có uỷ quyền rõ ràng) và giả định đã ghi.
- [ ] Không đụng `FE/`, `Mobile/`, secret, schema (hoặc đã được duyệt).
- [ ] Endpoint mới có `summary` + mã lỗi `responses`; schema Pydantic tách khỏi ORM.
- [ ] Test: unit + API + phân quyền + trạng thái + validation (+ đồng thời nếu có tiền/trạng thái).
- [ ] Chạy trên Supabase thật: file mới pass, **toàn bộ suite pass**, DB sạch `pytest_*`, cấu hình thật nguyên vẹn.
- [ ] `PROJECT_STATUS.md`, `docs/FE_API_GUIDE.md`, README cập nhật.
- [ ] Báo cáo: đã chạy / chưa chạy / giả định / việc người dùng cần làm. Chưa commit nếu chưa được yêu cầu.

## 5. Bản đồ nhanh "muốn làm X thì sửa ở đâu"

| Muốn | Đụng vào |
|---|---|
| Thêm endpoint | `api/v1/<nhóm>.py` (route mỏng) + `api/*schemas.py` + `services/<nhóm>.py` + đăng ký trong `main.py` (và `TAGS`) |
| Luật nghiệp vụ thuần | `domain/*.py` (+ `tests/test_*rules.py`, không cần DB) |
| Truy vấn mới | `repositories/*.py` |
| Cột/bảng mới đã có trong DB | `models/*.py` (ORM chỉ ánh xạ; **không** tạo schema ở đây) |
| Dữ liệu khởi điểm | `scripts/seed_workshop_data.py` |
| Cổng ngoài | `integrations/` (port + adapter MOCK) |
| Thông báo | `services/notifications.py` (hook) |
| Test | `tests/test_api_*.py`; dọn dữ liệu ở `tests/conftest.py::_cleanup` |

## 6. Các luồng cốt lõi để nhớ

`DRAFT → SUBMITTED → ACCEPTED → (phác thảo → báo giá → gửi) → AWAITING_PRIVACY → QUOTED → AWAITING_DEPOSIT → CONFIRMED (+PENDING_SCHEDULE) → SCHEDULED → … (Phase 4) …`
Chi tiết, sơ đồ và endpoint từng bước: `docs/FE_API_GUIDE.md` mục 4–7.

## 7. Điều AI thường làm sai ở dự án này (tránh)

1. Quên cập nhật `PROJECT_STATUS.md`/`FE_API_GUIDE.md` sau khi code → người sau mất phương hướng.
2. Chạy lệnh ở thư mục sai (gốc repo thay vì `BE/`).
3. Tự commit/push, thêm trailer Co-Authored-By, `--force` lên nhánh chung.
4. Báo "pass" khi mới chạy test không-DB hoặc mới chạy một phần.
5. Thêm bảng/cột tham chiếu `orders` mà quên cập nhật `_cleanup` → test sau lỗi FK, rác DB thật.
6. Raise lỗi sau khi đã đổi dữ liệu cần giữ (S03).
7. Hard-code dữ liệu mẫu trong code thay vì seed (S11).
8. Mô phỏng thanh toán/robot mà không gắn nhãn `MOCK`.

## 8. Nhật ký kỹ năng & bài học bổ sung (thêm vào cuối, mới nhất ở dưới)

> Mẫu: `### YYYY-MM-DD · Tên ngắn` — **Bối cảnh** (chuyện gì xảy ra) · **Cách làm đúng** · **Lệnh/đoạn code mẫu nếu có**. Nếu đủ quan trọng thì nâng lên thành skill card ở mục 3.

### 2026-10-17 · Test trên DB dùng chung làm lộ dữ liệu test cho người dùng thật
**Bối cảnh:** danh mục test (giấy/bút/mẫu chữ `pytest_*`) công khai trong lúc suite chạy; một khách thật đặt đơn bằng bút test; bước dọn cuối vi phạm khoá ngoại và **cả `_cleanup` bị huỷ** (để lại 303 tài khoản + hàng trăm đơn test). Ngoài ra chạy 2 phiên pytest chồng nhau làm mất setting `order_types_enabled` và làm đỏ 25 test. **Cách làm đúng:** (1) không bao giờ chạy hai pytest cùng lúc, kể cả một lệnh `-k` nhỏ (fixture session autouse vẫn dọn DB); (2) `_cleanup` đổi tên + tắt (`orphan_…`) mọi mục danh mục test còn được đơn thật tham chiếu thay vì xoá; (3) khuyến nghị dùng **dự án Supabase riêng cho test**; (4) sau mỗi lần chạy kiểm tra DB: không còn `pytest_*`, `order_types_enabled` còn đủ.

### 2026-10-16 · Hết hạn báo giá bị rollback (Phase 3)
**Bối cảnh:** `expire_if_overdue` đổi báo giá sang `EXPIRED` rồi API trả 409; rollback của request xoá mất việc hết hạn. **Cách làm đúng:** `expire_and_persist` (commit rồi mới raise); xem S03.

### 2026-10-16 · Audit bảo mật bị mất khi trả 422 (Phase 3)
**Bối cảnh:** `PAYMENT_MISMATCH` (số tiền/mã đơn sai trong webhook đã ký) được ghi audit rồi raise → mất. **Cách làm đúng:** `session.commit()` trước `raise` cho mọi audit về sự kiện đáng ngờ.

### 2026-10-16 · Test thanh toán/lập lịch cần dọn bảng không cascade
**Bối cảnh:** `payments`, `production_jobs` tham chiếu `orders` không `ON DELETE CASCADE` → xoá đơn test lỗi FK. **Cách làm đúng:** xoá chúng trước trong `_cleanup`, rồi robot/pricing test (S07).

### 2026-10-16 · Đổi bảng giá trong test phải trả lại bản thật
**Bối cảnh:** `POST /manager/pricing-config` tắt phiên bản thật, bật phiên bản mới. **Cách làm đúng:** fixture `pricing_guard` + `_cleanup` xoá phiên bản do tài khoản test tạo và bật lại phiên bản lớn nhất còn lại.

### 2026-10-16 · Git: không viết lại lịch sử chung
**Bối cảnh:** muốn gỡ dòng `Co-Authored-By` khỏi commit đã vào `main`. **Cách làm đúng:** đánh giá ảnh hưởng đồng đội trước; nếu chỉ lỡ đẩy `--force` lên `BE`, khôi phục lại đúng SHA cũ bằng `--force-with-lease=BE:<sha mới>` để không ai phải chạy thêm lệnh; chủ dự án quyết định có viết lại `main` hay không.

### 2026-10-18 · Bảng mới tham chiếu robot/tài khoản mà không cascade (Phase 4a)
**Bối cảnh:** `incidents` tham chiếu `robots` và `accounts` không `ON DELETE CASCADE` (còn `calibrations`, `job_events` thì cascade theo job); `job_events.incident_id` lại trỏ ngược tới `incidents`. Xoá robot/tài khoản test mà không xoá `incidents` trước sẽ vi phạm khoá ngoại và huỷ cả `_cleanup`. **Cách làm đúng:** thứ tự dọn là jobs (kéo theo `job_events`, `calibrations`) → `incidents` (theo `reported_by` hoặc robot test, kèm audit `entity_type='incident'`) → robots → accounts. Thêm bảng mới ⇒ đọc `ON DELETE` của nó trước khi sửa `_cleanup` (S07).

### 2026-10-18 · Kiểm tra test có thật sự bắt lỗi (kiểm tra đột biến, rẻ)
**Bối cảnh:** bộ test mới pass ngay lần đầu; pass ngay không chứng minh test có giá trị. **Cách làm đúng:** với luật quan trọng (ở đây BR-19), tạm bỏ một dòng bảo vệ trong code (ví dụ `sed -i`), chạy đúng test liên quan, thấy nó **đỏ**, rồi khôi phục (`cp` bản sao lưu) và kiểm tra bằng `grep` rằng dòng bảo vệ đã về. Không để code đột biến lại trong working tree.

### 2026-10-18 · Ngắt pytest bằng SIGINT, không SIGKILL
**Bối cảnh:** phải dừng suite đang chạy trên Supabase thật. **Cách làm đúng:** gửi `kill -INT` tới tiến trình `python -m pytest` thật (không phải shell bọc ngoài: `pgrep -f "^\.venv/bin/python -m pytest"`), để fixture cuối phiên chạy `_cleanup` và trả `order_types_enabled`; sau đó kiểm tra DB không còn `pytest_*`, bảng giá thật còn đúng 1 bản active, `order_types_enabled` còn đủ.

### 2026-10-18 · Codespace dừng giữa lúc chạy test ⇒ DB dùng chung bị bỏ dở
**Bối cảnh:** phiên làm việc kết thúc khi suite đang chạy trên Supabase. Dọn dẹp cuối phiên không chạy: còn 167 tài khoản + 60 đơn + 51 mục danh mục `pytest_*`, và **`system_settings.order_types_enabled` bị mất** (suite xoá nó lúc chạy), nghĩa là khách thật có thể đặt loại đơn R&D OT-2 đang bị tắt. Log nằm trong thư mục tạm cũng mất theo. **Cách làm đúng:** (1) việc đầu tiên của phiên mới, trước mọi việc khác, nếu nghi suite từng bị cắt ngang: chạy `.venv/bin/python scripts/recover_after_interrupted_tests.py` (khôi phục setting + `_cleanup`, in số liệu kiểm tra); (2) không báo "test đã chạy xong" khi chỉ có tiến trình nền "đã dừng"; (3) chỉ bắt đầu một lần chạy dài khi biết người dùng còn ở đó, và nói rõ rủi ro này.

### 2026-10-18 · Dữ liệu test còn sót làm lệch test khác trong cùng một phiên (robot cho gợi ý lịch)
**Bối cảnh:** `test_queue_suggestion_and_schedule_validation` pass khi chạy riêng nhưng đỏ ở đúng ~31% mỗi lần chạy cả suite (`assert 188 in [46, 179, 180, 181, 182]`). Gợi ý lịch của Manager chỉ trả tối đa 5 robot (`MAX_SUGGESTIONS`), cùng giờ rảnh thì xếp theo id nhỏ; fixture `robot` để robot test `AVAILABLE` tới hết phiên (dữ liệu test chỉ xoá lúc bắt đầu/kết thúc phiên), và các test Phase 4b thêm đủ robot rảnh để robot của test này bị cắt. **Cách làm đúng:** (1) fixture tạo dữ liệu "dùng chung toàn cục" (robot, giấy, bút...) phải trả về trạng thái trung tính sau mỗi test (`yield` + `update ... status='MAINTENANCE'`), không chờ `_cleanup`; (2) test phụ thuộc vào "tập hợp toàn bộ X trong DB" dễ vỡ khi thêm test ở file khác — thêm test mới thì chạy cả suite; (3) khi chạy cả suite để tìm lỗi lẻ, **lưu toàn bộ log vào file** (`-v --tb=long > file`), đừng `| tail -40`: traceback nằm cuối phiên và chỉ cần một lần chạy để biết nguyên nhân.

### 2026-10-22 · Vận đơn/incidents không cascade; mã vận đơn trong fake phải duy nhất (Phase 4c-2)
**Bối cảnh:** `shipments` tham chiếu `orders` không `ON DELETE CASCADE`; fake GHN trả cùng một mã vận đơn ở nhiều test làm vỡ unique `(carrier, waybill_code)` (lỗi chung `409 CONFLICT`, khó đoán nguyên nhân). **Cách làm đúng:** `_cleanup` xoá `shipments` (và audit `entity_type='shipment'`) **trước** payments/orders/robots/accounts; fake của hãng nhận tham số mã và test dùng uuid riêng cho mỗi lần.

### 2026-10-22 · Cổng thật mở thêm cửa: đóng cửa webhook mô phỏng
**Bối cảnh:** webhook thanh toán mô phỏng không cần chữ ký hợp lệ của cổng thật; để mở khi `PAYMENT_MODE=sandbox|live` thì ai biết mã giao dịch cũng "trả tiền" được. **Cách làm đúng:** khi thêm adapter thật, rà mọi đường vào MOCK và tắt chúng ở chế độ thật (`MOCK_WEBHOOK_DISABLED`, `mock-event` chỉ cho vận đơn MOCK), kèm test. Callback "tiền về" cho giao dịch đã huỷ không được xác nhận đơn: ghi `needs_refund` + `PAYMENT_ORPHAN` và vẫn trả cổng "đã nhận".

### 2026-10-22 · Adapter chưa chạy với bên thật phải tự nói thẳng
**Bối cảnh:** tài liệu VNPay/MoMo/GHN/GHTK không truy cập được lúc viết; test chỉ chứng minh adapter nhất quán với chính nó (HTTP giả `MockTransport`). **Cách làm đúng:** mỗi adapter có ghi chú "VERIFICATION STATUS" liệt kê điều phải xác nhận ở lần chạy sandbox đầu; báo cáo cuối phase ghi rõ "chưa chạy với bên thật"; mặc định giữ mock.

### 2026-10-22 · Chạy nhanh bằng Postgres Docker cục bộ
**Bối cảnh:** Supabase ở Tokyo ~1 s/truy vấn, suite ~70 phút và Codespace tự tắt sau 30 phút im lặng. **Cách làm đúng:** vòng lặp sửa-chạy dùng Postgres Docker cục bộ (chạy migration lên đó, đặt `DATABASE_URL`/`JWT_SECRET` trong môi trường, không sửa `.env`): 476 test trong ~2m20s. Vẫn chạy toàn suite trên Supabase khi chủ dự án ở lại, trước khi báo "đã kiểm chứng" (S06).

### 2026-10-22 · Mọi phiên pytest đều dọn `pytest_*`, kể cả test thuần; cổng thật chặn IP nước ngoài
**Bối cảnh:** khi đang giữ một đơn `pytest_` sống để chủ dự án trả tiền thật qua VNPay sandbox, tôi chạy thêm một lệnh pytest (test thuần, không DB): fixture `_cleanup` của `conftest.py` vẫn chạy và xoá đơn đang dùng, làm mất giao dịch giữa chừng. Ngoài ra `sandbox.vnpayment.vn/merchant_webapi` (API truy vấn) `ConnectTimeout` từ Codespace và Render dù trang thanh toán và IPN vẫn chạy. **Cách làm đúng:** (1) khi cần giữ dữ liệu `pytest_` sống cho thử nghiệm tương tác, không chạy bất kỳ phiên pytest nào khác cho tới khi xong; (2) thử cổng thật bằng một test tạm in `pay_url` rồi chờ DB đổi trạng thái (quy trình ở `PROJECT_STATUS.md` 10.0), xoá file tạm sau đó; (3) đừng giả định BE gọi ra được API của cổng từ nước ngoài: coi IPN là đường chính, truy vấn ngược là dự phòng, và hỏi nhà cung cấp về whitelist IP; (4) mọi lỗi gọi cổng phải ghi log nguyên nhân (đã có trong `vnpay.py`, `momo.py`).

### 2026-10-22 · Thêm một loại bản ghi mà CHECK cũ không cho phép; số migration bị trùng
**Bối cảnh:** thẻ đơn hàng là một tin nhắn không chữ, không ảnh, nhưng `chk_message_not_empty` bắt "có chữ hoặc có ảnh": chỉ thêm cột `kind` thì chèn thẻ sẽ vỡ ở DB, không ở code. Ngoài ra bản đặc tả đề nghị "migration 0005" trong khi 0005 đã dùng cho payOS. **Cách làm đúng:** khi thêm một biến thể bản ghi mới, đọc mọi `CHECK` và chỉ mục của bảng (`pg_constraint`) trước, nới ràng buộc trong cùng migration và ghi rõ downgrade sẽ xoá gì; luôn lấy số migration kế tiếp từ `alembic current`/thư mục `versions`, không tin số trong đặc tả. Test chung DB: số đếm toàn cục (tin chưa đọc của Staff gồm cả đơn "chưa ai nhận" của test khác) phải so theo chênh lệch, không so giá trị tuyệt đối; và một `TestClient` không dùng chung giữa các luồng (mỗi luồng một client).

### 2026-10-22 · Kiểm toán BE: bốn lớp lỗi "hai request cùng lúc" và cách bắt từng lớp
**Bối cảnh:** kiểm toán chỉ-đọc tìm ra hai lỗi P1 và hai rủi ro P2, tất cả đều chỉ lộ khi có hai request song song (chạy test tuần tự không bao giờ thấy). **Bài học:**
1. **Mỗi tài nguyên "không được trùng" cần ràng buộc DB của riêng nó** (`EXCLUDE USING gist`): kiểm trong service rồi mới chèn chỉ an toàn khi các request cùng khoá một hàng. Robot có khoá hàng và ràng buộc; technician chỉ có kiểm service nên hai robot khác nhau cùng một technician lọt qua (8/8 lần). Khi thêm một loại tài nguyên mới thì thêm cả ràng buộc.
2. **Đọc trước rồi khoá thì phải đọc lại sau khi khoá.** `session` dùng `expire_on_commit=False` và `with_for_update` không làm mới đối tượng đã nạp, nên kiểm tra trạng thái dựa trên giá trị cũ. Luôn `session.refresh(obj)` ngay sau khi khoá rồi mới kiểm trạng thái (mẫu có sẵn: `DeliveryService._lock`, `AcceptanceService._lock`). Trigger DB không cứu được khi chuyển trạng thái đó hợp lệ (CONFIRMED → CANCELLED vẫn được phép).
3. **Thống nhất thứ tự khoá: đơn trước, rồi các hàng con (giao dịch, vận đơn...).** Webhook khoá giao dịch trước đơn còn thao tác của khách khoá đơn trước giao dịch: Postgres huỷ một bên và khách nhận 500. Test thứ tự khoá bằng "spy" (ghi lại lần gọi có `lock=True`) vì deadlock thật khó tái hiện đều đặn.
4. **Cách tái hiện race một cách xác định:** mở một giao dịch thứ hai bằng `engine.connect()`, khoá hàng, sửa, `sleep(2–3 giây)` rồi mới `commit`, trong lúc đó gọi API cần test (nó sẽ chờ khoá rồi chạy trên dữ liệu đã đổi). Mô phỏng đúng cái webhook chậm 1 giây/truy vấn trên Supabase. Chạy hai request song song bằng hai `TestClient` riêng (xem bài học trước) chỉ làm test thêm, không đủ làm bằng chứng.
5. Sau một `IntegrityError` ở `flush`, session không đọc được gì nữa: lấy sẵn mọi giá trị cần cho thông báo lỗi (tên, mã) TRƯỚC khối `try`.
6. **Bảo mật:** một lệnh `subprocess.run([... , url])` bị lỗi sẽ in nguyên chuỗi lệnh (kèm chuỗi kết nối chứa mật khẩu Supabase) vào kết quả. Không bao giờ truyền chuỗi kết nối qua tham số dòng lệnh của tiến trình con có thể in lỗi; để script tự đọc cấu hình và không in URL.

### 2026-10-24 · Robot qua BE: lệnh bền, khoá agent, trang 3D, đánh giá chất lượng (migration 0009–0011)
**Bối cảnh:** chủ dự án chốt kiến trúc "A": mọi thứ robot là API của BE đã deploy; máy trạm gọi RA. **Bài học:**
1. **Máy ở sau LAN thì để nó gọi ra, và lệnh phải là bản ghi bền có hạn dùng** (`robot_commands`): không bao giờ gửi lại một lệnh đã quá hạn (lệnh DỪNG/tiếp tục cũ chạy trễ còn nguy hơn không chạy), từ chối ngay khi agent không online thay vì xếp hàng, `idempotency_key` cho bấm đúp, DỪNG luôn được giao trước.
2. **Credential của máy không phải credential của người:** khoá agent (chỉ lưu SHA-256, hiện một lần) mở được `/agent/*` và `/technician/*` với tư cách kỹ thuật viên đang giữ job hoạt động của đúng robot đó; **không** mở được tạo lệnh. Cho phép khoá agent đi qua route cũ thay vì nhân đôi route; mọi cổng cũ (BR-19, hash, hiệu chuẩn) vẫn áp dụng.
3. **Trạng thái sống để trong bộ nhớ** (Dockerfile đã ép 1 worker); chỉ sự thật cần giữ mới vào DB. Đừng đọc DB mỗi 250 ms cho mỗi agent (bỏ qua truy vấn khi không có lệnh chờ, nhưng vẫn kiểm bảng mỗi 5 giây để sống sót sau khi BE khởi động lại).
4. **Trang nhúng cần header riêng:** middleware cũ đặt `X-Frame-Options: DENY` và CSP `default-src 'none'` cho mọi thứ; trang `/viewer/*` cần CSP riêng (script từ jsDelivr đã ghim, `frame-ancestors` = origin của FE) và vé chỉ-đọc thay cho đăng nhập. File mô hình công khai của hãng được phục vụ có cache dài, tách khỏi dữ liệu người dùng.
5. **Thêm cảnh báo mới = thêm vào cả migration và bản sao dự phòng của agent**, và quy tắc "chỉ cảnh báo đỏ mới có chữ E-STOP" có test: câu chữ cam phải tránh chữ đó.
6. **Ảnh JPG không cần đổi kiểu cột:** DB chỉ lưu đường dẫn, file ở Storage; nhưng phải kiểm khứ hồi thật (ghi, đọc, link ký, xoá). Lưu ý: `GET` có xác thực của Supabase Storage vẫn trả file vài giây sau khi xoá (cache); `DELETE` lần hai trả "không tìm thấy" là bằng chứng đã xoá.
7. **Trong test, xoá `quality_evaluations` trước `product_photos`; `robot_commands`/`robot_agents` trước robot** (không cascade).
8. **Môi trường Windows của AI:** tiến trình nền phải mở bằng PowerShell `Start-Process` (shell bash của công cụ giết con khi lệnh kết thúc); không bao giờ `Get-CimInstance ... pytest | Stop-Process` rộng tay (từng giết cả shell của công cụ); heredoc có dấu nháy lồng nhau làm công cụ bash vỡ, dùng công cụ Write cho file. **Chạy test Supabase bị ngắt giữa chừng để lại `order_types_enabled` đã bị xoá** (fixture phiên xoá rồi mới khôi phục khi kết thúc): kiểm tra và khôi phục `["OT1_COPY_RESTORE", "OT3_TEMPLATE"]`; toàn suite trên Supabase mất cả tiếng, dùng Postgres cục bộ dựng từ script DB tổng.
9. **Đo bằng ảnh tổng hợp chỉ chứng minh logic đo** (tìm giấy, 4 hướng, căn chỉnh, độ phủ, Chamfer), không chứng minh độ chính xác ngoài đời; ghi rõ "chưa hiệu chuẩn" ngay trong kết quả API (`advisory`, `thresholds.source`).
10. **File xuất báo cáo phải được mở ra xem, không chỉ kiểm HTTP 200:** PDF render từng trang ra ảnh; Excel mở bằng Excel thật (COM trên Windows: `Workbooks.Open`, `CalculateFull`, đếm ô `#...`, `ExportAsFixedFormat` để xem bản in). Bẫy đã gặp: openpyxl 3.1 ghi biểu đồ mà Excel **ẩn cả hai trục** nếu không đặt `x_axis.delete = y_axis.delete = False`; chuỗi bắt đầu bằng `=` bị openpyxl lưu thành công thức (ép `data_type = "s"` cho chữ lấy từ DB); biểu đồ đặt cạnh bảng sẽ không được in nếu vùng in chỉ gồm bảng.

### 2026-11-17 · Test fail "ngẫu nhiên" ở cuối lượt Supabase = hai phiên pytest chồng nhau
**Bối cảnh:** lượt chạy tiếp toàn suite (11:08–11:34) fail 6 test U6/U8 ở cuối với ba lỗi khác nhau (422 `PATCH /orders`, `KeyError: 'id'` khi tạo đơn, 409 `CONFLICT`). Chạy riêng thì pass. Cùng buổi sáng AI chạy `test_api_phone_otp.py` trên Supabase ở phiên khác; bước dọn `pytest_*` lúc bắt đầu / kết thúc phiên đó xoá dữ liệu test của phiên kia.
**Bài học:** nhiều lỗi khác loại dồn vào một đoạn ngắn, chạy riêng lại pass → nghi dữ liệu bị xoá giữa chừng trước khi nghi code. Trước khi chạy pytest trên Supabase, hỏi xem có lượt nào đang chạy không. `tests/conftest.py` giờ giữ khoá advisory (`0x56485253`) nên phiên thứ hai dừng ngay; đừng gỡ khoá này. Helper `_ot3` giờ in nội dung lỗi (`r.text`) khi `PATCH` không trả 200.

**2026-11-19 (Phase H, Supabase):** một ERROR ở teardown của test cuối cùng, trong khi mọi test đều pass. Nguyên nhân: kết nối giữ khoá advisory nằm yên khoảng 5 giờ, Supabase đóng nó, nên `pg_advisory_unlock` báo lỗi. **Bài học:** gặp ERROR teardown ở test cuối, xem traceback có phải `_db_clean` không trước khi nghi code. Lệnh mở khoá giờ bỏ qua `OperationalError` (kết nối chết thì khoá đã tự nhả).

**2026-11-19 (Phase D, Supabase):** 9 test trợ lý hỏng với `ImportError: cannot import name 'HtrReading'` trong lượt toàn suite dài 3 giờ. Nguyên nhân: AI viết code E2b (model mới, module mới) **trong lúc lượt chạy đang chạy**. Python đã nạp `app/models/sketch.py` bản cũ lúc bắt đầu; `order_tools` import muộn `htr_hints` bản mới, và bản mới đòi `HtrReading`. Kết quả là một lượt chạy lẫn hai phiên bản code: không phải mốc của bản nào.
**Bài học:** khi đang có lượt pytest chạy, không sửa file trong `app/` hay `tests/`. Nếu phải làm tiếp, làm trong worktree khác hoặc chỉ viết nháp ở scratchpad, rồi chép vào sau khi lượt chạy xong. Nếu đã lỡ sửa, ghi rõ trong mốc rằng lượt chạy không sạch và chạy lại.

**2026-11-20 (Phase I, Supabase):** chủ dự án cho dừng lượt toàn suite giữa chừng rồi chạy tiếp. Cách chạy tiếp mà không chạy lại từ đầu: lấy danh sách test đã có kết quả từ log `-v` (dòng `PASSED/FAILED/ERROR/SKIPPED`), trừ khỏi `pytest --collect-only -q`, thêm lại các test hỏng, lưu vào file rồi chạy `pytest @file` (pytest 9 đọc tham số từ file). Lượt bị dừng không in traceback (chỉ in ở cuối), nên test hỏng trong lượt đó phải chạy lại mới biết nguyên nhân. Trong lượt chạy tiếp, 2 test hỏng vì Supabase đóng kết nối giữa chừng (`server closed the connection unexpectedly`) dù có `pool_pre_ping`; chạy lại thì qua.
**Bài học:** ghi rõ khi kết quả ghép từ hai lượt và khi có test chỉ qua sau khi chạy lại; đó không phải "một lượt toàn suite 0 failed". Lỗi `server closed the connection` không phải lỗi code, nhưng vẫn phải chạy lại test đó để chắc.

**2026-11-20 (OT-2 O2, cục bộ):** một test mới lùi `handwriting_styles.updated_at` bằng SQL để giả "90 ngày trước" nhưng bảng có trigger `fn_set_updated_at` ghi đè `updated_at = now()` mỗi lần UPDATE. Chạy riêng test vẫn qua (đồng hồ DB chậm hơn Python vài mili giây), chạy cả suite thì hỏng.
**Bài học:** trước khi lùi cột thời gian trong test, xem bảng có trigger không (`grep fn_set_updated_at database/AI-VHRS_database_full.sql`); thay vào đó dời đồng hồ của code đang test (`monkeypatch.setattr(module, "_now", ...)`). Một test chỉ qua khi chạy riêng là dấu hiệu phụ thuộc thời gian / thứ tự.

### 2026-11-21 · Kết quả thị giác máy đổi theo thứ tự chạy = bộ sinh số ngẫu nhiên chung của OpenCV
**Bối cảnh:** OT-1 v2 R2, cùng ảnh thư thật cho 651 nét khi chạy riêng và 689 nét khi chạy sau ảnh phong bì trong cùng tiến trình. `cv2.grabCut` khởi tạo mô hình màu bằng k-means trên bộ sinh số ngẫu nhiên toàn cục của OpenCV, ảnh chạy trước làm đổi trạng thái của nó.
**Bài học:** hàm OpenCV có ngẫu nhiên (`grabCut`, `kmeans`, …) phải gọi `cv2.setRNGSeed(<hằng số>)` ngay trước đó, nếu không benchmark và test không tái lập được. Khi số đo một ảnh lệch giữa hai lượt mà code không đổi, thử chạy ảnh đó một mình trong tiến trình mới trước khi nghi code.

### 2026-11-22 · Đo hình dạng một mảnh SAU khi cắt nó theo vùng thì kết luận sai
**Bối cảnh:** OT-1 v2 R3, luật "mảnh mực ngoài mặt nạ dày hơn 2,5 bề rộng nét là khe rách lộ mặt bàn" đo trên mảnh đã bị cắt về vùng sát mép. Khe chỉ lọt một nửa vào vùng đó nên trông mỏng như nét bút và được giữ lại; test tổng hợp bắt được, benchmark thì không.
**Bài học:** đo độ dày / độ dài / hình dạng của mảnh trên vùng rộng hơn vùng sẽ giữ (ở đây gấp đôi), rồi mới cắt kết quả về vùng giữ. Khi một luật hình dạng chạy sau một phép cắt, viết test có vật nằm vắt qua ranh giới cắt.

### 2026-11-22 · Test cho một luật mới phải KHÔNG đạt khi tắt luật đó
**Bối cảnh:** OT-1 v2, luật giữ thân chữ L nằm trùng đường lưới dọc. Bản test đầu vẫn đạt khi tắt luật: thân chữ quá ngắn nên vùng giữ cũ (3 bề rộng nét quanh chữ) đã phủ gần hết; bản thứ hai đặt chân chữ đúng lên một dòng kẻ ngang nên không còn "chữ ngoài dòng kẻ" để chạm.
**Bài học:** viết test xong thì tắt luật mới (đặt hằng số về 0) và chạy lại; test phải hỏng. Nếu không, ảnh thử chưa mô phỏng đúng trường hợp.

### 2026-11-24 · Benchmark tổng hợp tăng điểm mà lá thư thật của chủ dự án hỏng
**Bối cảnh:** OT-1 v2 đợt 5 (vở ô ly cong gần gáy). Mở dải góc dò dòng kẻ từ ±1° lên ±5° làm benchmark 220 ảnh tăng (94,88 → 95,08 %, 0 ảnh kém hơn > 2 điểm) và vở ô ly sạch hẳn, nhưng lá thư rách thật (`1.jpg`) mất gần một nửa nét (949 → 508): chữ viết liền tạo nhiều đoạn thẳng đậm ở góc lệch, bị coi là dòng kẻ. Ảnh tổng hợp không có kiểu chữ đó nên không bắt được.
**Bài học:** mọi thay đổi bộ phục dựng phải chạy lại các ảnh thật chủ dự án đã gửi (`images/1.jpg` …, đếm nét + so điểm mực mất / thêm với bản trước, xem tận mắt), không chỉ benchmark. Ưu tiên luật chỉ THÊM ở nơi luật cũ bỏ sót (ở đây: đoạn cong chỉ lấy khi góc lệch trả lời tốt hơn góc thẳng và tự dài ≥ 3 lần đoạn chuẩn) thay vì nới luật cũ.
### 2026-11-24 · Số nét giảm không có nghĩa là sạch hơn: phải nhìn ảnh
**Bối cảnh:** OT-1 v2 đợt 6, đo độ "mảnh" của vạch so với nền giấy cạnh nó để bắt lưới trong bóng. Số nét vở ô ly giảm 637 → 415 và 367 → 243, lá thư giữ 949; nhìn ảnh mới thấy chữ bút chì gãy (chân chữ L, chữ "Seventeen", nét dọc chữ H).
**Bài học:** số nét / số điểm mực chỉ là chỉ báo; mỗi thử nghiệm trên ảnh thật phải xem ảnh ghép (ảnh gốc | trước | sau) trước khi kết luận, nhất là ảnh có cả bút bi và bút chì.

### 2026-11-24 · Chữ mô hình gửi trong tham số công cụ phải được làm sạch trước khi lưu
**Bối cảnh:** đơn 12514, `gemini-3.5-flash-lite` gửi `update_text` với xuống dòng là chuỗi gạch chéo + n (có lần hai dấu gạch chéo), thêm cả định dạng chat; BE lưu nguyên nên phác thảo vẽ ra có `\n`. Tin của khách vẫn xuống dòng đúng, nên lỗi chỉ lộ ra trên giấy.
**Cách làm đúng:** mọi chữ mô hình ghi vào dữ liệu thật (nội dung đơn, ghi chú) đi qua một hàm làm sạch có test (`services/ai/plain_text.py`), kèm luật trong prompt; chỉ đổi khi chắc là lỗi (ở đây: chỉ khi văn bản chưa có xuống dòng thật) và không đụng đường nhập của khách. Đọc `ai_tool_calls.args` của đơn bị lỗi trước để biết lỗi do mô hình hay do bộ chuyển đổi nhà cung cấp.

### 2026-11-24 · `None` gán vào cột JSONB là JSON `null`, không phải SQL `NULL`
**Bối cảnh:** xoá nội dung cuộc chat AI (`ai_tool_calls.result = None` bằng `update().values(...)`), test `result IS NULL` vẫn thấy 2 dòng: SQLAlchemy ghi `None` của cột `JSON` / `JSONB` thành giá trị JSON `null`.
**Cách làm đúng:** muốn SQL `NULL` thì gán `sqlalchemy.null()` (hoặc khai báo cột `JSONB(none_as_null=True)`); kiểm tra bằng `IS NULL` trong test.

### 2026-11-24 · Lượt test dài trên Supabase treo khi pooler cắt kết nối
**Bối cảnh:** lượt toàn suite chia nhóm (`run_tests_sharded.py --tag AIS`) đứng hơn 2 giờ ở một test bắn request đồng thời; tiến trình 0 % CPU, trên Supabase không còn truy vấn nào đang chạy hay chờ khoá và khoá advisory của bộ test đã mất (kết nối giữ khoá bị cắt).
**Cách làm đúng:** khi một lượt chạy lâu bất thường, xem thời gian sửa cuối của log trong `.test_progress/`, `pg_stat_activity` (truy vấn đang chạy / chờ, `pg_blocking_pids`) và `pg_locks` (khoá advisory) trước khi kết luận. Không có hoạt động nào thì dừng tiến trình, chạy `scripts/recover_after_interrupted_tests.py`, rồi chạy lại phần chưa xong. Lượt chạy lại bọc bằng `timeout 3600` để không treo vô hạn.

### 2026-11-29 · Tạo bảng trước trên Supabase mà không chặn lượt deploy; sinh lại script DB tổng không lẫn thay đổi thừa
**Bối cảnh:** chủ dự án bảo tạo thẳng bảng của migration 0036 trên Supabase khi code chưa gộp `main`. Render chạy `alembic upgrade head` trước mỗi lượt deploy từ `main` (`render.yaml`, `preDeployCommand`). Nếu chạy `alembic upgrade` tay lên Supabase thì `alembic_version` thành 0036 trong khi `main` mới tới 0035: lượt deploy kế tiếp của code cũ báo "Can't locate revision" và hỏng. Ngoài ra, `scripts/build_database_script.py` chạy trên một database dựng bằng migration cho ra cách viết `CHECK ... ANY (ARRAY[...])` khác với file đã commit (file đó được dump từ database đã nạp lại từ chính script), nên diff lẫn hàng chục dòng không liên quan.
**Cách làm đúng:** (1) migration viết bằng câu lệnh tự lặp được (`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`); áp lên Supabase bằng đúng danh sách `UPGRADE` của migration trong một transaction, có `lock_timeout`, **không** đụng `alembic_version`. Lần `alembic upgrade head` kế tiếp (lượt deploy, hoặc chạy tay) chạy lại migration như một thao tác rỗng và ghi số phiên bản. Lưu ý: 0034 và 0035 đã phải áp tay lên Supabase ngày 2026-11-29, nên đừng mặc định là lượt deploy của Render đã chạy migration; đọc `alembic_version` để biết. **Đã kiểm 2026-11-29:** sau khi PR #131 (có migration 0036) được gộp và API trên Render đã phục vụ route mới, `alembic_version` trên Supabase vẫn là 0035. Lượt deploy của Render không chạy migration: mỗi migration phải được áp lên Supabase bằng tay trước khi code dùng nó lên `main`. Chủ dự án (2026-11-29): từ nay AI tự chạy `alembic upgrade head` lên Supabase cho mỗi migration mới (chỉ thêm, đã thử cục bộ), đọc `alembic current` trước và sau, rồi báo lại; không chờ Render. Đọc `alembic_version` và `to_regclass` trước và sau. (2) Sinh lại script tổng: tạo database tạm, nạp `database/AI-VHRS_database_full.sql` của commit trước, `alembic upgrade head` lên nó, rồi chạy script với `DB_SCRIPT_SOURCE_URL` trỏ vào database tạm đó; diff khi ấy chỉ còn phần migration mới thêm.

**Cập nhật 2026-12-22:** từ khi container tự chạy `python -m app.db.migrate` trước khi mở server (`Dockerfile`), mỗi lượt deploy tự áp migration mới; code cũ gặp DB mới hơn thì để nguyên và vẫn khởi động. Migration vẫn phải chỉ thêm và đã thử cục bộ, vì bản cũ còn phục vụ trong lúc áp. Sau deploy, đọc `alembic_version` để xác nhận.

### 2026-11-30 · Công tắc Admin đặt nằm trong DB: test không được ghi công tắc thật; `get_settings()` không còn là một đối tượng cố định
**Bối cảnh:** công tắc hệ thống (`core/runtime_switches.py`) lưu thành dòng `runtime.<khoá>` của `system_settings` và mọi tiến trình đọc lại sau vài giây. DB của bộ test có thể là Supabase mà bản deploy đang dùng: một test bật `payment_mode = live` bằng API sẽ đổi chế độ của hệ thống đang chạy. Ngoài ra `get_settings()` giờ trả cấu hình môi trường cộng công tắc, không còn là một đối tượng `lru_cache`.
**Cách làm đúng:** test đổi công tắc phải thay kho bằng `runtime_switches.use_store(MemoryStore())` (fixture `switches` trong `tests/test_runtime_switches.py`) và trả kho cũ khi xong; test `DbStore` dùng tiền tố riêng (`pytest_runtime.`). Code cần cấu hình gốc của máy chủ (để so "giá trị máy chủ") gọi `env_settings()`; mọi chỗ khác tiếp tục gọi `get_settings()` mỗi lần cần, không giữ lại kết quả qua nhiều request. Gán thuộc tính lên kết quả của `get_settings()` (cách các test cũ vá cấu hình) vẫn ghi xuống cấu hình gốc.



### 2026-11-30 · Ảnh của nhà bán không phải số đo: vật tư lấy từ ảnh phải ghi nguồn ASSUMED
**Bối cảnh:** chủ dự án muốn phác thảo vẽ trên chính tờ giấy đã chọn và chữ đứng trên dòng kẻ in sẵn, trong khi chỉ có ảnh sản phẩm của shop (xấp giấy chụp nghiêng, ảnh có chữ ký của shop). Nắn phẳng theo viền của cả xấp giấy cho ra ảnh nhìn đúng, nhưng tỉ lệ có thể lệch vài phần trăm; lệch 3% ở khoảng cách dòng là lệch 5 mm ở dòng thứ 20, tức robot viết trượt khỏi dòng kẻ của tờ giấy thật dù phác thảo trông khớp.
**Cách làm đúng:** mọi giá trị suy ra từ ảnh (`tone_hex`, `line_pitch_mm`, `first_line_mm`, lề) ghi `source = ASSUMED` kèm ghi chú nguồn; script nạp không bao giờ ghi đè giá trị `MEASURED` / `SUPPLIER`; báo rõ cho chủ dự án rằng phải đo và scan giấy thật trước khi sản xuất. Kiểu nét theo loại bút cũng vậy: giá trị minh hoạ nằm ở một chỗ (`render_image.PEN_STYLES`), có ghi là minh hoạ, và nhường cho số đo của hồ sơ vật tư khi có.

### 2026-12-09 · Mô hình "thinking": token suy nghĩ tính tiền như token ra và nằm trong `maxOutputTokens`; tra đúng trang tài liệu của endpoint đang gọi
**Bối cảnh:** chuyển mọi chức năng AI sang `gemini-4-hydrogen`. Trang hướng dẫn "Thinking" của Google mô tả **Interactions API** (`generation_config.thinking_level`, `total_thought_tokens`), trong khi BE gọi **`generateContent`**, nơi trường là `generationConfig.thinkingConfig.thinkingLevel` và số token nằm ở `usageMetadata.thoughtsTokenCount`. Chép theo trang hướng dẫn thì gửi sai trường. Lần gọi thật đầu tiên (câu hỏi một dòng, mức `low`): 11 token trả lời, **175 token thinking**: thinking chiếm phần lớn tiền ra, và `candidatesTokenCount` không gồm nó.
**Cách làm đúng:** (1) tên trường lấy từ trang **API reference của đúng endpoint**, rồi xác nhận bằng một lần gọi thật nhỏ in `usageMetadata` (không in khoá); ghi ngày đọc tài liệu cạnh hằng số; (2) chi phí = token vào + (token trả lời + token thinking), có test; bảng giá là hằng số có nguồn + ngày, mọi con số USD ghi rõ là ước tính; (3) `maxOutputTokens` phải đủ cho cả thinking, và `finishReason = MAX_TOKENS` là **lỗi có log** (`TRUNCATED`), không bao giờ là kết quả: nửa trang chữ đọc được mà coi là cả trang thì gợi ý sai; lần gọi bị cụt vẫn bị tính tiền nên vẫn ghi token; (4) mức thinking là công tắc Admin, mặc định thấp: mặc định của chính mô hình (Hydrogen: `high`) đắt hơn nhiều.

### 2026-12-09 · Hạn mức toàn hệ thống (ngân sách, trần ngày) và test trên DB dùng chung
**Bối cảnh:** ngân sách AI cộng dồn trên mọi dòng của DB. Test cần "đã tiêu 0 USD" trong khi DB có thể chứa chi tiêu thật của hôm nay, và hạ trần mặc định (20 tin / khách, 300 lần gọi, 50 ảnh / ngày) làm cả suite vượt trần trong một ngày.
**Cách làm đúng:** (1) hạn mức đọc qua một hàm riêng (`usage._setting`) để test vá trong bộ nhớ, không ghi `system_settings`; (2) test trừ số đã tiêu lúc bắt đầu (vá `usage.spent`) thay vì giả định DB trống; (3) dấu mốc 50 / 80 / 100 % ghi bằng AuditLog có khoá (ngày bắt đầu + số tiền), test dùng một số tiền không ai đặt (`3.0007`) và chỉ xoá dòng mang số đó; (4) người nhận thông báo đi qua một hàm (`usage._admin_ids`) để test không viết cho Admin thật; (5) `conftest._wide_ai_limits` nới trần cho mọi test khác, test kiểm mặc định thật đánh dấu `@pytest.mark.real_ai_limits`.

### 2026-12-09 · Ảnh giấy màu: màu cho biết CHỖ nào là mực, độ sáng cho biết HÌNH nét
- JPEG lưu màu ở nửa độ phân giải: nét mảnh gần như mất màu. Lọc từng điểm theo màu sẽ mất nét; dùng màu làm hạt giống (hai ngưỡng, nới vài px) rồi lấy hình nét theo độ sáng.
- Màu giấy tham chiếu phải là màu giấy **quanh** điểm đó, và bỏ dải mép: nền màu (tấm kê xanh, bàn gỗ) hắt màu lên mép giấy.
- Chế độ dựa vào màu chỉ được bật khi giấy có màu rõ và mực khác màu giấy. Thư ngả vàng có dòng kẻ cùng màu mực thì bật là hỏng (dòng kẻ thành nét): luôn chạy lại các ảnh thật cũ sau khi đổi ngưỡng bật.
- Bộ lọc "khe rách" và "dòng kẻ ra ngoài tờ giấy" giả định nền xung quanh khác giấy; nền có lưới / mảng loang tối cần kiểm tra thêm màu.

### 2026-12-19 · "Cần đo trên robot" – tra `robot_runs` trước khi nói vậy
- Robot Agent đã ghi `writing_s` (bút chạm giấy), `pen_up_s`, `wait_s` trong `robot_runs.summary` của mọi lượt REAL từ 2026-12-03. Hằng số thời gian viết bị coi là "giả định chưa đo" suốt nhiều tuần trong khi số đo nằm sẵn trong DB.
- Khớp mô hình chỉ trên các lượt của **cài đặt chuyển động hiện tại** (`--since-run`): gộp lượt cũ làm phép khớp hai tham số cho hệ số âm.
- Một hằng số dùng ở cả tử và mẫu của một tỉ số (ở đây `t_KTC` và `T_máy`) phải được **tính lại từ cùng mô hình**, không nhập tay, nếu không lần hiệu chỉnh sau làm lệch tỉ số.

### 2026-12-19 · Pooler Supabase chỉ có 15 chỗ cho CẢ dự án: test không được ngồi lên đó
- `EMAXCONNSESSION` không chỉ làm test fail: nó từ chối luôn backend thật và máy người khác. Trước khi chạy lượt dài, xem `pg_stat_activity` (`application_name = 'Supavisor'`); `tests/db_room.py` nay làm việc này và dừng khi thiếu chỗ.
- Pool của test = 1 kết nối giữ sẵn + overflow. Kết nối giữ suốt phiên (khoá suite) phải nằm **ngoài** pool, nếu không mọi request thành overflow và mở kết nối mới mỗi lần.
- Dừng một lượt test giữa chừng: chạy `scripts/recover_after_interrupted_tests.py` ngay sau đó.

