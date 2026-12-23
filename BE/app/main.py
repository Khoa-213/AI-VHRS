import asyncio
import logging
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api.deps import SessionDep
from app.api.schemas import ErrorOut
from app.api.v1 import (force_live, reviews, quality, robot_link, acceptance, admin, robot_ops, auth, catalog, customer_quotes, delivery, locations, manager,
                        manager_ops, me, conversations, eta, messages, notifications, orders, payments, pricing, refunds, reports, scheduling, shipments,
                        studio, styles, technician, stroke_worker, verify, workshop, order_sketch, order_assistant, ai_chat, photo_ai)
from app.core.config import get_settings
from app.core.errors import internal_error_response, register_error_handlers

DESCRIPTION = """
Backend của **AI-VHRS – Xưởng Nét Việt** (đơn đặt viết tay bằng robot FR3).

**Cách thử trong Swagger**
1. Gọi `POST /auth/login` (hoặc bấm **Authorize**, nhập email vào `username`).
2. Các endpoint còn lại dùng `Authorization: Bearer <access_token>`.

**Quy ước**
- Lỗi luôn có dạng `{"error": {"code", "message", "details"}}`.
- Chuyển trạng thái đơn không hợp lệ trả `409 STATE_CONFLICT`.
- Danh sách có phân trang: `page`, `page_size` → `{items, total, page, page_size}`.
- Thời gian ISO-8601 (UTC); tiền tệ VND, số nguyên.
"""

TAGS = [
    {"name": "Auth", "description": "FR-01 · UC-01..03, UC-05. Đăng ký, đăng nhập, làm mới / thu hồi phiên, quên mật khẩu."},
    {"name": "Profile", "description": "FR-02 · UC-04. Hồ sơ cá nhân và nhiều địa chỉ giao hàng."},
    {"name": "Locations", "description": "FR-02, FR-21. Tỉnh/thành và phường/xã (hai cấp, mã của GHN) cho form địa chỉ; backend giữ cache, trình duyệt không cần token GHN."},
    {"name": "Catalog", "description": "FR-04, FR-09 · UC-06, UC-11. Giấy, bút (lọc theo giấy), mực, mẫu chữ."},
    {"name": "Pricing", "description": "FR-10, FR-29 · UC-12. Giá ước tính tức thời."},
    {"name": "Orders", "description": "FR-05..11, FR-55/56 · UC-07..14. Customer tạo, lưu nháp, gửi đơn."},
    {"name": "Quotations", "description": "FR-52, UC-15. Đồng ý chính sách riêng tư, xem phác thảo + báo giá, yêu cầu chỉnh."},
    {"name": "Messages", "description": "FR-16 · UC-27. Trao đổi khách ↔ Staff trong đơn."},
    {"name": "Workshop", "description": "FR-12..16, FR-29..32 · UC-23..27. Staff/Manager: hàng đợi, tiếp nhận, phác thảo (AI), báo giá."},
    {"name": "Manager", "description": "UC-44, UC-47 · FR-30, FR-39, FR-41, FR-42. Chỉ MANAGER: phân công Staff, duyệt điều chỉnh giá, vật tư, mẫu chữ, robot, bảng giá có phiên bản."},
    {"name": "Payments", "description": "FR-17..20 · UC-16. Đặt cọc qua cổng thanh toán MOCK (không có tiền thật) + webhook có chữ ký."},
    {"name": "Refunds", "description": "FR-19, FR-20 · UC-21, UC-28 · BR-14, BR-16. Huỷ đơn sau cọc và hoàn tiền: xem trước số tiền hoàn, Staff chuyển khoản tay rồi xác nhận kèm mã tham chiếu; tiền về muộn (needs_refund)."},
    {"name": "ETA", "description": "FR-26 · UC-30 · BR-15, BR-16 · MSG11. Ngày giao dự kiến: tự tính khi cọc, tự dời khi lịch sản xuất / sự cố / viết lại / hãng vận chuyển cần thêm thời gian, Staff đổi tay kèm lý do; lịch sử dời và quyền huỷ hoàn 100%."},
    {"name": "Notifications", "description": "FR-27 · FR-57 · MSG07/08/10/11/12/15. Trung tâm thông báo của mọi vai trò: danh sách, số chưa đọc, đánh dấu đã đọc, nhận tức thời qua Server-Sent Events; email cho các thông báo SRS đánh dấu Email + in-app."},
    {"name": "Scheduling", "description": "FR-37, FR-40 · BR-18. Manager: hàng đợi, gợi ý và xếp lịch sản xuất, đổi lịch."},
    {"name": "Technician", "description": "UC-31..39 · FR-43..49 · BR-19. Chỉ TECHNICAL_STAFF, chỉ job được giao: tải gói job (hash), chuẩn bị, hiệu chuẩn, kết quả mô phỏng, bắt đầu/kết thúc viết, sự kiện an toàn, sự cố. Robot do Robot Agent ở máy trạm điều khiển và báo về qua nhóm Robot operations / Robot link; \"viết xong\" cần đủ lần chạy robot kết thúc DONE (mỗi bản một lần)."},
    {"name": "Robot operations", "description": "Vận hành robot: lần chạy của Robot Agent, cảnh báo 4 mức (đỏ = bấm E-Stop ngay, kèm email), heartbeat, tình trạng robot, sức khoẻ, tuân thủ quy trình, danh mục cảnh báo."},
    {"name": "Stroke worker", "description": "Máy GPU xếp thứ tự nét (InkSight): báo còn sống, nhận việc, gửi kết quả. Khoá riêng STROKE_WORKER_KEY, không dùng được cho nhóm khác."},
    {"name": "Acceptance", "description": "UC-18 · FR-28 · BR-13. Khách xem ảnh sản phẩm thật, nghiệm thu hoặc yêu cầu viết lại (1 lần miễn phí); tự nghiệm thu sau 7 ngày."},
    {"name": "Delivery", "description": "FR-18, FR-21, FR-23 · UC-20. Khách chọn giao hàng / nhận tại xưởng, thanh toán cuối (G − D) + phí ship (MOCK), xác nhận đã nhận. Staff bàn giao tại xưởng (`/workshop/orders/{id}/pickup/confirm`)."},
    {"name": "Shipments", "description": "FR-21, FR-22 · UC-29 · MSG15. Vận đơn: Staff tạo vận đơn đúng hãng + dịch vụ khách chọn; hãng GHN báo hành trình qua callback; khách tra cứu. Mặc định hãng MOCK."},
    {"name": "Reports", "description": "UC-45, UC-46 · FR-50. Manager: dashboard sản xuất, báo cáo doanh thu (tiền thực nhận) / sản lượng / tỷ lệ từ chối, viết lại / robot / trễ ETA, xuất Excel."},
    {"name": "Reviews", "description": "FR-58 · UC-20, UC-59. Khách đánh giá đơn đã hoàn thành (1–5 sao, nhận xét, ảnh; sửa trong 30 ngày); Manager ẩn / hiện lại đánh giá vi phạm."},
    {"name": "Showcase", "description": "FR-54 · UC-55. Staff, Manager đăng ảnh sản phẩm mẫu cho trang chủ (công khai ở `GET /catalog/showcase`)."},
    {"name": "Admin", "description": "FR-51 · UC-48..52. Chỉ vai trò ADMIN: tài khoản, nhật ký, tham số hệ thống, tích hợp, dashboard hệ thống, tác vụ nền."},
    {"name": "System", "description": "Kiểm tra sức khoẻ dịch vụ."},
]

_settings = get_settings()

if "pytest" not in sys.modules:
    # Before the app is built, so the FastAPI integration sees it. Off without SENTRY_DSN (core/monitoring.py).
    from app.core.monitoring import start_monitoring
    start_monitoring(_settings.sentry_dsn, _settings.sentry_environment)


async def _jobs_loop() -> None:
    """Phase 5a: run the background jobs every `interval` seconds (first run a minute after start). Errors never stop it.

    The loop always runs; whether it does anything is read at each turn (`background_jobs_enabled`), so the Admin switches
    the jobs on and off without a restart. Before 2026-11-30 the loop was only started when the environment said so."""
    from app.services import background_jobs
    await asyncio.sleep(60)
    while True:
        try:
            if await run_in_threadpool(lambda: bool(get_settings().background_jobs_enabled)):
                await run_in_threadpool(background_jobs.run_all)
        except Exception:                                   # noqa: BLE001
            logging.getLogger("app.jobs").exception("background jobs run failed")
        # the period is read at every turn too (the Admin changes it at run time); never under a minute
        await asyncio.sleep(max(int(await run_in_threadpool(lambda: get_settings().background_jobs_interval_seconds)), 60))


@asynccontextmanager
async def _lifespan(_: FastAPI):
    if len(_settings.jwt_secret.encode()) < 32:             # SR-04 (audit 2026-11-27): a warning, not a refusal to start
        logging.getLogger("app").warning("JWT_SECRET is shorter than 32 bytes (HS256 wants at least 32): set a longer random "
                                         "value; changing it signs every user out once")
    # audit FU-05: the run-time switches are read once here, off the event loop, so no request waits for that first load
    from app.core import runtime_switches
    await run_in_threadpool(runtime_switches.overrides)
    task = asyncio.create_task(_jobs_loop())
    yield
    task.cancel()


app = FastAPI(lifespan=_lifespan,
    title="AI-VHRS API", version="0.1.0", description=DESCRIPTION, openapi_tags=TAGS,
    swagger_ui_parameters={"persistAuthorization": True, "displayRequestDuration": True,
                           "tryItOutEnabled": True, "docExpansion": "list"},
    # The documentation routes are always mounted; whether they answer is decided per request (`_docs_gate` below), so the
    # Admin opens and closes them without a restart.
    docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json",
)
_DOCS_PATHS = frozenset({"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"})


@app.middleware("http")
async def _docs_gate(request, call_next):                   # noqa: ANN001
    # audit FU-05: reading the switches may load them from the database (first read, or right after an Admin changed one):
    # never on the event loop
    if request.url.path in _DOCS_PATHS and not await run_in_threadpool(lambda: get_settings().enable_docs):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    return await call_next(request)

if not logging.getLogger().handlers and "pytest" not in sys.modules:
    # AR-05: nothing configured logging, so every `log.info(...)` of the application was dropped and an unexpected error
    # left no trace beyond uvicorn's own line. One plain handler on stdout (the platform collects it). Not under the test
    # runner, which captures logging itself (a handler here only slows the worker threads the tests wait for).
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs every outbound request line at INFO, URL included: signed storage links, tokens in query strings. Never that.
    for _noisy in ("httpx", "httpcore"):
        logging.getLogger(_noisy).setLevel(logging.WARNING)


@app.middleware("http")
async def unexpected_errors(request: Request, call_next):
    """AR-05: an error nobody handled used to leave as a bare text/plain 500 from OUTSIDE the CORS layer, so the web app saw a
    "CORS error" instead of a failure and nothing useful was logged. Registered before CORSMiddleware, hence inside it: the
    reply is the usual error envelope, carries the CORS headers, and the traceback is logged with the request line."""
    try:
        return await call_next(request)
    except Exception:                                            # noqa: BLE001
        logging.getLogger("app").exception("unhandled error: %s %s", request.method, request.url.path[:300])
        return internal_error_response()


app.add_middleware(CORSMiddleware, allow_origins=_settings.cors_origins,
                   allow_origin_regex=_settings.cors_origin_regex,
                   allow_methods=["*"], allow_headers=["*"], allow_credentials=True,
                   # A browser on another origin only reads the response headers named here: the template preview says
                   # how many sheets the text takes in this one (2026-12-10).
                   expose_headers=["X-Page-Count"])
register_error_handlers(app)

_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


_VIEWER_PAGE = "/viewer/"
_VIEWER_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline'; "
               "img-src 'self' data: blob:; connect-src 'self'; worker-src blob:")


_cors_log = logging.getLogger("app.cors")
_CORS_LOG_EVERY = 600.0                  # seconds between two lines for the same refused origin
_cors_logged: dict[str, float] = {}


def _log_refused_preflight(request: Request, status: int) -> None:
    """CORSMiddleware answers a preflight from an unlisted origin with a bare 400 and logs nothing; the access log has no Origin.
    Say which origin was refused (once per origin per 10 min) so it can be added to CORS_ORIGINS / CORS_ORIGIN_REGEX."""
    if status != 400 or request.method != "OPTIONS" or "access-control-request-method" not in request.headers:
        return
    origin = request.headers.get("origin")
    if not origin:
        return
    origin = origin[:200]
    now = time.monotonic()
    if now - _cors_logged.get(origin, -_CORS_LOG_EVERY) < _CORS_LOG_EVERY:
        return
    if len(_cors_logged) >= 500:                                 # anyone can send any Origin: keep the memory bounded
        _cors_logged.clear()
    _cors_logged[origin] = now
    _cors_log.warning("CORS preflight refused: origin=%r path=%s (not in CORS_ORIGINS / CORS_ORIGIN_REGEX)",
                      origin, request.url.path[:200])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    _log_refused_preflight(request, response.status_code)
    h = response.headers
    path = request.url.path
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if path.startswith(_VIEWER_PAGE):
        # The read-only 3D page: it loads three.js from a pinned CDN version and may be embedded by the FE origins only.
        ancestors = " ".join(["'self'", *_settings.cors_origins])
        h["Content-Security-Policy"] = f"{_VIEWER_CSP}; frame-ancestors {ancestors}"
        h["Cache-Control"] = "no-store"
    else:
        h["X-Frame-Options"] = "DENY"
        if not path.startswith(_DOC_PATHS):
            # Pure JSON API: nothing may be embedded or cached. Swagger UI is excluded (it loads CDN assets).
            h["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
            if "cache-control" not in h:                      # the public robot model sets its own long cache
                h["Cache-Control"] = "no-store"
    proto = request.headers.get("x-forwarded-proto") if get_settings().trust_proxy_headers else None
    if (proto or request.url.scheme) == "https":
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

v1 = APIRouter(prefix="/api/v1")
v1.include_router(auth.router)
v1.include_router(me.router)
v1.include_router(locations.router)
v1.include_router(catalog.router)
v1.include_router(pricing.router)
v1.include_router(orders.router)
v1.include_router(customer_quotes.router)
v1.include_router(messages.router)
v1.include_router(conversations.customer_router)
v1.include_router(conversations.workshop_router)
v1.include_router(workshop.router)
v1.include_router(manager.router)
v1.include_router(manager_ops.router)
v1.include_router(scheduling.router)
v1.include_router(technician.router)
v1.include_router(robot_ops.technician_router)
v1.include_router(force_live.router)
v1.include_router(robot_ops.manager_router)
v1.include_router(robot_link.technician_router)
v1.include_router(robot_link.manager_router)
v1.include_router(robot_link.agent_router)
v1.include_router(robot_link.viewer_router)
v1.include_router(stroke_worker.router)
v1.include_router(quality.technician_router)
v1.include_router(quality.manager_router)
v1.include_router(acceptance.router)
v1.include_router(delivery.router)
v1.include_router(shipments.router)
v1.include_router(payments.router)
v1.include_router(refunds.router)
v1.include_router(eta.router)
v1.include_router(notifications.router)
v1.include_router(reports.router)
v1.include_router(reviews.customer_router)
v1.include_router(reviews.manager_router)
v1.include_router(reviews.showcase_router)
v1.include_router(reviews.public_router)
v1.include_router(admin.router)
v1.include_router(verify.router)
v1.include_router(studio.router)
v1.include_router(order_sketch.router)
v1.include_router(photo_ai.router)
v1.include_router(order_assistant.router)
v1.include_router(ai_chat.router)
v1.include_router(styles.router)


@v1.get("/health", tags=["System"], summary="Kiểm tra API và kết nối DB")
def health(session: SessionDep) -> dict[str, str]:
    session.execute(text("select 1"))
    return {"status": "ok"}


app.mount("/viewer", StaticFiles(directory=Path(__file__).parent / "static" / "viewer"), name="viewer")
app.include_router(v1, responses={
    401: {"model": ErrorOut, "description": "Chưa đăng nhập / token hết hạn hoặc bị thu hồi"},
    403: {"model": ErrorOut, "description": "Không đủ quyền"},
    429: {"model": ErrorOut, "description": "Quá nhiều yêu cầu (rate limit); xem header Retry-After"},
    409: {"model": ErrorOut, "description": "Xung đột dữ liệu / chuyển trạng thái không hợp lệ"},
    422: {"model": ErrorOut, "description": "Dữ liệu không hợp lệ"},
})
