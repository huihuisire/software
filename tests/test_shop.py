from concurrent.futures import ThreadPoolExecutor

from services.api.trade import Trade
from services.db import now, pack
from services.security import digest
from services.workflows.engine import dispatch


def send(api, row, status=200):
    ts = now()
    signed = pack(Trade(**row).model_dump())
    signature = digest(api.db.cfg, "demo-shop", f"{ts}.{signed}")
    r = api.http.post(
        "/api/integrations/demo-shop",
        json=row,
        headers={"X-Signature": signature, "X-Timestamp": str(ts)},
    )
    assert r.status_code == status, r.text
    return r.json()


def test_trade_callback(api):
    row = api.trade(buyer="甲")
    send(api, row, 403)
    api.post("/integrations/demo-shop", row, None, 403)
    with api.db.tx() as t:
        t.execute("UPDATE packages SET dispatch=1 WHERE id='manual'")
    send(api, {**row, "buyer": None}, 403)
    send(api, {**row, "amount": 1200}, 422)
    with ThreadPoolExecutor(8) as pool:
        receipts = list(pool.map(lambda _: send(api, row), range(8)))
    assert sum(len(i["items"]) for i in receipts) == 1
    dispatch(api.db)
    dispatch(api.db)
    right = api.get("/ops/orders", "财务")[0]["entitlement"]
    path = "/me/dispatches/" + right + "/open"
    api.post(path, {}, "乙", 404)
    code = api.post(path, {})
    api.post(path, {}, "甲", 404)
    api.post("/claims", code)
    send(api, {**row, "kind": "refund", "event": "evt-refund"})
    send(api, {**row, "event": "late-2"})
    api.post("/claims", code, "甲", 404)
    assert api.get("/ops/orders", "财务")[0]["state"] == "frozen"


def test_receipt_query_first(api):
    with api.db.tx() as t:
        t.execute("UPDATE packages SET dispatch=1 WHERE id='manual'")
    res = send(api, api.trade(buyer="甲"))
    right = res["items"][0]["right"]
    path = "/ops/dispatches/" + right + "/verify"
    reason = {"reason": "核对回执"}
    api.post(path, {**reason, "status": "unknown"}, "财务")
    dispatch(api.db)
    api.post("/ops/rights/" + right + "/reissue", reason, "财务", 409)
    api.post(path, {**reason, "status": "failed"}, "财务", 409)
    api.post(path, {**reason, "status": "failed", "lookup": True}, "财务")
    assert api.post("/ops/rights/" + right + "/reissue", reason, "财务")["code"].startswith("YZ-")


def test_pause_and_reconcile(api):
    item = api.order()
    rid = api.submit(item["code"])
    body = {
        "mode": "paused",
        "issue": False,
        "deliver": True,
        "dispatch": False,
        "daily": 10,
        "allowlist": [],
        "reason": "暂停试单",
    }
    api.post("/ops/packages/manual", body, "管理员")
    api.post("/ops/orders/import", {"orders": [api.trade()], "reason": "试单拦截"}, "财务", 409)
    assert api.get("/me/requests/" + rid)["stage"] == "received"
    assert api.post("/ops/reconcile", {"reason": "核对台账"}, "财务")["mismatches"] == 0


def test_receipt_confirmed_after_lookup_closes_ticket(api):
    with api.db.tx() as t:
        t.execute("UPDATE packages SET dispatch=1 WHERE id='manual'")
    right = send(api, api.trade(buyer="甲"))["items"][0]["right"]
    path = "/ops/dispatches/" + right + "/verify"
    api.post(path, {"status": "unknown", "reason": "查询发送结果"}, "财务")
    api.post(
        path,
        {"lookup": True, "status": "confirmed", "receipt": "DEMO-sent", "reason": "已经核对"},
        "财务",
    )
    assert not [t for t in api.get("/ops/tickets", "财务") if t["state"] == "open"]
    assert len(api.get("/me/dispatches")) == 1
    assert api.get("/me/dispatches", "乙") == []


def test_notifications_are_private_and_transactional_only(api):
    rid = api.submit(api.order()["code"])
    dispatch(api.db)
    # The first dispatch commits the processing notice as a new outbox event.
    dispatch(api.db)
    notices = api.get("/me/inbox")
    assert {e["kind"] for e in notices} == {"received", "processing"}
    assert all(set(m) == {"id", "ref", "created", "kind"} and m["ref"] == rid for m in notices)
    assert not api.get("/me/inbox", "乙")
    api.post("/me/consents", {"purpose": "transaction", "allowed": False})
    api.run()
    api.release(rid)
    dispatch(api.db)
    assert api.get("/me/inbox") == notices
    assert api.get("/me/requests/" + rid)["stage"] == "ready"
