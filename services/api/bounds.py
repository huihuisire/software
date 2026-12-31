from fastapi.responses import JSONResponse
from starlette.datastructures import Headers


class BoundedBody:
    """Keep both fixed and streamed request bodies bounded before JSON parsing."""

    def __init__(self, app, *, evidence=False):
        self.evidence = evidence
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
        if (
            self.evidence
            and scope["path"].endswith("/original")
            and scope["path"].startswith("/api/ops/requests/")
        ):
            limit = 12 * 1024 * 1024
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
