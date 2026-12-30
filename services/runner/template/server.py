"""Local single-tenant HTTP server for the three approved templates."""

import argparse
import json
import os
import secrets
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "config.json").read_text("utf-8"))
TYPES = {"/": "text/html; charset=utf-8", "/style.css": "text/css", "/app.js": "application/javascript"}
SECRETS = ROOT / "access.json"
DATA = ROOT / "records.sqlite"


def init():
    if not SECRETS.exists():
        keys = {role: secrets.token_urlsafe(28) for role in CONFIG["roles"]}
        with os.fdopen(
            os.open(SECRETS, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8"
        ) as f:
            json.dump(keys, f, ensure_ascii=False)
    with closing(sqlite3.connect(DATA)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS records
                     (id INTEGER PRIMARY KEY,title TEXT NOT NULL,note TEXT NOT NULL,status TEXT NOT NULL)""")
        db.commit()
    return json.loads(SECRETS.read_text("utf8"))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body, mime="application/json"):
        payload = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def role(self):
        token = self.headers.get("Authorization", "")
        if not token.isascii():
            return None
        return next(
            (k for k, v in self.server.keys.items() if secrets.compare_digest(token, "Bearer " + v)),
            None,
        )

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in TYPES:
            file = ROOT / ("index.html" if path == "/" else path[1:])
            return self.send(200, file.read_bytes(), TYPES[path])
        if path == "/config":
            return self.send(200, CONFIG)
        if path != "/records":
            return self.send(404, {})
        role = self.role()
        if not role:
            return self.send(401, {})
        with closing(sqlite3.connect(DATA)) as db:
            db.row_factory = sqlite3.Row
            rows = [dict(r) for r in db.execute("SELECT * FROM records ORDER BY id DESC")]
        self.send(200, {"role": role, "items": rows})

    def do_POST(self):
        if self.path != "/records":
            return self.send(404, {})
        if self.role() != "管理员":
            return self.send(403, {})
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 4096:
                raise ValueError()
            row = json.loads(self.rfile.read(length))
            title, note, status = row["title"].strip(), row["note"].strip(), row["status"]
            if not 0 < len(title) <= 72 or len(note) > 150 or status not in CONFIG["states"]:
                raise ValueError()
            if CONFIG["domain"] == "库存管理" and (
                not note.isascii() or not note.isdigit() or len(note) > 8
            ):
                raise ValueError()
            with closing(sqlite3.connect(DATA)) as db:
                if "id" in row:
                    key = int(row["id"])
                    if not db.execute(
                        "UPDATE records SET title=?,note=?,status=? WHERE id=?",
                        (title, note, status, key),
                    ).rowcount:
                        return self.send(404, {})
                else:
                    key = db.execute(
                        "INSERT INTO records(title,note,status) VALUES (?,?,?)", (title, note, status)
                    ).lastrowid
                db.commit()
            self.send(200, {"id": key})
        except (ValueError, KeyError, AttributeError, TypeError, OverflowError):
            self.send(422, {"error": "请检查名称、补充信息和状态"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    server = HTTPServer(("127.0.0.1", args.port), Handler)
    server.keys = init()
    print(server.server_port, flush=True)
    server.serve_forever()
