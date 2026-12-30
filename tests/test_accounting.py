from services.catalog import DAY
from services.db import now


def test_paid_denominator_and_profit(api):
    first = api.order()
    second = api.order()
    api.post("/ops/orders/" + second["order"] + "/refund", {"reason": "原店退款"}, "财务")
    assert not api.get("/ops/business", "财务")["rows"]
    q = "/ops/business?test=true"
    entry = api.get(q, "财务")["rows"][0]
    assert entry["count"] == 2 and entry["unattended"] == 0 and entry["refunded"] == 1
    assert entry["netPerOrder"] is None
    for n, item in enumerate([first, second]):
        for kind, cents in {
            "model": 1,
            "compute": 2,
            "channel": 100,
            "marketing": 1000,
            "labor": 800,
        }.items():
            body = {
                "id": f"fee-{n}-{kind}",
                "kind": kind,
                "cents": cents,
                "seconds": 300 if kind == "labor" else 0,
                "reason": "核对账簿",
            }
            url = "/ops/rights/" + item["right"] + "/costs"
            api.post(url, body, "财务")
            api.post(url, body, "财务")
            api.post(url, {**body, "cents": 50}, "财务", 409)
    report = api.get(q, "管理员")["rows"][0]
    assert report["netPerOrder"] == (19900 - 2 * 1903) / 2
    assert report["manualMinutes"] == 5
    assert report["unfinished"] == 1
    api.get(q, "营销", 403)
    assert not api.get(q + "&until=" + str(now() - DAY), "财务")["rows"]


def test_order_with_early_refund_in_denominator(api):
    row = api.trade(units=2)
    api.post(
        "/ops/orders/import",
        {"orders": [{**row, "kind": "refund", "event": "first-refund"}, row], "reason": "乱序演练"},
        "财务",
    )
    report = api.get("/ops/business?test=true", "财务")["rows"][0]
    assert report["count"] == 2 and report["refunded"] == 2
