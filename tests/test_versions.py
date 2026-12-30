"""Cross-device drafts, review turnover and authorization changes before dispatch."""

import hashlib

import pytest
from conftest import MANUAL
from test_intake import picture
from test_registration import request
from test_shop import send

from services.workflows.engine import dispatch

WHY = {"reason": "演练核对当前版本"}


def test_first_submit_and_upload_require_current_draft(api):
    rid = api.post("/claims", {"code": api.order()["code"]})["id"]
    path = "/requests/" + rid
    fields = {**MANUAL, "source": "上传截图", "step1": "新建", "step2": "查看", "step3": "统计"}
    rev = api.post(path + "/draft", {"fields": fields})["revision"]
    img = picture()
    body = {
        "name": "创建.png",
        "size": len(img),
        "sha256": hashlib.sha256(img).hexdigest(),
        "slot": "screen1",
    }
    api.post(path + "/uploads", body, status=409)
    api.post(path + "/uploads", {**body, "revision": True}, status=422)
    # A second device changes the draft before device one confirms the order.
    api.login("甲")
    rev2 = api.post(path + "/draft", {"fields": MANUAL, "revision": rev})["revision"]
    for stale in ({}, {"revision": None}, {"revision": rev}):
        api.post(path + "/submit", stale, status=409)
    with api.db.tx(False) as t:
        for table in ("inputs", "uploads"):
            assert t.scalar(f"SELECT COUNT(*) FROM {table}") == 0
        assert not t.one("SELECT id FROM events WHERE kind='produce'")
    api.post(path + "/submit", {"revision": rev2})
    api.post(path + "/submit", {"revision": rev2})
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM inputs") == 1


def test_first_review_requires_the_exact_latest_candidate_set(api):
    rid = api.submit(api.order()["code"])
    api.run()
    path = "/ops/requests/" + rid
    original = api.get(path, "复核")["reviewToken"]
    api.post(path + "/release", WHY, "复核", 409)
    api.post(path + "/retry", WHY, "管理员")
    api.run()
    current = api.get(path, "管理员")["reviewToken"]
    assert current != original
    api.post(path + "/release", {**WHY, "expected": original}, "复核", 409)
    assert "results" not in api.get("/me/requests/" + rid)
    for _ in range(2):
        api.post(path + "/release", {**WHY, "expected": current}, "复核")
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM results WHERE status='active'") == 2
        assert t.scalar("SELECT COUNT(*) FROM events WHERE kind='released'") == 1


@pytest.mark.parametrize("change", [{"mode": "paused"}, {"issue": False}, {"allowlist": ["乙"]}])
def test_revoking_pending_dispatch_cannot_send_code(api, change):
    settings = {
        **WHY,
        "mode": "internal",
        "daily": 10,
        "allowlist": [],
        "issue": True,
        "deliver": True,
        "dispatch": True,
    }
    api.post("/ops/packages/manual", settings, "管理员")
    right = send(api, api.trade(buyer="甲"))["items"][0]["right"]
    api.post("/ops/packages/manual", {**settings, **change}, "管理员")
    dispatch(api.db)
    assert not api.get("/me/dispatches")
    with api.db.tx(False) as t:
        row = t.one("SELECT state,ciphertext FROM dispatches WHERE right_id=?", right)
        assert row == {"state": "blocked", "ciphertext": None}
        assert t.one("SELECT id FROM tickets WHERE ref=? AND owner='finance'", right)
    api.post("/ops/rights/" + right + "/reissue", WHY, "财务", 403 if "allowlist" in change else 409)


def test_mandatory_identity_is_not_an_internal_correction(api):
    rid = request(api)
    path = "/ops/requests/" + rid
    report = "/ops/business?test=true"
    assert api.get(report, "财务")["rows"][0]["firstPassRate"] == 1
    task = api.post(path + "/tasks", {**WHY, "kind": "identity"}, "复核")
    api.post("/me/tasks/" + task["id"] + "/complete", {"confirmed": True})
    row = api.get(report, "财务")["rows"][0]
    assert row["firstPassRate"] == 1 and row["supplements"] == 0 and row["unattended"] == 0
    api.post(path + "/tasks", {**WHY, "kind": "file", "slot": "document"}, "复核")
    row = api.get(report, "财务")["rows"][0]
    assert row["firstPassRate"] == 0 and row["supplements"] == 1


def test_report_requires_all_purchased_market_runs(api):
    from test_market import APP, FILES

    from services.db import now
    from services.workflows import engine

    rid = api.submit(api.order("app")["code"], APP, FILES)
    engine.dispatch(api.db)
    run = engine.acquire(api.db)
    assert run["request_id"] == rid and engine.process(api.db, run)
    cutoff = now()
    report = "/ops/business?test=true"
    assert api.get(report, "财务")["rows"][0]["firstPassRate"] == 0
    api.run()
    assert api.get(report, "财务")["rows"][0]["firstPassRate"] == 1
    assert api.get(report + f"&cutoff={cutoff}", "财务")["rows"][0]["firstPassRate"] == 0


@pytest.mark.parametrize("condition", ["expired", "disabled"])
def test_queued_codes_recheck_time_and_recipient(api, condition):
    with api.db.tx() as t:
        t.execute("UPDATE packages SET dispatch=1 WHERE id='manual'")
    right = send(api, api.trade(buyer="甲"))["items"][0]["right"]
    if condition == "disabled":
        api.post("/ops/accounts/甲", {**WHY, "enabled": False}, "管理员")
        send(api, api.trade(buyer="甲"), 403)
    else:
        with api.db.tx() as t:
            t.execute("UPDATE packages SET valid_until=0 WHERE id='manual'")
    dispatch(api.db)
    with api.db.tx(False) as t:
        row = t.one("SELECT state,ciphertext FROM dispatches WHERE right_id=?", right)
        assert row == {"state": "blocked", "ciphertext": None}
    api.post("/ops/rights/" + right + "/reissue", WHY, "财务", 403 if condition == "disabled" else 409)
