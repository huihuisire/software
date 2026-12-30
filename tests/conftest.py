import itertools
import json
import os
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.api.app import create_app
from services.config import Settings

BASE = json.loads((Path(__file__).parent / "fixtures/baseline.json").read_text("utf8"))
GOODS = {
    "manual": ("WEB-01", 19900),
    "software": ("SW-01", 45900),
    "works": ("ART-01", 36900),
    "acceptance": ("DOC-01", 89900),
    "app": ("APP-02", 29900),
    "pilot": ("LAB-01", 129900),
}
MANUAL = {
    "title": "青竹项目管理",
    "version": "V1.0",
    "role": "项目管理员",
    "source": "自有测试站",
    "consent": True,
}


class Client:
    def __init__(self, http, db):
        self.http = http
        self.db = db
        self.tokens = {}
        self.seq = itertools.count(1)

    def login(self, account):
        path = "/api" + ("" if account in ("甲", "乙") else "/ops") + "/auth/"
        r = self.http.post(path + "start", json={"account": account})
        assert r.status_code == 200, r.text
        c = r.json()
        r = self.http.post(
            path + "login",
            json={"challenge": c["challenge"], "otp": c["demoOtp"], "factor": c.get("demoFactor", "")},
        )
        assert r.status_code == 200, r.text
        self.tokens[account] = r.json()["token"]
        return self.tokens[account]

    def request(self, method, url, actor, status, binary=False, **kwargs):
        headers = {}
        if actor:
            headers["Authorization"] = "Bearer " + (self.tokens.get(actor) or self.login(actor))
        response = self.http.request(method, "/api" + url, headers=headers, **kwargs)
        assert response.status_code == status, (
            url,
            response.status_code,
            "响应已省略" if response.status_code < 400 else response.text[:150],
        )
        return response.content if binary else response.json()

    def get(self, url, actor="甲", status=200, binary=False):
        return self.request("GET", url, actor, status, binary)

    def post(self, url, body, actor="甲", status=200):
        return self.request("POST", url, actor, status, json=body)

    def trade(self, service="manual", units=1, **kw):
        sku, cents = GOODS[service]
        i = next(self.seq)
        return dict(
            {
                "event": f"paid-{i}",
                "shop": "demo-shop",
                "child": f"child-{i}",
                "sku": sku,
                "units": units,
                "amount": cents * units,
            },
            **kw,
        )

    def order(self, service="manual", **kw):
        row = self.trade(service, **kw)
        return self.post("/ops/orders/import", {"reason": "合成订单", "orders": [row]}, "财务")[0][
            "items"
        ][0]

    def submit(self, code, fields=None, files=None):
        rid = self.post("/claims", {"code": code})["id"]
        draft = self.post(f"/requests/{rid}/draft", {"fields": fields or MANUAL, "revision": 0})
        for slot, (filename, data) in (files or {}).items():
            draft = self.upload(rid, slot, filename, data, revision=draft["revision"])
        self.post(f"/requests/{rid}/submit", {"revision": draft["revision"]})
        return rid

    def upload(self, rid, slot, filename, data, task=None, status=200, actor="甲", *, revision=None):
        import hashlib

        if not task and revision is None:
            revision = self.get(f"/me/requests/{rid}", actor)["draft"]["revision"]
        info = self.post(
            f"/requests/{rid}/uploads",
            {
                "slot": slot,
                "name": filename,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                "task": task,
                "revision": revision,
            },
            actor,
        )
        for offset in range(info["offset"], len(data), info["chunk"]):
            self.request(
                "PUT",
                f"/uploads/{info['id']}?offset={offset}",
                actor,
                200,
                content=data[offset : offset + info["chunk"]],
            )
        return self.post(f"/uploads/{info['id']}/finish", {}, actor, status)

    def run(self):
        from services.workflows.engine import drain

        return drain(self.db)

    def release(self, rid, actor="复核", status=200):
        path = f"/ops/requests/{rid}"
        token = self.get(path, actor).get("reviewToken")
        return self.post(path + "/release", {"reason": "已逐项核对", "expected": token}, actor, status)


@contextmanager
def isolated_db(tmp_path):
    dsn = os.getenv("YEZHOU_TEST_DSN")
    cfg = Settings(tmp_path, dsn)
    if not dsn:
        yield cfg
        return
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    from services.db import uid

    if conninfo_to_dict(cfg.dsn).get("dbname") != "yezhou_test":
        raise ValueError("仅允许本机专用测试库 yezhou_test")
    schema = uid("qa_")
    with psycopg.connect(cfg.dsn, autocommit=True) as connection:
        ident = sql.Identifier(schema)
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(ident))
        try:
            cfg.dsn = make_conninfo(cfg.dsn, options="-csearch_path=" + schema)
            yield cfg
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(ident))


@pytest.fixture
def api(tmp_path):
    with isolated_db(tmp_path) as cfg:
        app = create_app(cfg)
        with TestClient(app, raise_server_exceptions=True) as http:
            c = Client(http, app.state.db)
            c.login("甲")
            yield c
