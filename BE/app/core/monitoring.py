"""Error reports to Sentry (2026-12-06).

On only when SENTRY_DSN is set (Render); empty = the SDK is not even imported (developer machines, CI, the test suite).
What is reported: every record logged at ERROR or above, with its traceback when there is one. That covers the unhandled
errors of `main.unexpected_errors`, the database errors of `core.errors` and a failed background-jobs run, because each of
them calls `log.exception(...)`. Records at INFO / WARNING ride along as breadcrumbs of the next error.

Nothing personal leaves the server: no user, cookies, headers, request or response bodies, query strings, local variables
of the stack frames, database query values, or what is sent to and received from the LLM providers. Addresses lose their
query string (signed storage links carry tokens there). No performance tracing.
Release = the commit Render deployed (RENDER_GIT_COMMIT), so an error is tied to the deploy that brought it.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger("app.monitoring")

_OFF = {"mode": "off"}


def _bare(url: Any) -> Any:
    return url.split("?", 1)[0].split("#", 1)[0] if isinstance(url, str) else url


def _scrub_event(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
    request = event.get("request")
    if isinstance(request, dict):
        request["url"] = _bare(request.get("url"))
        for key in ("query_string", "cookies", "headers", "data", "env"):
            request.pop(key, None)
    event.pop("user", None)
    return event


def _scrub_breadcrumb(crumb: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
    data = crumb.get("data")
    if isinstance(data, dict) and "url" in data:
        data["url"] = _bare(data["url"])
        data.pop("http.query", None)
    return crumb


def start_monitoring(dsn: str | None, environment: str) -> bool:
    """Starts the Sentry SDK when a DSN is given. Returns whether it started."""
    dsn = (dsn or "").strip()
    if not dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=os.environ.get("RENDER_GIT_COMMIT") or None,
        data_collection={
            "user_info": False,
            "cookies": _OFF,
            "http_headers": {"request": _OFF},
            "http_bodies": [],
            "url_query_params": _OFF,
            "gen_ai": {"inputs": False, "outputs": False},
            "database_query_data": False,
            "queues": False,
            "stack_frame_variables": False,
        },
        max_request_body_size="never",
        # SDK 3 no longer turns ERROR records into events by default: every error of this app is a `log.exception(...)`.
        # level=None: log lines themselves are never shipped (only as breadcrumbs of an error).
        integrations=[LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=logging.INFO)],
        before_send=_scrub_event,
        before_breadcrumb=_scrub_breadcrumb,
    )
    log.info("error reports to Sentry are on (environment %s)", environment)
    return True
