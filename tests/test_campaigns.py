import pytest
from fastapi import HTTPException

from services.db import now
from services.production.content import check_copy
from services.workflows.publications import tick


def create(api):
    result = api.post(
        "/ops/materials", {"service": "manual", "source": "prepare", "reason": "匿名问题演练"}, "营销"
    )
    assert {m["kind"] for m in result} == {"指南", "图文文案", "短视频脚本"}
    assert all("辅助" in m["body"] and m["basis"] for m in result)
    return result


def approve(api, item):
    api.post("/ops/materials/" + item["id"] + "/approve", {"reason": "已核对套餐范围"}, "营销")


def schedule(api, item, channel="本站", target="", status=200):
    return api.post(
        "/ops/publications",
        {
            "material": item["id"],
            "channel": channel,
            "target": target,
            "due": now(),
            "reason": "排期演练",
        },
        "营销",
        status,
    )


def test_site_and_expiry(api):
    m = create(api)[0]
    schedule(api, m, status=409)
    approve(api, m)
    pub = schedule(api, m)
    assert schedule(api, m)["id"] == pub["id"]
    tick(api.db)
    tick(api.db)
    assert len(api.get("/public/guides", None)) == 1
    with api.db.tx() as t:
        t.execute("UPDATE materials SET expires=? WHERE id=?", (now() - 1, m["id"]))
    assert not api.get("/public/guides", None)
    tick(api.db)
    assert api.get("/ops/publications", "营销")[0]["state"] == "expired"


def test_opt_out_and_no_external(api):
    m, n, _ = create(api)
    approve(api, m)
    approve(api, n)
    schedule(api, m, "站内营销", "甲", 403)
    api.post("/me/consents", {"purpose": "marketing", "allowed": True})
    schedule(api, m, "站内营销", "甲")
    schedule(api, n, "站内营销", "甲", 409)
    api.post("/me/consents", {"purpose": "marketing", "allowed": False})
    tick(api.db)
    assert api.get("/ops/publications", "营销")[0]["state"] == "cancelled"
    assert schedule(api, n, "图文平台")["state"] == "export"
    assert b"demo" in api.get("/ops/materials/" + n["id"] + "/export", "营销", binary=True)
    assert api.get("/public/guides", None) == []


def test_no_unapproved_content(api):
    api.post(
        "/ops/materials",
        {"service": "manual", "source": "prepare", "body": "随意内容", "reason": "越权演练"},
        "营销",
        422,
    )
    for text in ["保证包过", "官方政策规定", "手机号13800000000", "永久有效"]:
        with pytest.raises(HTTPException):
            check_copy("AI 辅助整理 " + text)


def test_external_receipts_need_lookup_and_idempotent_confirmation(api):
    m = create(api)[0]
    approve(api, m)
    publication = schedule(api, m, "图文平台")
    assert publication["state"] == "export"
    path = "/ops/publications/" + publication["id"]
    unknown = {"state": "unknown", "reason": "演练发送超时"}
    api.post(path + "/receipt", unknown, "营销", 403)
    # Synthetic record of an already attempted external operation.
    with api.db.tx() as t:
        t.execute("UPDATE channels SET enabled=1 WHERE id='图文平台'")
        t.execute("UPDATE publications SET state='sent',sent=? WHERE id=?", (now(), publication["id"]))
    api.post(path + "/receipt", unknown, "营销")
    api.post(path + "/withdraw", {"reason": "不可跳过查询"}, "营销", 409)
    confirmed = {"state": "published", "receipt": "DEMO-PUBLISH-001", "reason": "演练查询"}
    api.post(path + "/receipt", confirmed, "营销", 409)
    api.post(path + "/receipt", {**confirmed, "lookup": True}, "营销")
    assert api.post(path + "/receipt", {**confirmed, "lookup": True}, "营销")["duplicate"]
    assert api.get("/ops/publications", "营销")[0]["state"] == "published"
    assert not api.get("/public/guides", None)
    api.post(path + "/withdraw", {"reason": "不能假定外部下架"}, "营销", 409)
    assert not [t for t in api.get("/ops/tickets", "营销") if t["state"] == "open"]


def test_risky_scheduled_material_does_not_block_other_work(api):
    first, second, _ = create(api)
    for item in (first, second):
        approve(api, item)
        schedule(api, item)
    with api.db.tx() as t:
        t.execute("UPDATE materials SET body=? WHERE id=?", ("AI 辅助整理，保证包过", first["id"]))
    tick(api.db)
    live = api.get("/public/guides", None)
    assert len(live) == 1 and live[0]["title"] == second["title"]
    broken = next(p for p in api.get("/ops/publications", "营销") if p["material"] == first["id"])
    assert broken["state"] == "failed" and api.get("/ops/tickets", "营销")[0]["ref"] == broken["id"]


def publish(api, channel="本站", target=""):
    material = create(api)[0]
    approve(api, material)
    placement = schedule(api, material, channel, target)
    tick(api.db)
    return placement["id"]


def test_public_guide_to_download_keeps_history_on_withdrawal(api):
    from infra import samples

    key = publish(api)
    (guide,) = api.get("/public/guides", None)
    assert guide["id"] == key
    source = {"campaign": key, "service": "manual"}
    visit = api.post("/public/visit", source, None)
    assert api.post("/public/visit", {**source, **visit}, None) == visit
    for action in ["check", "check", "shop", "shop"]:
        api.post("/public/track", {**visit, "service": "manual", "action": action}, None)
    payment = {**visit, "nonce": "fe" * 10}
    order = api.post("/demo/orders", payment)
    api.post("/demo/orders", payment, status=409)
    rid = api.submit(order["code"], *samples.manual())
    api.run()
    api.release(rid)
    for item in api.get("/me/requests/" + rid)["results"]:
        for _ in range(2):
            assert api.get("/me/results/" + item["id"] + "/download", binary=True)
    (row,) = api.get("/ops/funnel", "营销")
    assert row == {
        "campaign": key,
        "visit": 1,
        "check": 1,
        "shop": 1,
        "consult": 0,
        "paid": 1,
        "claimed": 1,
        "collected": 1,
        "repeat": 0,
        "publication": {
            "title": guide["title"],
            "kind": guide["kind"],
            "channel": "本站",
            "state": "published",
            "live": True,
        },
    }
    assert rid not in str(row) and visit["visitor"] not in str(row)
    api.get("/ops/funnel", "甲", 403)
    api.post(f"/ops/publications/{key}/withdraw", {"reason": "结束本次演练"}, "营销")
    assert api.get("/public/guides", None) == []
    assert api.post("/public/visit", {**source, **visit}, None) != visit
    history, unknown = api.get("/ops/funnel", "营销")
    assert history == {**row, "publication": {**row["publication"], "state": "withdrawn", "live": False}}
    assert unknown["campaign"] == "unknown" and unknown["visit"] == 1


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE channels SET enabled=0 WHERE id='本站'",
        "UPDATE channels SET expires=0 WHERE id='本站'",
        "UPDATE materials SET status='withdrawn'",
        "UPDATE materials SET expires=0",
        "UPDATE packages SET mode='paused' WHERE id='manual'",
        "UPDATE packages SET valid_until=0 WHERE id='manual'",
        "UPDATE publications SET confirmed=NULL",
    ],
)
def test_stale_links_and_open_pages_do_not_create_new_attribution(api, sql):
    key = publish(api)
    visit = {"campaign": key, "service": "manual"}
    opened = api.post("/public/visit", visit, None)
    with api.db.tx() as t:
        t.execute(sql)
    assert not api.get("/public/guides", None)
    api.post("/public/track", {**opened, "service": "manual", "action": "check"}, None)
    assert api.post("/public/visit", {**visit, **opened}, None) != opened
    prior, other = api.get("/ops/funnel", "营销")
    assert prior["visit"] == 1 and prior["check"] == 0 and prior["publication"]["live"] is False
    assert other["campaign"] == "unknown" and other["visit"] == other["check"] == 1


def test_consent_and_recipient_checked_before_private_attribution(api):
    consent = {"purpose": "marketing", "allowed": True}
    api.post("/me/consents", consent)
    api.post("/me/consents", consent, "乙")
    key = publish(api, "站内营销", "甲")
    assert api.get("/me/promotions")[0]["id"] == key
    assert not api.get("/me/promotions", "乙")
    source = {"campaign": key, "service": "manual"}
    api.post("/public/visit", source, None)
    api.post("/me/visit", source, "乙")
    api.post("/me/visit", source, "营销", 403)
    customer = api.post("/me/visit", source)
    assert api.post("/me/visit", {**source, **customer}) == customer
    api.post("/me/consents", {**consent, "allowed": False})
    assert not api.get("/me/promotions")
    assert api.post("/me/visit", {**source, **customer}) != customer
    data = api.get("/ops/funnel", "营销")
    assert {row["campaign"]: row["visit"] for row in data} == {"inbox": 1, "unknown": 3}
    assert all(s not in str(data) for s in [key, "target", "甲", "乙", "publication"])
    with api.db.tx(False) as t:
        assert not t.one("SELECT id FROM funnel WHERE campaign=?", key)


def test_only_confirmed_matching_public_channel_can_receive_a_visit(api):
    material = create(api)[0]
    approve(api, material)
    key = schedule(api, material, "图文平台")["id"]
    visit = {"campaign": key, "service": "manual"}
    api.post("/public/visit", visit, None)
    with api.db.tx() as t:
        t.execute("UPDATE channels SET enabled=1 WHERE id='图文平台'")
        t.execute("UPDATE publications SET state='sent',sent=? WHERE id=?", (now(), key))
    api.post("/public/visit", visit, None)
    api.post(
        f"/ops/publications/{key}/receipt",
        {"state": "published", "receipt": "DEMO-MATCH-01", "reason": "发布结果已核实"},
        "营销",
    )
    api.post("/public/visit", {**visit, "service": "software"}, None)
    api.post("/me/visit", visit)
    with api.db.tx() as t:
        t.execute("UPDATE channels SET enabled=0 WHERE id='图文平台'")
    api.post("/public/visit", visit, None)
    matched, unknown = api.get("/ops/funnel", "营销")
    assert (matched["campaign"], matched["visit"], unknown["visit"]) == (key, 1, 4)
    assert matched["publication"]["live"] is False
