import json
import subprocess
import sys
import time

import pytest
from conftest import MANUAL
from test_intake import picture

from services.config import ROOT
from services.production.types import Transient
from services.runner.browser import Blocked, allow
from services.workflows import engine


def test_kill_leased_process_and_recover(api):
    rid = api.submit(api.order()["code"])
    engine.dispatch(api.db)
    start = time.monotonic()
    # The child owns the lease when interrupted. No mocked cancellation API.
    from manage import worker_env

    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
from services.workflows.engine import acquire
from services.db import Database,Settings
import time
cfg=Settings.local()
cfg.lease_seconds=1
run=acquire(Database(cfg))
print(run['id'],flush=True)
time.sleep(60)
""",
        ],
        env=worker_env(api.db.cfg),
        cwd=ROOT,
        stdout=subprocess.PIPE,
    )
    try:
        execution = child.stdout.readline().strip().decode()
        assert execution.startswith("EX-")
    finally:
        child.kill()
        child.wait(timeout=10)
    time.sleep(1.1)
    api.run()
    assert time.monotonic() - start < 300
    detail = api.get("/ops/requests/" + rid, "复核")
    assert len(detail["runs"]) == 1
    assert detail["runs"][0]["id"] == execution
    assert [a["status"] for a in detail["runs"][0]["history"]] == ["interrupted", "succeeded"]
    assert sorted(c["kind"] for c in detail["candidates"]) == ["docx", "pdf"]
    api.release(rid)
    api.release(rid)
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(DISTINCT set_id) FROM results WHERE status='active'") == 1


def test_late_worker_is_fenced(api):
    order = api.order()
    rid = api.submit(order["code"])
    engine.dispatch(api.db)
    run = engine.acquire(api.db)
    job = engine.load(api.db, run)
    api.post("/ops/orders/" + order["order"] + "/refund", {"reason": "中途退款"}, "财务")
    with api.db.tx() as t:
        assert engine.finish(t, run, job, None) is False
        assert t.scalar("SELECT count(*) FROM results") == 0
    assert api.get("/me/requests/" + rid)["stage"] == "refunded"


def test_only_bound_task_file(api):
    fields = {
        **MANUAL,
        "source": "上传截图",
        "step1": "进入首页",
        "step2": "打开目录",
        "step3": "查询结果",
    }
    files = {"screen1": ("首页.png", picture("navy")), "screen3": ("查询.png", picture("red"))}
    rid = api.submit(api.order()["code"], fields, files)
    api.run()
    task = api.get("/me/requests/" + rid)["task"]
    assert task["slot"] == "screen2"
    url = "/me/tasks/" + task["id"] + "/complete"
    api.post(url, {"file": "B-other"}, "甲", 422)
    api.post(url, {"confirmed": True}, "乙", 404)
    api.post(url, {"file": "", "fields": fields}, "甲", 422)
    data = api.upload(rid, "screen2", "目录.png", picture("green"), task["id"])
    api.post(url, {"file": data["file"]})
    api.post(url, {"file": data["file"]})
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM inputs") == 2
        assert len(json.loads(t.scalar("SELECT manifest FROM inputs WHERE version=1"))) == 2
    api.run()
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "review"


def test_expired_task_and_budget(api):
    rid = api.submit(api.order()["code"])
    key = api.post("/ops/requests/" + rid + "/takeover", {"reason": "暂停演练"}, "复核")
    assert key["ok"]
    api.post("/ops/requests/" + rid + "/retry", {"reason": "恢复演练"}, "复核")
    with api.db.tx() as t:
        t.execute("UPDATE packages SET max_steps=0 WHERE id='manual'")
    other = api.submit(api.order()["code"])
    engine.dispatch(api.db)
    api.run()
    assert api.get("/ops/requests/" + other, "复核")["state"] == "exception"
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "review"
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM tickets WHERE ref=?", other) == 1


def test_bounded_retries_and_outbox(api, monkeypatch):
    def broken(job):
        raise Transient()

    monkeypatch.setattr(engine, "build", broken)
    rid = api.submit(api.order()["code"])
    for _ in range(4):
        with api.db.tx() as t:
            t.execute("UPDATE runs SET available=0")
        api.run()
    detail = api.get("/ops/requests/" + rid, "复核")
    assert detail["runs"][0]["attempts"] == 3
    assert detail["state"] == "exception"
    assert [e["stage"] for e in detail["timeline"]] == ["received", "processing"]


def test_unsafe_browser_actions():
    for args in [
        ("https://outside.invalid/", "GET", "search"),
        ("https://fixture.invalid/", "POST", "send"),
        ("https://fixture.invalid/", "GET", "pay"),
    ]:
        with pytest.raises(Blocked):
            allow(*args)


def test_manual_capture_failure_creates_only_matching_task(api, tmp_path):
    site = tmp_path / "fixture.html"
    original = api.db.cfg.site.read_text("utf8")
    site.write_text(original.replace("找到 ", "命中 "), encoding="utf8")
    api.db.cfg.site = site
    rid = api.submit(api.order()["code"])
    api.run()
    task = api.get("/me/requests/" + rid)["task"]
    assert task["slot"] == "screen2"
    api.post(
        "/requests/" + rid + "/uploads",
        {"slot": "screen3", "name": "末页.png", "sha256": "0" * 64, "size": 42, "task": task["id"]},
        status=409,
    )
    data = api.upload(rid, "screen2", "查询.png", picture("green"), task["id"])
    api.post("/me/tasks/" + task["id"] + "/complete", {"file": data["file"]})
    api.run()
    detail = api.get("/ops/requests/" + rid, "复核")
    assert detail["state"] == "review"
    evidence = detail["runs"][0]["evidence"]["steps"]
    assert [s["mode"] for s in evidence] == ["create", "screen2", "stats"]
    assert "委托人" in evidence[1]["source"]
    api.release(rid)


def test_blocked_navigation_is_never_supplemented(api, tmp_path):
    site = tmp_path / "fixture.html"
    site.write_text(
        api.db.cfg.site.read_text("utf8") + "<img src='https://outside.invalid/test.png'>",
        encoding="utf8",
    )
    api.db.cfg.site = site
    rid = api.submit(api.order()["code"])
    api.run()
    assert "task" not in api.get("/me/requests/" + rid)
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "exception" and "未获授权" in row["runs"][0]["error"]
