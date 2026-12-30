"""Isolation and budget faults must never require a real model or a remote provider."""

import json
import subprocess
import sys
import time

from test_registration import SOFT, SOFT_FILES

from services.db import now, pack
from services.workflows import engine


def test_budget_or_model_refusal_has_no_failover(api, monkeypatch):
    # Synthetic policy replay. No model strings can be supplied by a portal customer.
    calls = []

    def unexpected(job):
        calls.append(job.rid)
        raise AssertionError("must fail before the rendering adapter")

    monkeypatch.setattr(engine, "build", unexpected)
    for changes, keyword in [
        ({"max_steps": 3}, "上限"),
        ({"model": "unapproved"}, "禁用"),
        ({"model": "local-refusal"}, "拒绝"),
        ({"max_seconds": 0}, "上限"),
    ]:
        order = api.order()
        with api.db.tx() as t:
            original = json.loads(t.scalar("SELECT policy FROM rights WHERE id=?", order["right"]))
            t.execute(
                "UPDATE rights SET policy=? WHERE id=?", (pack({**original, **changes}), order["right"])
            )
        rid = api.submit(order["code"])
        api.run()
        detail = api.get("/ops/requests/" + rid, "复核")
        assert detail["state"] == "exception"
        assert detail["runs"][0]["attempts"] == 1 and keyword in detail["runs"][0]["error"]
        assert detail["tickets"][0]["owner"] == "reviewer" and not detail["candidates"]
    assert calls == []


def test_blocked_service_timeout_and_other_service(api, monkeypatch):
    from services.workflows import supervisor

    with api.db.tx() as t:
        t.execute("UPDATE packages SET max_seconds=4 WHERE id='manual'")
    blocked = api.submit(api.order()["code"])
    free = api.submit(api.order("software")["code"], SOFT, SOFT_FILES)
    engine.dispatch(api.db)
    actual = supervisor.launch
    processes = []

    def run(cfg, ref):
        if ref["service"] == "manual":
            child = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", "import time;time.sleep(90)"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            processes.append(child)
            return child
        return actual(cfg, ref)

    monkeypatch.setattr(supervisor, "launch", run)
    manager = supervisor.Pool(api.db)
    try:
        manager.step()
        assert set(manager.active) == {"manual", "software"}
        start = time.monotonic()
        while manager.active and time.monotonic() - start < 15:
            manager.step()
            time.sleep(0.1)
        assert not manager.active
    finally:
        manager.close()
    assert processes[0].poll() is not None
    blocked_row = api.get("/ops/requests/" + blocked, "复核")
    normal_row = api.get("/ops/requests/" + free, "复核")
    assert blocked_row["state"] == "exception" and "时长" in blocked_row["runs"][0]["error"]
    assert normal_row["state"] == "case" and normal_row["runs"][0]["attempts"] == 1
    assert normal_row["runs"][0]["started"] < blocked_row["runs"][0]["finished"]


def test_failed_worker_start_and_queue_delay(api, monkeypatch):
    from services.workflows import supervisor

    def unavailable(*args):
        raise OSError("unavailable")

    monkeypatch.setattr(supervisor, "launch", unavailable)
    rid = api.submit(api.order()["code"])
    engine.dispatch(api.db)
    with api.db.tx() as t:
        t.execute("UPDATE runs SET created=?,available=?", (now() - 260000, now() - 250000))
    engine.maintenance(api.db)
    assert "生产排队" in api.get("/ops/requests/" + rid, "复核")["tickets"][0]["kind"]
    manager = supervisor.Pool(api.db)
    manager.step()
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "exception" and not manager.active and "执行环境" in row["runs"][0]["error"]


def test_expired_lease_is_no_longer_authorized(api):
    rid = api.submit(api.order("software")["code"], SOFT, SOFT_FILES)
    engine.dispatch(api.db)
    run = engine.acquire(api.db)
    job = engine.load(api.db, run)
    result = engine.build(job)
    with api.db.tx() as t:
        t.execute("UPDATE runs SET lease=0 WHERE id=?", (run["id"],))
        assert engine.finish(t, run, job, result) is False
    api.run()
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "case" and row["runs"][0]["attempts"] == 2


def test_budget_is_shared_by_purchased_channels(api):
    from test_market import APP, FILES

    with api.db.tx() as t:
        t.execute("UPDATE packages SET max_steps=10 WHERE id='app'")
    rid = api.submit(api.order("app")["code"], APP, FILES)
    api.run()
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "exception" and len(row["candidates"]) == 1
    assert sum(r["steps"] for r in row["runs"]) == 6
    assert "results" not in api.get("/me/requests/" + rid)


def test_stop_closes_running_attempt_and_fences_lease(api):
    rid = api.submit(api.order()["code"])
    engine.dispatch(api.db)
    run = engine.acquire(api.db)
    api.post("/ops/requests/" + rid + "/takeover", {"reason": "接管正在运行的任务"}, "复核")
    row = api.get("/ops/requests/" + rid, "复核")["runs"][0]
    assert row["state"] == "cancelled"
    assert row["history"][0]["status"] == "cancelled" and row["history"][0]["finished"]
    with api.db.tx() as t:
        assert engine.current(t, run) is None
    api.post("/ops/requests/" + rid + "/retry", {"reason": "恢复同一版本"}, "复核")
    assert api.run() == 1
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "review"


def test_managed_child_crash_retries_same_execution(api, monkeypatch):
    from services.workflows import supervisor

    rid = api.submit(api.order("software")["code"], SOFT, SOFT_FILES)
    engine.dispatch(api.db)
    original = supervisor.launch
    attempts = []

    def interrupted_once(cfg, ref):
        attempts.append((ref["id"], ref["attempts"]))
        if len(attempts) == 1:
            return subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", "raise SystemExit(3)"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return original(cfg, ref)

    monkeypatch.setattr(supervisor, "launch", interrupted_once)
    supervisor_pool = supervisor.Pool(api.db)
    deadline = time.monotonic() + 18
    try:
        while time.monotonic() < deadline:
            supervisor_pool.step()
            with api.db.tx(False) as t:
                if t.scalar("SELECT state FROM requests WHERE id=?", rid) in ("case", "exception"):
                    break
            time.sleep(0.1)
    finally:
        supervisor_pool.close()
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "case"
    run = row["runs"][0]
    assert attempts == [(run["id"], 1), (run["id"], 2)]
    assert [i["status"] for i in run["history"]] == ["interrupted", "succeeded"]


def test_downtime_is_not_charged_to_the_next_attempt(api):
    rid = api.submit(api.order("software")["code"], SOFT, SOFT_FILES)
    engine.dispatch(api.db)
    run = engine.acquire(api.db)
    past = now() - 900000
    with api.db.tx() as t:
        t.execute("UPDATE attempts SET started=? WHERE run_id=?", (past, run["id"]))
        t.execute("UPDATE runs SET started=?,lease=? WHERE id=?", (past, past + 3000, run["id"]))
    api.run()
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "case"
    history = row["runs"][0]["history"]
    assert history[0]["finished"] - history[0]["started"] == 3000
