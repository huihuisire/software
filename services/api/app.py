from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware

from services.api import (
    auth,
    campaigns,
    commerce,
    demo,
    facts,
    files,
    growth,
    markets,
    operations,
    registration,
    reporting,
    requests,
    trade,
)
from services.catalog import seed
from services.config import ROOT, Settings
from services.db import Database

ROUTERS = (
    auth,
    trade,
    files,
    requests,
    operations,
    demo,
    growth,
    registration,
    campaigns,
    commerce,
    markets,
    facts,
    reporting,
)


class BoundedBody:
    """Keep both fixed and streamed request bodies bounded before JSON parsing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        sizes = Headers(scope=scope).getlist("content-length")
        if len(sizes) > 1 or any(not s.isascii() or not s.isdigit() or len(s) > 12 for s in sizes):
            await JSONResponse({"detail": "请求长度有误"}, 400)(scope, receive, send)
            return
        limit = 2_000_000
        response = JSONResponse({"detail": "请分片上传"}, 413)
        if sizes and int(sizes[0]) > limit:
            await response(scope, receive, send)
            return
        chunks = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            part = message.get("body", b"")
            if len(chunks) + len(part) > limit:
                await response(scope, receive, send)
                return
            chunks.extend(part)
            if not message.get("more_body", False):
                break
        if sizes and int(sizes[0]) != len(chunks):
            await JSONResponse({"detail": "请求长度不符"}, 400)(scope, receive, send)
            return
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(chunks), "more_body": False}

        await self.app(scope, replay, send)


def create_app(cfg: Settings | None = None):
    db = Database(cfg or Settings.local())
    db.migrate()
    seed(db)
    api = FastAPI(
        title="页舟 · 演练接口", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None
    )
    api.state.db = db

    @api.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # Do not reflect fields, bodies, tokens or validation inputs.
        return JSONResponse({"detail": "提交格式有误，请检查必填项、文件和选项"}, status_code=422)

    @api.get("/health")
    def health():
        with db.tx(False) as t:
            return {
                "mode": "demo",
                "schema": t.scalar("SELECT MAX(version) FROM migrations"),
                "external": False,
                "ok": True,
            }

    for module in ROUTERS:
        api.include_router(module.router)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db = db
    app.add_middleware(BoundedBody)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver", "[::1]"]
    )

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.headers.get("sec-fetch-site") == "cross-site" and request.method != "GET":
            return JSONResponse({"detail": "不接受跨站操作"}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
            "base-uri 'none'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; form-action 'self'"
        )
        return response

    app.mount("/api", api)
    dist = ROOT / "dist"
    app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False))
    app.mount("/examples", StaticFiles(directory=dist / "examples", check_dir=False))

    @app.get("/brand.svg")
    def icon():
        return FileResponse(dist / "brand.svg")

    @app.get("/ops")
    @app.get("/ops/{path:path}")
    def ops(path: str = ""):
        return FileResponse(dist / "ops" / "index.html")

    @app.get("/")
    @app.get("/{path:path}")
    def web(path: str = ""):
        return FileResponse(dist / "index.html")

    return app
