from test_registration import SOFT, SOFT_FILES

from services.catalog import DAY
from services.db import now, sha
from services.workflows.engine import maintenance


def test_signature_content_sealed_and_terminal_payloads_removed(api):
    rid = api.submit(api.order("software")["code"], SOFT, SOFT_FILES)
    api.run()
    task = api.post(
        "/ops/requests/" + rid + "/tasks", {"kind": "sign", "reason": "核对签署内容"}, "复核"
    )["id"]
    message = api.get("/me/requests/" + rid)["task"]["content"]
    assert SOFT["owner"] in message
    with api.db.tx(False) as t:
        assert SOFT["owner"] not in str(t.one("SELECT * FROM tasks WHERE id=?", task))
    api.post("/me/tasks/" + task + "/complete", {"confirmed": True})
    api.post("/ops/requests/" + rid + "/revoke", {"reason": "演练终止账号授权"}, "复核")
    maintenance(api.db)
    with api.db.tx() as t:
        assert t.scalar("SELECT evidence FROM tasks WHERE id=?", task) == sha(message.encode())
        assert t.scalar("SELECT redacted FROM requests WHERE id=?", rid) is None
        t.execute("UPDATE requests SET closed=? WHERE id=?", (now() - 31 * DAY, rid))
    maintenance(api.db)
    maintenance(api.db)
    with api.db.tx(False) as t:
        assert t.scalar("SELECT redacted FROM requests WHERE id=?", rid)
        assert t.scalar("SELECT content FROM tasks WHERE id=?", task) is None
        assert t.scalar("SELECT manifest FROM inputs WHERE request_id=?", rid) == "{}"
        assert not t.scalar("SELECT COUNT(*) FROM blobs WHERE request_id=? AND deleted IS NULL", rid)
        assert not t.scalar("SELECT COUNT(*) FROM uploads WHERE request_id=?", rid)
        assert not t.scalar("SELECT evidence FROM runs WHERE request_id=?", rid)
        assert t.scalar("SELECT COUNT(*) FROM audit WHERE ref=? AND action='到期清理业务内容'", rid) == 1
    assert api.get("/ops/requests/" + rid, "复核")["fields"] == {}
    assert api.get("/me/requests/" + rid)["stage"] == "withdrawn"


def test_idle_draft_expires_without_erasing_inflight_orders(api):
    rid = api.post("/claims", {"code": api.order()["code"]})["id"]
    api.post("/requests/" + rid + "/draft", {"fields": {"title": "不可留存的草稿"}})
    live = api.submit(api.order()["code"])
    with api.db.tx() as t:
        t.execute("UPDATE requests SET updated=?", (now() - 31 * DAY,))
    maintenance(api.db)
    assert api.get("/me/requests/" + rid)["stage"] == "draft_expired"
    assert "draft" not in api.get("/me/requests/" + rid)
    api.post("/requests/" + rid + "/draft", {"fields": {}}, status=409)
    assert api.get("/ops/requests/" + live, "复核")["fields"]["title"]
    assert api.get("/me/requests/" + live)["stage"] == "received"
