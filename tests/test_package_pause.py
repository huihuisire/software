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


def test_limited_buyer_daily_limit_rolls_back_whole_import_and_reopens_at_midnight(api, monkeypatch):
    from services.api import trade
    from services.catalog import DAY
    from services.db import now

    first = api.order(buyer="乙")["code"]
    # Start on the next Beijing calendar day so an older paid right is not counted.
    start = ((now() + 8 * 3600000) // DAY + 1) * DAY - 8 * 3600000
    clock = start + DAY - 1
    monkeypatch.setattr(trade, "now", lambda: clock)
    control = {
        "mode": "limited",
        "issue": True,
        "dispatch": False,
        "deliver": True,
        "allowlist": ["甲"],
        "daily": 2,
        "reason": "限定每日演练两份",
    }
    api.post("/ops/packages/manual", {**control, "allowlist": []}, "管理员", 422)
    api.post("/ops/packages/manual", control, "管理员")

    def push(rows, status):
        return api.post(
            "/ops/orders/import", {"orders": rows, "reason": "白名单限额演练"}, "财务", status
        )

    for account in [None, "乙"]:
        push([api.trade(buyer=account)], 403)
    a = api.trade(buyer="甲", units=2)
    b = api.trade(buyer="甲")
    push([a, b], 409)
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM orders") == 1
        assert t.scalar("SELECT COUNT(*) FROM rights") == 1
        assert t.scalar("SELECT COUNT(*) FROM trade_events") == 1
    assert len(push([a], 200)[0]["items"]) == 2
    assert push([a], 200)[0]["duplicate"]
    push([b], 409)
    clock += 1
    assert len(push([b], 200)[0]["items"]) == 1
    assert api.post("/claims", {"code": first}, "乙")["id"]
