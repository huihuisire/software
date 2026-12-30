"""End-to-end measurement of fixed cases, process loss and rollback. Local data only."""

import json
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from infra import samples
from infra.browser_case import Portal
from infra.ops import restore, take
from infra.verify import OUT, isolated, save
from services.api.reporting import percentile
from services.catalog import REGISTRATION
from services.config import Settings
from services.db import Database, now, pack, sha
from services.runner.device import capture_mobile
from services.workflows import engine


def scenarios():
    yield "manual", "完整三图", *samples.manual(), ""
    fields, files = samples.manual()
    files["screen3"] = ("重复.png", files["screen1"][1])
    yield "manual", "重复截图", fields, files, "重复"
    for category in ("软件", "美术", "小说", "剧本"):
        service = "software" if category == "软件" else "works"
        yield service, category + "齐备", *samples.registration(category), ""
        fields, files = samples.registration(category)
        if service == "software":
            fields["version"] = "V2.0"
            error = "版本"
        elif category == "美术":
            fields["author"] = "他人"
            error = "署名"
        else:
            fields["count"] = "2"
            error = "章节或场次"
        yield service, category + error + "异常", fields, files, error
    fields, files = samples.market()
    mobile = device()
    fields["version"] = mobile["version"]
    for i, image in enumerate(mobile.pop("screens"), 1):
        files[f"screen{i}"] = (f"演练移动页{i}.png", image)
    files["manifest"] = ("自有移动站信息.json", pack(mobile).encode())
    yield "app", "移动采集与双市场", fields, files, ""
    fields, files = samples.market()
    manifest = {
        "version": fields["version"],
        "package": fields["package"],
        "permissions": ["CAMERA"],
        "sdks": [],
    }
    files["manifest"] = ("包信息.json", pack(manifest).encode())
    yield "app", "权限差异", fields, files, "权限清单不一致"
    yield "acceptance", "八章节", *samples.acceptance(), ""
    fields, files = samples.acceptance()
    key, raw = files["facts"]
    files["facts"] = (key, pack({**json.loads(raw), "project": "另一项目"}).encode())
    yield "acceptance", "跨项目", fields, files, "其他项目"
    for domain in ("任务看板", "库存管理", "客户跟进"):
        yield "pilot", domain, *samples.pilot(domain), ""
    fields, files = samples.pilot()
    fields["title"] = "青竹#演练"
    yield "pilot", "标题待核", fields, files, "标题"


def matrix():
    report = {}
    with isolated() as (url, _):
        portal = Portal(url)
        pilot_reports = {}
        for service, label, fields, files, error in scenarios():
            rid, draft = portal.prepare(service, fields, files)
            start = time.monotonic()
            portal.call("requests/" + rid + "/submit", draft, "甲")
            row = portal.wait(rid)
            duration = round(1000 * (time.monotonic() - start))
            expected = "exception" if error else ("case" if service in REGISTRATION else "review")
            runs = row["runs"]
            correct = row["state"] == expected and bool(runs)
            if error:
                correct = (
                    correct and bool(row["tickets"]) and all(error in (r["error"] or "") for r in runs)
                )
                correct = correct and not row["candidates"]
            else:
                correct = correct and all(r["state"] == "succeeded" and r["attempts"] == 1 for r in runs)
                correct = correct and (
                    len(row["candidates"])
                    == (0 if service in REGISTRATION else 2 if service in ("manual", "app") else 1)
                )
                if service == "pilot" and correct:
                    pilot_reports[label] = runs[0]["evidence"]
                if service == "app":
                    correct = (
                        correct
                        and len(runs) == 2
                        and all(r["evidence"]["comparison"]["verified"] for r in runs)
                    )
            correct = correct and "results" not in portal.call("me/requests/" + rid, account="甲")
            entry = {
                "sample": label,
                "request": rid,
                "expected": expected,
                "observed": row["state"],
                "matched": correct,
                "durationMs": duration,
                "modelCents": sum(r["cost"] for r in runs),
                "attempts": [r["attempts"] for r in runs],
                "reasons": [r["error"] for r in runs if r["error"]],
                "versions": [r["versions"] for r in runs],
            }
            report.setdefault(service, []).append(entry)
            print(service, label, row["state"], duration, correct, flush=True)
        portal.http.close()
    save("rehearsal/sandbox.json", pilot_reports)
    summary = {}
    for service, entries in report.items():
        summary[service] = {
            "cases": len(entries),
            "passed": sum(e["matched"] and e["expected"] != "exception" for e in entries),
            "blocked": sum(e["matched"] and e["expected"] == "exception" for e in entries),
            "mismatches": sum(not e["matched"] for e in entries),
            "p95ms": percentile([e["durationMs"] for e in entries], 0.95),
            "modelCents": sum(e["modelCents"] for e in entries),
            "paidCohort": 0,
            "ramp": False,
        }
    save(
        "rehearsal/matrix.json",
        {
            "utc": datetime.now(UTC).isoformat(),
            "scope": "自有样本从提交到首次待复核、登记资料待核实或转人工，包含进程启动与轮询。模型关闭，算力和人工未计价。",
            "summary": summary,
            "cases": report,
        },
    )
    assert all(s["passed"] and s["blocked"] and not s["mismatches"] for s in summary.values()), summary


def device():
    data = capture_mobile(authorized=True)
    images = data.pop("screens")
    assert len(images) == 3 and len(set(data["digests"])) == 3
    path = save("rehearsal/device.json", data)
    for n, content in enumerate(images, 1):
        (path.parent / f"mobile-{n}.png").write_bytes(content)
    assert not capture_mobile(authorized=False)["screens"]
    assert not capture_mobile(authorized=True, available=False)["screens"]
    return {**data, "screens": images}


def recovery():
    with tempfile.TemporaryDirectory(prefix="yezhou-recovery-") as td:
        root = Path(td)
        cfg = Settings(root / "initial")
        backup = root / "snapshot.zip"
        target = root / "restored"
        # Deliberately control scheduling so the second order is committed but
        # still outstanding when the operator rolls the package config back.
        with isolated(workers=False, config=cfg) as (url, _):
            p = Portal(url)
            db = Database(cfg)
            old, draft = p.prepare("manual", *samples.manual("自有测试站"))
            p.call("requests/" + old + "/submit", draft, "甲")
            assert engine.drain(db) == 1
            token = p.call("ops/requests/" + old)["reviewToken"]
            p.call("ops/requests/" + old + "/release", {"reason": "演练放行首单", "expected": token})
            result = p.call("me/requests/" + old, account="甲")["results"]
            original = {
                i["id"]: sha(p.call("me/results/" + i["id"] + "/download", account="甲", binary=True))
                for i in result
            }
            assert len(original) == 2
            config = {
                "mode": "internal",
                "issue": True,
                "deliver": True,
                "dispatch": False,
                "daily": 50,
                "allowlist": [],
                "reason": "演练切换与回滚",
            }
            p.call("ops/packages/manual", {**config, "template": "page-2", "workflow": "flow-2"})
            pending, draft = p.prepare("manual", *samples.manual())
            p.call("requests/" + pending + "/submit", draft, "甲")
            prior = p.call("ops/requests/" + pending)
            assert prior["state"] == "queued" and not prior["runs"]
            p.call("ops/packages/manual", {**config, "template": "page-1", "workflow": "flow-1"})
            snapshot = take(db, backup)
            session = p.tokens["甲"]
            p.http.close()
        fault = now()
        info = restore(backup, target, cfg.home / "vault.key")
        with isolated(config=Settings(target)) as (url, restored):
            p = Portal(url)
            p.tokens["甲"] = session
            p.call("me/requests/" + old, account="甲", status=401)
            p.auth("甲")
            old_detail = p.call("me/requests/" + old, account="甲")
            assert old_detail["stage"] == "ready" and old_detail["results"] == result
            for key, digest in original.items():
                path = "me/results/" + key + "/download"
                p.call(path, account="乙", status=404)
                assert sha(p.call(path, account="甲", binary=True)) == digest
            core = now() - fault
            new = p.wait(pending)
            assert (
                new["state"] == "review" and new["digest"] == prior["digest"] and len(new["runs"]) == 1
            )
            versions = new["runs"][0]["versions"]
            assert versions["template"] == "page-2" and versions["workflow"] == "flow-2"
            config = next(i for i in p.call("ops/packages") if i["id"] == "manual")
            assert (config["template"], config["workflow"]) == ("page-1", "flow-1")
            for _ in range(2):
                p.call("requests/" + pending + "/submit", draft, "甲")
                p.call(
                    "ops/requests/" + pending + "/release",
                    {"reason": "核对恢复后文件", "expected": new["reviewToken"]},
                )
            db = Database(restored)
            with db.tx(False) as t:
                sets = t.scalar(
                    "SELECT COUNT(DISTINCT set_id) FROM results WHERE status='active' AND request_id=?",
                    pending,
                )
                assert (
                    sets == 1 and t.scalar("SELECT COUNT(*) FROM runs WHERE request_id=?", pending) == 1
                )
                assert (
                    t.scalar("SELECT COUNT(*) FROM events WHERE ref=? AND kind='released'", pending) == 1
                )
            assert len(p.call("me/requests/" + pending, account="甲")["results"]) == 2
            rpo = fault - snapshot["created"]
            report = {
                "snapshot": snapshot,
                "restoration": info,
                "faultUtcMs": fault,
                "pointAgeMs": rpo,
                "toQueryAndDownloadMs": core,
                "toResumedOrderReleaseMs": now() - fault,
                "oldOrder": old,
                "resultDigests": original,
                "pending": pending,
                "pinned": versions,
                "rollback": [config["template"], config["workflow"]],
                "unchangedDigest": new["digest"],
                "activeSetsAfterReplay": sets,
                "oldSessionRejected": True,
                "otherAccountRejected": True,
                "scope": "单次本地演练。手动快照，异目录恢复含进程启动、重新登录、查询与领取。",
            }
            save("rehearsal/recovery.json", report)
            p.http.close()
            print("RPO ms", rpo, "RTO ms", core, flush=True)
            assert rpo <= 900000 and core <= 7200000


def interrupt(db):
    import psutil

    from services.workflows.supervisor import Pool, launch, terminate

    engine.dispatch(db)
    db.cfg.lease_seconds = 3
    ref = engine.acquire(db, service="manual")
    assert ref["attempts"] == 1
    start = time.monotonic()
    child = launch(db.cfg, ref)
    try:
        # Wait for the actual renderer subprocess to start, then simulate loss of
        # the worker tree. No status write or lease reset is performed here.
        while time.monotonic() - start < 2.5 and not psutil.Process(child.pid).children():
            assert child.poll() is None
            time.sleep(0.02)
        fault = time.monotonic()
    finally:
        terminate(child)
        db.cfg.lease_seconds = 90
    pool = Pool(db)
    try:
        while time.monotonic() - fault < 300:
            pool.step()
            with db.tx(False) as t:
                current = t.one("SELECT state,attempts FROM runs WHERE id=?", ref["id"])
            if current["state"] == "succeeded" and not pool.active:
                break
            if current["state"] == "failed":
                raise RuntimeError("中断恢复失败")
            time.sleep(0.1)
        else:
            raise TimeoutError("租约恢复超时")
    finally:
        pool.close()
    assert current["attempts"] == 2
    return ref["id"], round((time.monotonic() - fault) * 1000)


def first_chain():
    import re

    from playwright.sync_api import expect

    from infra.browser_case import login, submit
    from infra.scenarios import approval, button, feed_file, fill, open_order
    from infra.visual import grid, shot
    from services.runner.browser import browser

    folder = OUT / "rehearsal" / "chain"
    with isolated(workers=False) as (url, cfg), browser() as chrome:
        p = Portal(url)
        db = Database(cfg)

        def page(width):
            tab = chrome.new_page(viewport={"width": width, "height": 900}, locale="zh-CN")
            tab.set_default_timeout(10000)
            return tab

        phone, desktop, ops = page(390), page(1440), page(1440)
        login(phone, url + "/me")
        phone.goto(url + "/")
        phone.get_by_role("link", name="免费资料自查").click()
        expect(phone.get_by_role("checkbox")).to_have_count(3)
        for checkbox in phone.get_by_role("checkbox").all():
            checkbox.check()
        button(phone, "查看自查结果").click()
        expect(button(phone, "前往演练店铺")).to_be_visible()
        shots = [shot(phone, folder, "01-check")]
        button(phone, "前往演练店铺").click()
        button(phone, "模拟已付款并获取服务码").click()
        expect(phone.get_by_label("店铺服务码")).to_have_value(re.compile("^YZ-"))
        button(phone, "核对套餐").click()
        button(phone, "确认使用").click()
        phone.wait_for_url("**/me/SR-*")
        rid = phone.url.rsplit("/", 1)[1]
        fields, files = samples.manual()
        phone.get_by_label("软件名称").fill(fields["title"])
        expect(phone.get_by_text("已保存", exact=True)).to_be_visible()
        shots.append(shot(phone, folder, "02-phone-draft"))
        login(desktop, url + "/me")
        desktop.get_by_text(rid, exact=True).first.click()
        expect(desktop.get_by_label("软件名称")).to_have_value(fields["title"])
        fill(desktop, {k: v for k, v in fields.items() if k != "title"}, files, skip=("screen2",))
        shots.append(shot(desktop, folder, "03-confirm"))
        submit(desktop)
        # Keep production separate from the Playwright thread.
        from services.workflows.supervisor import launch

        engine.dispatch(db)
        initial = engine.acquire(db)
        proc = launch(cfg, initial)
        try:
            assert proc.wait(timeout=45) == 0
        finally:
            if proc.poll() is None:
                from services.workflows.supervisor import terminate

                terminate(proc)
        assert p.call("me/requests/" + rid, account="甲")["task"]["slot"] == "screen2"
        phone.reload()
        expect(phone.get_by_text("需要你办理")).to_be_visible()
        expect(phone.locator("input[type=file]")).to_have_count(1)
        shots.append(shot(phone, folder, "04-missing"))
        feed_file(phone.locator("#file-screen2"), files["screen2"])
        button(phone, "提交指定补件").click()
        expect(phone.get_by_text("需要你办理")).to_have_count(0)
        execution, elapsed = interrupt(db)
        review = p.call("ops/requests/" + rid)
        assert review["version"] == 2 and review["state"] == "review" and len(review["candidates"]) == 2
        run = next(r for r in review["runs"] if r["id"] == execution)
        history = [h["status"] for h in run["history"]]
        assert history == ["interrupted", "succeeded"]
        assert "results" not in p.call("me/requests/" + rid, account="甲")
        for candidate in review["candidates"]:
            p.call("me/results/" + candidate["id"] + "/download", account="甲", status=404)
            raw = p.call(
                "ops/requests/" + rid + "/files/" + candidate["blob_id"],
                {"reason": "核对演练文件摘要"},
                "复核",
                binary=True,
            )
            assert sha(raw) == candidate["digest"]
        login(ops, url + "/ops/", "复核")
        open_order(ops, url, rid)
        button(ops, "质检放行").scroll_into_view_if_needed()
        shots.append(shot(ops, folder, "05-review", False))
        approval(ops, "质检放行")
        p.call("me/requests/" + rid, account="乙", status=404)
        desktop.reload()
        expect(desktop.get_by_text("最终结果", exact=True)).to_be_visible()
        shots.append(shot(desktop, folder, "06-desktop-final"))
        documents = {}
        for i, item in enumerate(p.call("me/requests/" + rid, account="甲")["results"]):
            p.call("me/results/" + item["id"] + "/download", account="乙", status=404)
            with desktop.expect_download() as pending:
                button(desktop, "领取文件").nth(i).click()
            digest = sha(pending.value.path().read_bytes())
            assert digest == next(x["digest"] for x in review["candidates"] if x["id"] == item["id"])
            documents[item["kind"]] = digest
        assert sorted(documents) == ["docx", "pdf"]
        child = "LATE-" + uuid.uuid4().hex

        def trade(kind):
            return p.call(
                "ops/orders/import",
                {
                    "orders": [
                        {
                            "shop": "demo-shop",
                            "child": child,
                            "event": child + "-" + kind,
                            "kind": kind,
                            "sku": "WEB-01",
                            "amount": 19900,
                        }
                    ],
                    "reason": "退款在先演练",
                },
                "财务",
            )[0]

        other = trade("refund")
        late = trade("paid")
        assert other["order"] == late["order"] and not late["items"]
        assert engine.drain(db) == 0
        ledger = p.call("ops/reconcile", {"reason": "首单与迟到消息验收"}, "财务")
        assert ledger["orders"] == 2 and not ledger["mismatches"]
        with db.tx(False) as t:
            order = t.one(
                """SELECT o.id,o.child,o.paid,o.attribution FROM orders o JOIN rights r ON r.order_id=o.id
                           WHERE r.id=?""",
                review["right_id"],
            )
            assert order.pop("attribution")
            assert t.scalar("SELECT COUNT(*) FROM rights WHERE order_id=?", other["order"]) == 0
            assert t.scalar("SELECT COUNT(DISTINCT set_id) FROM results WHERE status='active'") == 1
            events = t.all("SELECT id,kind,status FROM events WHERE ref=? ORDER BY created", rid)
            assert sum(e["kind"] == "collected" and e["status"] == "sent" for e in events) == 1
            downloads = t.all("SELECT id,at,result_id FROM downloads WHERE request_id=?", rid)
            assert len(downloads) == 2
        grid(shots, folder / "chain.jpg", w=450, h=455, cols=3)
        report = {
            "order": order,
            "request": rid,
            "right": review["right_id"],
            "firstRun": initial["id"],
            "supplement": "screen2",
            "secondRun": execution,
            "history": history,
            "recoveredMs": elapsed,
            "testLeaseSeconds": 3,
            "files": documents,
            "downloadEvents": downloads,
            "events": events,
            "otherAccountHttp": 404,
            "prematureHttp": 404,
            "latePayment": other["order"],
            "rightsAfterRefund": 0,
            "reconciliationIssues": ledger["mismatches"],
        }
        save("rehearsal/chain.json", report)
        p.http.close()
        print("first order", rid, history, elapsed, "ms", flush=True)


def run():
    first_chain()
    matrix()
    recovery()
