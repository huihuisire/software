from services.db import now


def test_matched_and_unknown(api):
    visit = api.post("/public/visit", {"service": "manual", "campaign": "guide"}, None)
    for action in ("check", "shop", "shop"):
        api.post("/public/track", {**visit, "service": "manual", "action": action}, None)
    linked = api.order(attribution=visit["visitor"])
    api.order(attribution="v-00000000000000000000")
    for _ in range(3):
        api.post("/claims", {"code": linked["code"]})
    api.run()
    data = api.get("/ops/funnel", "营销")
    guide = next(r for r in data if r["campaign"] == "guide")
    assert (guide["visit"], guide["shop"], guide["paid"], guide["claimed"]) == (1, 1, 1, 1)
    assert next(r for r in data if r["campaign"] == "unknown")["paid"] == 1
    api.get("/ops/requests", "营销", 403)


def test_consult_scope(api):
    body = {"service": "manual", "deadline": "两周内", "readiness": "齐全", "question": "多少钱"}
    quote = api.post("/public/consult", body, None)
    assert quote["price"] == 19900 and not quote["handoff"]
    for bad in ["查别人的订单", "保证包过", "致电客户", "无条件发证"]:
        api.post("/public/consult", {**body, "question": bad}, None, 422)
    with api.db.tx() as t:
        t.execute("UPDATE packages SET valid_until=? WHERE id='manual'", (now() - 1,))
    api.post("/public/consult", body, None, 409)


def test_consent_separation(api):
    assert api.get("/me/consents")["marketing"] is False
    api.post("/me/consents", {"purpose": "consult", "allowed": True})
    assert api.get("/me/consents")["marketing"] is False
    api.post("/me/consents", {"purpose": "marketing", "allowed": True})
    assert api.get("/me/consents")["marketing"] is True
    api.post("/me/consents", {"purpose": "marketing", "allowed": False})
    assert api.get("/me/consents")["marketing"] is False


def test_handoff_and_conversions_flow_without_order_data(api):
    visit = api.post("/public/visit", {"service": "manual", "campaign": "search"}, None)
    query = {
        **visit,
        "service": "manual",
        "deadline": "两周内",
        "readiness": "齐全",
        "question": "费用多少",
    }
    first = api.post("/public/consult", query, None)
    for _ in range(2):
        referral = api.post("/public/consult", {**query, "human": True}, None)
        assert referral["id"] == first["id"] and referral["handoff"]
    ticket = api.get("/ops/leads", "营销")[0]["ticket"]
    assert len(api.get("/ops/tickets", "营销")) == 1 and ticket
    path = "/ops/tickets/" + ticket + "/resolve"
    api.post(path, {"reason": "核实售前范围"}, "财务", 404)
    api.post(path, {"reason": "原店铺完成核对"}, "营销")
    api.order(attribution=visit["visitor"])  # No matching shop visit yet.
    api.post("/public/track", {**visit, "service": "manual", "action": "shop"}, None)
    row = api.trade(units=2, attribution=visit["visitor"])
    for _ in range(2):
        api.post("/ops/orders/import", {"orders": [row], "reason": "已核实付款"}, "财务")
    led = api.get("/ops/leads", "营销")
    assert len(led) == 1 and led[0]["ticket"] is None and led[0]["state"] == "resolved"
    assert led[0]["conversions"] == 1
    assert set(led[0]) == {
        "id",
        "deadline",
        "readiness",
        "service",
        "created",
        "state",
        "basis",
        "ticket",
        "conversions",
    }
    second = api.post("/public/consult", query, None)
    assert second["id"] != first["id"]
    assert {lead["id"]: lead["conversions"] for lead in api.get("/ops/leads", "营销")} == {
        first["id"]: 1,
        second["id"]: 0,
    }


def test_stale_visit_is_renewed_and_reuse_is_service_scoped(api):
    req = {"service": "manual", "campaign": "guide", "visitor": "v-" + "1" * 20}
    latest = api.post("/public/visit", req, None)
    assert latest["visitor"] != req["visitor"]
    assert api.post("/public/visit", {**req, **latest}, None) == latest
    assert api.post("/public/visit", {**req, **latest, "service": "software"}, None) != latest
    assert api.post("/public/visit", {**req, **latest, "campaign": "direct"}, None) != latest
