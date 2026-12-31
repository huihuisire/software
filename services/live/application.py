"""Public surface, mounted behind a path-stripping HTTPS reverse proxy."""

import logging
import time

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from services.api import auth, files, operations, requests, trade
from services.api.bounds import BoundedBody
from services.config import ROOT
from services.db import uid
from services.live import guides, identity, orders, receipts
from services.live.runtime import connect

logger = logging.getLogger("uvicorn.error")
READ = {
    "/me/requests": requests.mine,
    "/me/requests/{rid}": requests.detail,
    "/me/results/{key}/download": requests.download,
    "/ops/requests": operations.queue,
    "/ops/requests/{rid}": operations.detail,
    "/ops/tickets": operations.tickets,
    "/ops/events": operations.outbox,
}
WRITE = {
    "/auth/logout": auth.logout,
    "/requests/{rid}/draft": requests.save,
    "/requests/{rid}/submit": requests.submit,
    "/me/tasks/{key}/complete": requests.complete,
    "/ops/requests/{rid}/files/{key}": operations.inspect_file,
    "/ops/requests/{rid}/release": operations.release,
    "/ops/requests/{rid}/retry": operations.retry,
    "/ops/requests/{rid}/tasks": operations.task,
    "/ops/requests/{rid}/takeover": operations.takeover,
    "/ops/requests/{rid}/revoke": operations.withdraw,
    "/ops/requests/{rid}/rebuild": operations.rebuild,
    "/ops/tickets/{key}/resolve": operations.resolve,
    "/ops/events/{key}/redeliver": operations.redeliver,
    "/ops/rights/{right}/reissue": trade.reissue,
    "/ops/rights/{right}/void": trade.void_code,
    "/ops/orders/{oid}/refund": trade.cancel,
}


def create_app():
    db = connect()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.state.db = db
    version = ROOT / "REVISION"
    app.state.version = version.read_text().strip()[:12] if version.exists() else "development"
    app.add_middleware(BoundedBody, evidence=True)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[db.cfg.host])
    api = APIRouter(prefix="/api")
    for router in [identity.router, orders.router, files.router, receipts.router, guides.router]:
        api.include_router(router)
    for method, routes in [("GET", READ), ("POST", WRITE)]:
        for path, fn in routes.items():
            api.add_api_route(path, fn, methods=[method])

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": "提交格式有误，请核实必填项和文件类型。"}, 422)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        trace = uid()
        start = time.monotonic()
        path = request.url.path
        if request.method not in ("HEAD", "GET") and (
            request.headers.get("origin") != db.cfg.origin
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
            or request.headers.get("content-type", "").split(";")[0]
            not in ("application/json", "application/octet-stream")
        ):
            return JSONResponse({"detail": "请在本站提交。"}, 403)
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error("failed trace=%s type=%s", trace, type(exc).__name__)
            response = JSONResponse({"detail": "服务异常，请稍后重试。参考号 " + trace}, 500)
        if path.startswith("/api/") and path != "/api/health":
            # Route templates only. Do not log raw paths, URLs, request bodies or headers.
            route = getattr(request.scope.get("route"), "path", "unknown")
            logger.info(
                "trace=%s method=%s route=%s status=%d ms=%d",
                trace,
                request.method,
                route,
                response.status_code,
                (time.monotonic() - start) * 1000,
            )
        response.headers["X-Request-Id"] = trace
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "object-src 'none'; base-uri 'none'; img-src 'self' blob: data:; "
            "connect-src 'self'; worker-src 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    @api.get("/health")
    def health():
        with db.tx(False) as t:
            ok = orders.health_info(t)["ok"]
        return JSONResponse({"ok": ok, "mode": "live", "version": app.state.version}, 200 if ok else 503)

    app.include_router(api)
    app.add_api_route("/guide/{key}/", guides.page, methods=["GET", "HEAD"])
    dist = ROOT / "dist-live"
    app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False))

    @app.api_route("/", methods=["GET", "HEAD"])
    def customer():
        return FileResponse(dist / "index.html")

    @app.api_route("/ops/", methods=["GET", "HEAD"])
    def operator():
        return FileResponse(dist / "ops/index.html")

    @app.get("/brand.svg")
    def brand():
        return FileResponse(dist / "brand.svg")

    @app.get("/examples/contract.txt")
    def contract():
        return FileResponse(dist / "examples/contract.txt", filename="合同条款格式.txt")

    @app.get("/examples/facts.json")
    def facts():
        return FileResponse(dist / "examples/facts.json", filename="事实与证据格式.json")

    return app
