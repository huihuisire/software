from services.db import now


def test_duplicate_import_and_void(api):
    body = {"orders": [api.trade(units=2)], "reason": "核对店铺"}
    result = api.post("/ops/orders/import", body, "财务")[0]
    assert len(result["items"]) == 2
    assert api.post("/ops/orders/import", body, "财务")[0]["items"] == []
    assert len(api.get("/ops/orders", "财务")) == 2
    item = result["items"][0]
    api.post(f"/ops/rights/{item['right']}/void", {"reason": "误发撤销"}, "财务")
    api.post("/claims", {"code": item["code"]}, "甲", 404)
    new = api.post(f"/ops/rights/{item['right']}/reissue", {"reason": "重新发码"}, "财务")
    assert new["code"] != item["code"]
    api.post("/claims", new)
    api.post(f"/ops/rights/{item['right']}/reissue", {"reason": "重复发码"}, "财务", 409)


def test_tombstone_and_merchant(api):
    paid = api.trade()

    def send(row, status=200):
        return api.post("/ops/orders/import", {"orders": [row], "reason": "核对店铺"}, "财务", status)

    send({**paid, "shop": "other"}, 403)
    send({**paid, "amount": 1}, 422)
    send({**paid, "event": "refund-0", "kind": "refund"})
    assert send(paid)[0]["items"] == []
    assert api.get("/ops/orders", "财务")[0]["refunded"]


def test_expiry_and_logout(api):
    item = api.order()
    with api.db.tx() as t:
        t.execute("UPDATE rights SET expires=?", (now() - 1,))
    api.post("/claims", {"code": item["code"]}, "甲", 410)
    api.post("/auth/logout", {})
    api.get("/ops/orders", "甲", 401)


def test_otp_reuse_and_roles(api):
    c = api.post("/ops/auth/start", {"account": "复核"}, None)
    body = {"challenge": c["challenge"], "otp": c["demoOtp"]}
    api.post("/ops/auth/login", body, None, 401)
    body["factor"] = c["demoFactor"]
    api.post("/ops/auth/login", body, None)
    api.post("/ops/auth/login", body, None, 401)
    api.get("/ops/orders", "甲", 403)
    api.get("/ops/orders", "营销", 403)
    api.get("/ops/orders", "财务")
    api.post("/ops/accounts/财务", {"reason": "演练撤权", "enabled": False}, "管理员")
    api.get("/ops/orders", "财务", 401)
