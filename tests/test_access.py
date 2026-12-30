"""Request and account boundaries, independent of presentation."""

import json

import pytest
from fastapi import HTTPException

from services.api.auth import authenticated
from services.config import Settings
from services.db import Database, now
from services.security import digest


def test_high_privilege_revocation_also_covers_pending_login(api):
    auth = "/ops/auth/"
    challenge = api.post(auth + "start", {"account": "财务"}, None)
    token = api.login("复核")
    admin = {"reason": "演练统一撤权"}
    for account in ("财务", "复核"):
        path = "/ops/accounts/" + account
        api.post(path, {**admin, "enabled": False}, "管理员")
        api.post(path, {**admin, "enabled": True}, "管理员")
    api.get("/ops/requests", "复核", 401)
    api.post(
        auth + "login",
        {
            "challenge": challenge["challenge"],
            "otp": challenge["demoOtp"],
            "factor": challenge["demoFactor"],
        },
        None,
        401,
    )
    with api.db.tx(False) as t:
        assert not t.one("SELECT * FROM sessions WHERE digest=?", digest(t.cfg, "session", token))


def test_authorization_rechecked_in_serving_transaction(api):
    scoped = Database(api.db.cfg)
    authenticated(scoped, "Bearer " + api.tokens["甲"])
    api.post("/auth/logout", {})
    with pytest.raises(HTTPException) as blocked, scoped.tx() as t:
        t.audit("sample", "甲", "不应成功")
    assert blocked.value.status_code == 401


def test_invalid_requests_have_no_sensitive_reflection(api):
    c = api.http
    endpoint = "/api/auth/start"
    response = c.post(endpoint, json={"account": "甲"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    assert c.post(endpoint, content=b"0" * 2000001).status_code == 413
    assert c.post(endpoint, content=iter([b"0" * 1300000, b"0" * 800000])).status_code == 413
    assert c.post(endpoint, content=b"{}", headers={"Content-Length": "-1"}).status_code == 400
    value = "YZ-" + "W" * 34
    result = c.post(endpoint, json={"account": value})
    assert result.status_code == 422 and value not in result.text
    result = c.post("/api/ops/auth/login", json={"challenge": "bad", "otp": "000000", "factor": "wrong"})
    assert result.status_code in (401, 422)
    assert c.get("/api/health", headers={"Host": "demo.invalid"}).status_code == 400
    assert c.get("/api/health").headers["cache-control"] == "no-store"
    assert c.get("/api/no-such-route").status_code == 404
    assert value not in json.dumps(api.get("/ops/health", "管理员"))


def test_fail_closed_and_expired_result(api, monkeypatch):
    monkeypatch.setenv("YEZHOU_MODE", "production")
    with pytest.raises(RuntimeError):
        Settings.local()
    rid = api.submit(api.order()["code"])
    api.run()
    api.release(rid)
    details = api.get("/me/requests/" + rid)
    first = details["results"][0]["id"]
    second = details["results"][1]["id"]
    with api.db.tx() as t:
        t.execute(
            "UPDATE blobs SET expires=? WHERE id=(SELECT blob_id FROM results WHERE id=?)",
            (now() - 1, first),
        )
    assert api.get("/me/requests/" + rid)["stage"] == "expired"
    assert api.get("/me/requests")[0]["stage"] == "expired"
    for key in (first, second):
        api.get("/me/results/" + key + "/download", status=404)
    from services.workflows.engine import maintenance

    maintenance(api.db)
    assert api.get("/me/requests/" + rid)["stage"] == "expired"
    with api.db.tx(False) as t:
        assert not t.one("SELECT id FROM results WHERE status='active' AND request_id=?", rid)


def test_codes_are_not_persisted_in_free_text_or_audit(api):
    order = api.order()
    code = order["code"]
    rid = api.post("/claims", {"code": code})["id"]
    api.post("/requests/" + rid + "/draft", {"fields": {"title": code}}, status=422)
    api.post("/ops/requests/" + rid + "/revoke", {"reason": code}, "管理员", 422)
    with api.db.tx(False) as t:
        for table in ("orders", "rights", "requests", "audit", "events", "throttles"):
            assert code not in json.dumps(t.all("SELECT * FROM " + table))
