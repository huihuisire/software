"""A pilot draft can opt in to a scope check without being sent to production."""

import pytest
from test_pilot import inputs

from services.db import now
from services.storage import redact_expired

ASK = {"revision": 1, "action": "request"}
WHY = {"reason": "已在演练店铺核对范围"}
DEFAULT = inputs("任务看板")


def prepare(api, **patch):
    rid = api.post("/claims", {"code": api.order("pilot")["code"]})["id"]
    api.post(f"/requests/{rid}/draft", {"fields": {**DEFAULT, **patch}, "revision": 0})
    return rid


def get_quote(api, rid):
    return api.get("/me/requests/" + rid)["draft"].get("quote")


@pytest.mark.parametrize(
    ("fields", "label"),
    [
        ({"delivery": "其他交付形态，需核价"}, "交付形态"),
        ({"rights": "需另行商议"}, "权属"),
        ({"roles": ["只读成员"]}, "角色"),
        ({"modules": ["状态统计"]}, "业务模块"),
    ],
)
def test_quote_only_for_draft_owner_no_fields_or_contact(api, fields, label):
    rid = prepare(api, **fields)
    path = f"/requests/{rid}/quote"
    api.post(f"/requests/{rid}/submit", {"revision": 1}, status=422)
    assert not api.get("/ops/leads", "营销") and not get_quote(api, rid)
    for actor, code in [("乙", 404), ("营销", 403), ("试点", 403), ("管理员", 403)]:
        api.post(path, ASK, actor, code)
    api.post(path, {**ASK, "revision": 0}, status=409)
    api.post(path, {**ASK, "message": "请代填价格"}, status=422)
    request = api.post(path, ASK)
    assert request == api.post(path, ASK) == get_quote(api, rid)
    assert set(request) == {"id", "state", "scope"} and request["state"] == "pending"
    assert request["scope"] == label
    (lead,) = api.get("/ops/leads", "营销")
    assert lead["id"] == request["id"] and lead["ticket"] and lead["readiness"] == label
    assert rid not in str(lead) and DEFAULT["title"] not in str(lead)
    assert "quote" not in str(api.get("/me/requests"))
    assert not api.get("/me/consents")["marketing"]
    with api.db.tx(False) as t:
        assert not t.one("SELECT id FROM runs WHERE request_id=?", rid)
        assert t.scalar("SELECT COUNT(*) FROM leads WHERE account IS NULL AND visitor IS NULL") == 1
        assert not t.one("SELECT id FROM tickets WHERE ref=?", rid)
    api.get("/ops/requests/" + rid, "营销", 403)
    api.post("/ops/tickets/" + lead["ticket"] + "/resolve", WHY, "营销")
    assert get_quote(api, rid) == {**request, "state": "resolved"}
    assert api.post(path, ASK)["state"] == "resolved"
    api.post(f"/requests/{rid}/submit", {"revision": 1}, status=422)
    assert "results" not in api.get("/me/requests/" + rid)


def test_withdrawal_retries_and_new_request_do_not_race(api):
    rid = prepare(api, rights="需另行商议")
    path = f"/requests/{rid}/quote"
    first = api.post(path, ASK)
    cancel = {**ASK, "action": "cancel", "previous": first["id"]}
    result = api.post(path, cancel)
    assert result == api.post(path, cancel) == get_quote(api, rid)
    assert result["state"] == "cancelled"
    api.post(path, ASK, status=409)
    new = api.post(path, {**ASK, "previous": first["id"]})
    assert new["state"] == "pending" and new["id"] != first["id"]
    api.post(path, cancel, status=409)
    assert get_quote(api, rid) == new
    assert sum(bool(x["ticket"]) for x in api.get("/ops/leads", "营销")) == 1


def test_quote_scope_is_frozen_across_draft_updates_and_resolution(api):
    rid = prepare(api, roles=["只读成员"])
    path = f"/requests/{rid}/quote"
    first = api.post(path, ASK)
    (lead,) = api.get("/ops/leads", "营销")
    assert first["scope"] == "角色"
    fields = {**DEFAULT, "rights": "需另行商议", "delivery": "其他交付形态，需核价"}
    api.post(f"/requests/{rid}/draft", {"fields": fields, "revision": 1})
    next_ask = {**ASK, "revision": 2, "previous": first["id"]}
    assert get_quote(api, rid) == first
    api.post(path, next_ask, status=409)
    api.post("/ops/tickets/" + lead["ticket"] + "/resolve", WHY, "营销")
    api.post(path, {**ASK, "revision": 2}, status=409)
    again = api.post(path, next_ask)
    assert again["id"] != first["id"] and again["scope"] == "权属、交付形态"
    assert api.post(path, next_ask) == get_quote(api, rid) == again
    assert {item["readiness"]: item["state"] for item in api.get("/ops/leads", "营销")} == {
        "角色": "resolved",
        "权属、交付形态": "pending",
    }


@pytest.mark.parametrize("closure", ["submit", "refund", "expired"])
def test_closing_or_submitting_cancels_pending_and_locks_quote(api, closure):
    rid = prepare(api, roles=["只读成员"])
    path = f"/requests/{rid}"
    api.post(path + "/quote", ASK)
    (lead,) = api.get("/ops/leads", "营销")
    if closure == "submit":
        api.post(path + "/draft", {"fields": DEFAULT, "revision": 1})
        api.post(path + "/submit", {"revision": 2})
    if closure == "refund":
        order = api.get("/ops/orders", "财务")[0]
        api.post(f"/ops/orders/{order['id']}/refund", WHY, "财务")
    if closure == "expired":
        with api.db.tx() as t:
            t.execute("UPDATE requests SET updated=0 WHERE id=?", (rid,))
            redact_expired(t, now())
    api.post(path + "/quote", ASK, status=409)
    assert "draft" not in api.get("/me/requests/" + rid)
    (closed,) = api.get("/ops/leads", "营销")
    assert closed["state"] == "cancelled" and closed["ticket"] is None
    api.post("/ops/tickets/" + lead["ticket"] + "/resolve", WHY, "营销", 404)


def test_no_implicit_handoff_on_normal_order(api):
    pilot = prepare(api)
    api.post(f"/requests/{pilot}/quote", ASK, status=422)
    other = api.post("/claims", {"code": api.order()["code"]})["id"]
    api.post(f"/requests/{other}/quote", {**ASK, "revision": 0}, status=409)
    assert not api.get("/ops/leads", "营销")
