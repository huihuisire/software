"""Recovery and delivery boundaries frozen before the last acceptance run."""

from concurrent.futures import ThreadPoolExecutor

from conftest import MANUAL
from test_intake import picture
from test_market import APP, FILES

from services.db import now
from services.workflows import engine

WHY = {"reason": "演练核对恢复边界"}


def test_pausing_and_replacing_only_reviewed_result(api):
    order = api.order()
    rid = api.submit(order["code"])
    op = f"/ops/requests/{rid}"
    mine = f"/me/requests/{rid}"
    api.run()
    api.release(rid)
    original = api.get(mine)["results"]
    cutoff = now()
    assert api.get("/ops/orders", "财务")[0]["request_id"] == rid
    api.get(op, "财务", 403)
    old = "/me/results/" + original[0]["id"] + "/download"
    with api.db.tx() as t:
        t.execute("UPDATE packages SET deliver=0 WHERE id='manual'")
    assert api.get(mine)["stage"] == "paused" and "results" not in api.get(mine)
    assert api.get("/me/requests")[0]["stage"] == "paused"
    api.get(old, status=404)
    with api.db.tx() as t:
        t.execute("UPDATE packages SET deliver=1 WHERE id='manual'")
    api.post(op + "/rebuild", WHY, "客服", 403)
    api.post(op + "/rebuild", WHY, "复核")
    api.post(op + "/rebuild", WHY, "复核", 409)
    # A replacement must be reviewed. The previous approved pair stays together.
    before = api.get(old, binary=True)
    api.run()
    assert api.get(mine)["results"] == original
    assert api.get(old, binary=True) == before
    stale = {**WHY, "expected": "invalid"}
    api.post(op + "/release", stale, "复核", 409)
    expected = api.get(op, "复核")["reviewToken"]
    api.post(op + "/release", {**WHY, "expected": expected}, "复核")
    first_delivery = api.get(f"/ops/business?test=true&cutoff={cutoff}", "财务")["rows"][0]
    assert first_delivery["delivered"] == 1 and first_delivery["unfinished"] == 0
    assert api.get("/ops/business?test=true&cutoff=0", "财务")["rows"] == []
    api.get(old, status=404)
    latest = api.get(mine)["results"]
    assert len(latest) == 2 and {r["id"] for r in latest}.isdisjoint(r["id"] for r in original)
    with api.db.tx(False) as t:
        assert t.scalar("SELECT count(DISTINCT set_id) FROM results WHERE status='active'") == 1
        assert t.scalar("SELECT count(*) FROM results WHERE status='superseded'") == 2
    # A racing read either finishes before the refund starts or is refused.
    api.login("财务")
    with ThreadPoolExecutor(max_workers=6) as pool:
        reads = [
            pool.submit(
                api.http.get,
                "/api/me/results/" + latest[0]["id"] + "/download",
                headers={"Authorization": "Bearer " + api.tokens["甲"]},
            )
            for _ in range(5)
        ]
        api.post("/ops/orders/" + order["order"] + "/refund", WHY, "财务")
    assert all(r.result().status_code in (200, 404) for r in reads)
    api.get("/me/results/" + latest[0]["id"] + "/download", status=404)
    api.post(op + "/rebuild", WHY, "复核", 409)


def test_takeover_both_market_channels(api):
    rid = api.submit(api.order("app")["code"], APP, FILES)
    op = "/ops/requests/" + rid
    engine.dispatch(api.db)
    api.post(op + "/takeover", WHY, "复核")
    api.post(op + "/retry", {**WHY, "channel": "小米演练"}, "复核")
    api.run()
    detail = api.get(op, "复核")
    assert detail["state"] == "review" and len(detail["candidates"]) == 2
    assert len([row for row in detail["runs"] if row["state"] == "succeeded"]) == 2
    api.release(rid)


def test_agency_partial_receipt_survives_takeover(api):
    rid = api.submit(api.order("app", agency=True, sku="APP-AGENCY", amount=49900)["code"], APP, FILES)
    op = "/ops/requests/" + rid
    api.run()
    body = {**WHY, "channel": "华为演练", "receipt": "DEMO-abc", "status": "approved"}
    api.post(op + "/markets", body, "复核")
    api.post(op + "/takeover", WHY, "复核")
    api.post(op + "/retry", {**WHY, "channel": "华为演练"}, "复核", 422)
    api.post(op + "/retry", {**WHY, "channel": "小米演练"}, "复核")
    api.run()
    assert api.get(op, "复核")["state"] == "market_review"
    api.post(
        op + "/markets",
        {**body, "channel": "小米演练", "receipt": "DEMO-xyz", "status": "rejected"},
        "复核",
    )
    api.release(rid)
    assert {m["state"] for m in api.get("/me/requests/" + rid)["markets"]} == {"审核通过", "审核未通过"}


def test_expired_task_replaced_and_cleared(api):
    fields = {**MANUAL, "source": "上传截图", "step1": "登录", "step2": "查询", "step3": "核对"}
    rid = api.submit(
        api.order()["code"],
        fields,
        {"screen1": ("首页.png", picture("blue")), "screen3": ("末页.png", picture("green"))},
    )
    api.run()
    mine = "/me/requests/" + rid
    old = api.get(mine)["task"]
    with api.db.tx() as t:
        t.execute("UPDATE tasks SET due=0")
    engine.maintenance(api.db)
    assert "过期" in api.get(mine)["notice"] and "task" not in api.get(mine)
    api.post("/me/tasks/" + old["id"] + "/complete", {"confirmed": True}, status=409)
    task = api.post(
        "/ops/requests/" + rid + "/tasks", {**WHY, "kind": "file", "slot": "screen2"}, "客服"
    )
    assert not api.get(mine)["notice"]
    file = api.upload(rid, "screen2", "第二页.png", picture("red"), task["id"])
    api.post("/me/tasks/" + task["id"] + "/complete", {"file": file["file"]})
    api.run()
    assert not api.get(mine)["notice"]
    api.release(rid)


def test_notice_failure_backlog_redelivery(api, monkeypatch):
    rid = api.submit(api.order()["code"])
    api.run()
    api.release(rid)
    original = engine.receive

    def fail_notice(t, e):
        if e["kind"] == "notice":
            raise OSError("internal transport")
        original(t, e)

    monkeypatch.setattr(engine, "receive", fail_notice)
    with api.db.tx() as t:
        t.execute("UPDATE events SET created=? WHERE status='pending'", (now() - 245000,))
    engine.maintenance(api.db)
    for _ in range(3):
        with api.db.tx() as t:
            t.execute("UPDATE events SET available=0")
        engine.dispatch(api.db)
    failure = next(e for e in api.get("/ops/events", "管理员") if e["status"] == "failed")
    assert api.get("/me/requests/" + rid)["results"]
    tickets = api.get("/ops/tickets", "管理员")
    assert {"投递失败 notice", "事件积压"} <= {x["kind"] for x in tickets}
    monkeypatch.setattr(engine, "receive", original)
    retry = "/ops/events/" + failure["id"] + "/redeliver"
    api.post(retry, WHY, "管理员")
    engine.dispatch(api.db)
    api.post(retry, WHY, "管理员", 409)
    with api.db.tx(False) as t:
        assert t.scalar("SELECT count(*) FROM messages WHERE dedup=?", failure["dedup"]) == 1
