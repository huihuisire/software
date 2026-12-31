"""A stopped intake must not affect existing claims, including the separate pilot."""

import pytest

from infra import samples


@pytest.mark.parametrize(
    ("service", "sample", "expected"),
    [
        ("manual", samples.manual, "review"),
        ("software", samples.registration, "case"),
        ("works", lambda: samples.registration("美术"), "case"),
        ("acceptance", samples.acceptance, "review"),
        ("app", samples.market, "review"),
        ("pilot", samples.pilot, "review"),
    ],
)
def test_pause_allows_existing_claim_and_blocks_new_trade(api, service, sample, expected):
    code = api.order(service)["code"]
    rid = api.post("/claims", {"code": code})["id"]
    cfg = {
        "mode": "paused",
        "issue": False,
        "dispatch": False,
        "deliver": True,
        "allowlist": [],
        "daily": 10,
        "reason": "演练暂停收单",
    }
    api.post("/ops/packages/" + service, cfg, "管理员")
    blocked = api.post(
        "/ops/orders/import",
        {"orders": [api.trade(service)], "reason": "核对暂停期间的新单"},
        "财务",
        409,
    )
    assert "不接收新订单" in blocked["detail"]
    assert api.submit(code, *sample()) == rid
    api.run()
    row = api.get("/ops/requests/" + rid, "管理员")
    assert row["state"] == expected and row["version"] == 1
    assert set(api.get("/me/requests/" + rid)) <= {
        "id",
        "service",
        "name",
        "notice",
        "stage",
        "test",
        "timeline",
        "updated",
        "markets",
    }
    api.get("/me/requests/" + rid, "乙", 404)
    api.post("/ops/packages/" + service, {**cfg, "mode": "automatic", "issue": True}, "管理员", 409)
    assert api.post("/ops/reconcile", {"reason": "停单期间核对"}, "财务")["mismatches"] == 0
