"""Production entry contracts, using a fresh private directory for every test."""

import io
import json
import secrets
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace
from zipfile import ZipFile

import pyotp
import pytest
from fastapi.testclient import TestClient

from infra.ops import restore
from services import storage
from services.config import Settings
from services.live.application import create_app
from services.live.identity import provision
from services.live.recovery import recover, snapshot
from services.live.runtime import LiveSettings, initialize

ORIGIN = "https://orders.example.org"


@pytest.fixture()
def live(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    key = tmp_path / "outside.key"
    key.write_bytes(secrets.token_bytes(32))
    key.chmod(0o600)
    for k, v in {
        "YEZHOU_MODE": "live",
        "YEZHOU_HOME": str(home),
        "YEZHOU_KEY_PATH": str(key),
        "YEZHOU_ORIGIN": ORIGIN,
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("YEZHOU_DEMO_DSN", raising=False)
    db = initialize()
    account = dict(account="operator", factor=pyotp.random_base32(), password=secrets.token_urlsafe(24))
    with monkeypatch.context() as scope:
        scope.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(account).encode())))
        provision(db)
    app = create_app()
    with TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN}) as client:
        auth = client.post(
            "/api/ops/auth/login", json={**account, "factor": pyotp.TOTP(account["factor"]).now()}
        )
        assert auth.status_code == 200 and set(auth.json()) == {"token", "account", "role"}
        owner = {"Authorization": "Bearer " + auth.json()["token"]}
        yield db, client, owner


def commission(client, owner, number):
    data = dict(service="manual", shop="产品", source="internal", child=number, amount=0, verified=True)
    r = client.post("/api/ops/orders", json=data, headers=owner)
    assert r.status_code == 200
    return r.json()["code"]


def test_live_entry_and_private_restore(live, tmp_path):
    db, http, staff = live
    with db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM accounts") == 1
        assert t.scalar("SELECT COUNT(*) FROM packages") == 5
    assert http.get("/api/health").json()["mode"] == "live"
    assert http.get("/api/me/requests").status_code == 401
    assert http.post("/api/demo/orders", json={}).status_code == 404
    code = commission(http, staff, "YZ-ORDER-01")
    creds = {"code": code, "password": secrets.token_urlsafe(16), "action": "activate"}
    session = http.post("/api/auth/customer", json=creds).json()
    rid = session["request"]
    user = {"Authorization": "Bearer " + session["token"]}
    assert http.post("/api/auth/customer", json=creds).status_code == 409
    view = http.get("/api/me/requests/" + rid, headers=user).json()
    assert not view["test"] and view["draft"]["fields"]["source"] == "上传截图"
    assert "audit" not in view and "candidates" not in view
    assert http.get("/api/ops/status", headers=staff).json()["sales"] == 0
    order = http.get("/api/ops/orders", headers=staff).json()[0]
    assert (
        http.post(
            "/api/ops/orders/" + order["id"] + "/refund", json={"reason": "无收款"}, headers=staff
        ).status_code
        == 409
    )
    with db.tx() as t:
        storage.put(t, rid, "original", "sample", "source.txt", "业务原件".encode())
    made = snapshot(db)
    assert made["objects"] == 1 and made["orders"] == 1
    path = db.cfg.home / "snapshots" / made["snapshot"]
    assert "vault.key" not in ZipFile(path).namelist()
    with pytest.raises(ValueError, match="运行环境"):
        restore(path, tmp_path / "wrong", tmp_path / "outside.key")
    target = tmp_path / "restored"
    recover(path, target)
    assert not (target / "vault.key").exists()
    with closing(sqlite3.connect(target / "business.sqlite")) as c:
        assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    assert http.post("/api/auth/logout", json={}, headers=user).status_code == 200
    assert http.post("/api/auth/customer", json={**creds, "action": "login"}).json()["request"] == rid


def test_live_settings_fail_closed(live, monkeypatch):
    with pytest.raises(RuntimeError):
        Settings.local()
    monkeypatch.setenv("YEZHOU_ORIGIN", "http://orders.example.org")
    with pytest.raises(RuntimeError, match="HTTPS"):
        LiveSettings()
    monkeypatch.setenv("YEZHOU_ORIGIN", ORIGIN)
    monkeypatch.setenv("YEZHOU_MODE", "demo")
    with pytest.raises(RuntimeError, match="生产配置"):
        LiveSettings()


def test_reset_preserves_one_order_and_closes_other_sessions(live):
    db, http, staff = live
    number = "RESET-102"
    code = commission(http, staff, number)
    credentials = {"code": code, "password": secrets.token_urlsafe(20), "action": "activate"}
    session = http.post("/api/auth/customer", json=credentials).json()
    original = {"Authorization": "Bearer " + session["token"]}
    order = http.get("/api/ops/orders", headers=staff).json()[0]
    assert order["can_reset"] and session["request"] == order["request_id"]
    path = "/api/ops/rights/" + order["right_id"] + "/reset"
    params = {"child": number, "verified": True, "reason": "原订单本人找回"}
    assert http.post(path, headers=staff, json={**params, "verified": False}).status_code == 422
    assert http.post(path, headers=staff, json={**params, "child": "OTHER"}).status_code == 409
    first = http.post(path, headers=staff, json=params).json()["code"]
    current = http.post(path, headers=staff, json=params).json()["code"]
    assert current.startswith("YR-") and first != current
    reset = "/api/auth/customer/reset"
    data = {"password": secrets.token_urlsafe(20), "code": code, "reset": current}
    assert http.post(reset, json={**data, "reset": first}).status_code == 401
    assert http.get("/api/me/requests", headers=original).status_code == 200
    result = http.post(reset, json=data)
    assert result.status_code == 200 and result.json()["request"] == session["request"]
    assert result.json()["account"] == session["account"]
    assert http.get("/api/me/requests", headers=original).status_code == 401
    assert http.post(reset, json=data).status_code == 401
    new = {"Authorization": "Bearer " + result.json()["token"]}
    assert http.get("/api/me/requests", headers=new).json()[0]["id"] == session["request"]
    with db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM requests") == 1
        assert t.scalar("SELECT COUNT(*) FROM live_resets") == 0
        for value in (current, code, data["password"]):
            assert value not in str(t.all("SELECT * FROM audit"))


def test_expired_approvals_and_recovery_clear_pending_codes(live, tmp_path):
    db, http, staff = live
    number = "RESET-103"
    code = commission(http, staff, number)
    credentials = {"code": code, "password": secrets.token_urlsafe(20), "action": "activate"}
    assert http.post("/api/auth/customer", json=credentials).status_code == 200
    order = http.get("/api/ops/orders", headers=staff).json()[0]
    path = "/api/ops/rights/" + order["right_id"] + "/reset"
    params = {"child": number, "verified": True, "reason": "原订单本人找回"}
    pending = http.post(path, headers=staff, json=params).json()["code"]
    target = tmp_path / "backup-check"
    recover(db.cfg.home / "snapshots" / snapshot(db)["snapshot"], target)
    with closing(sqlite3.connect(target / "business.sqlite")) as con:
        assert con.execute("SELECT COUNT(*) FROM live_resets").fetchone()[0] == 0
    with db.tx() as t:
        t.execute("UPDATE live_resets SET expires=1")
    body = {"code": code, "reset": pending, "password": secrets.token_urlsafe(20)}
    assert http.post("/api/auth/customer/reset", json=body).status_code == 401


def test_guide_has_no_customer_data_and_tracks_only_chosen_scope(live, monkeypatch):
    db, http, staff = live
    monkeypatch.setenv("YEZHOU_SHOP_HOSTS", "shop.example.org")
    guide = "/api/public/guides/manual"
    manage = "/api/ops/guides"
    public = http.get(guide).json()
    assert public == {"service": "manual", "enabled": True, "shop": ""}
    assert http.get("/api/public/guides/pilot").status_code == 404
    assert http.get(manage, headers=staff).json()["metrics"] == []
    shop = "https://shop.example.org/goods?id=234"
    link = {"shop": shop, "verified": True, "reason": "核对所购服务"}
    assert http.post(manage + "/manual", json=link, headers=staff).status_code == 200
    assert http.get(guide).json()["shop"] == shop
    for invalid in [
        "http://shop.example.org/goods",
        "https://other.example.org/goods",
        shop + "&session=visitor",
    ]:
        assert (
            http.post(manage + "/manual", json={**link, "shop": invalid}, headers=staff).status_code
            == 422
        )
    request = {"channel": "article", "consent": True}
    assert http.post(guide + "/inquiries", json={**request, "consent": False}).status_code == 422
    assert http.post(guide + "/inquiries", json={**request, "checks": [1, 2]}).status_code == 422
    inquiry = http.post(guide + "/inquiries", json=request).json()["code"]
    assert inquiry.startswith("YQ-")
    with db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM orders") == 0
        assert t.scalar("SELECT COUNT(*) FROM rights") == 0
        assert inquiry not in str(t.all("SELECT * FROM live_inquiries"))
    order = {
        "shop": "验证店铺",
        "child": "ORDER-162",
        "verified": True,
        "service": "manual",
        "source": "external",
        "amount": 100,
        "inquiry": inquiry,
    }
    path = "/api/ops/orders"
    assert (
        http.post(path, headers=staff, json={**order, "source": "internal", "amount": 0}).status_code
        == 422
    )
    assert http.post(path, headers=staff, json={**order, "service": "works"}).status_code == 409
    assert http.get(path, headers=staff).json() == []
    created = http.post(path, headers=staff, json=order)
    assert created.status_code == 200
    assert http.post(path, headers=staff, json={**order, "child": "ORDER-163"}).status_code == 409
    assert len(http.get(path, headers=staff).json()) == 1
    assert http.get(manage, headers=staff).json()["metrics"] == [
        {"service": "manual", "channel": "article", "consultations": 1, "paid": 1}
    ]
    assert (
        http.post(
            path + "/" + created.json()["id"] + "/refund",
            json={"reason": "核对原订单退款"},
            headers=staff,
        ).status_code
        == 200
    )
    assert http.get(manage, headers=staff).json()["metrics"][0]["paid"] == 0
    assert (
        http.post(
            "/api/ops/packages/manual",
            headers=staff,
            json={"issue": False, "deliver": True, "reason": "暂停发码"},
        ).status_code
        == 200
    )
    assert http.get(guide).json() == {**public, "enabled": False}
    assert http.post(guide + "/inquiries", json=request).status_code == 409
