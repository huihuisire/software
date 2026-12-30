import io
import json
import uuid
from zipfile import ZipFile

import pytest
from test_intake import picture

from services.db import now
from services.production.registration import paginate

BASE = {
    "title": "青竹",
    "version": "V1.0",
    "owner": "青竹工作室",
    "finished": "2025-04-20",
    "description": "独立完成的项目管理系统",
    "published": "尚未发表",
    "ai": "未使用",
    "authorization": "代办并代领",
    "truthful": "可以",
    "consent": True,
}
SOFT = {**BASE, "development": "独立开发"}
PROGRAM = "名称：青竹\n版本：V1.0\n" + "\n".join(f"row_{n} = {n}" for n in range(90))
DOC = "名称：青竹\n版本：V1.0\n权利人：青竹工作室\n打开系统。"
SOFT_FILES = {
    "program": ("程序.txt", PROGRAM.encode()),
    "document": ("文档.txt", DOC.encode()),
    "rights": ("证明.txt", DOC.encode()),
}


def request(api, service="software", fields=SOFT, files=SOFT_FILES):
    rid = api.submit(api.order(service)["code"], fields, files)
    api.run()
    return rid


def receipt(rid, kind, **overrides):
    body = {
        "demo": True,
        "request": rid,
        "caseNo": "DEMO-" + rid[-10:],
        "kind": kind,
        "title": "青竹",
        "version": "V1.0",
        "owner": "青竹工作室",
        "channel": "演练受理处",
        **overrides,
    }
    return {
        "event": "evt-" + uuid.uuid4().hex,
        "channel": "演练受理处",
        "case_no": "DEMO-" + rid[-10:],
        "kind": kind,
        "at": now(),
        "verified": True,
        "reason": "核对受理原件",
        "original": json.dumps(body, ensure_ascii=False),
    }


def emit(api, rid, kind, status=200, **overrides):
    return api.post(
        "/ops/requests/" + rid + "/receipts", receipt(rid, kind, **overrides), "复核", status
    )


def test_known_pages_and_conflicts(api):
    assert [x["page"] for x in paginate(["abc"] * 41, 50)] == [1]
    assert [x["page"] for x in paginate(["line"] * 3500, 50)] == list(range(1, 31)) + list(range(41, 71))
    for text in (
        PROGRAM.replace("V1.0", "V2.0"),
        PROGRAM + "\n密码=secret",
        PROGRAM.replace("青竹", "其他软件"),
    ):
        rid = request(api, files={**SOFT_FILES, "program": ("源.txt", text.encode())})
        assert api.get("/ops/requests/" + rid, "复核")["state"] == "exception"
        emit(api, rid, "submitted", 409)


def test_unknown_mismatch_correct_and_release(api):
    rid = request(api)
    url = "/ops/requests/" + rid + "/receipts"
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "case"
    unknown = {**receipt(rid, "unknown"), "verified": False, "original": None}
    api.post(url, unknown, "复核")
    assert api.get("/me/requests/" + rid)["stage"] == "processing"
    emit(api, rid, "submitted", 409)
    api.post(url, {**receipt(rid, "submitted"), "lookup": True}, "复核")
    emit(api, rid, "accepted")
    for mismatch in (
        {"version": "V3.0"},
        {"owner": "另一个人"},
        {"title": "其他项目"},
        {"request": "SR-other"},
    ):
        emit(api, rid, "issued", 409, **mismatch)
    assert api.get("/me/requests/" + rid)["stage"] == "accepted"
    api.release(rid, status=409)
    emit(api, rid, "issued")
    assert "results" not in api.get("/me/requests/" + rid)
    api.release(rid)
    res = api.get("/me/requests/" + rid)
    assert res["stage"] == "issued"
    key = res["results"][0]["id"]
    file = api.get("/me/results/" + key + "/download", binary=True)
    assert json.loads(file)["request"] == rid
    api.post("/ops/requests/" + rid + "/revoke", {"reason": "代领授权撤回"}, "复核")
    api.get("/me/results/" + key + "/download", "甲", 404)


def test_correction_and_rejection(api):
    rid = request(api)
    emit(api, rid, "submitted")
    emit(api, rid, "accepted")
    api.post(
        "/ops/requests/" + rid + "/receipts", {**receipt(rid, "correction"), "slot": "document"}, "复核"
    )
    task = api.get("/me/requests/" + rid)["task"]
    data = api.upload(rid, "document", "文档.txt", DOC.encode(), task["id"])
    api.post("/me/tasks/" + task["id"] + "/complete", {"file": data["file"]})
    api.run()
    assert api.get("/me/requests/" + rid)["stage"] == "accepted"
    emit(api, rid, "rejected")
    item = api.get("/me/requests/" + rid)
    assert item["stage"] == "rejected" and "results" not in item
    emit(api, rid, "issued", 409)


def test_no_receipt_or_low_confidence(api):
    rid = request(api)
    url = "/ops/requests/" + rid + "/receipts"
    api.post(url, {**receipt(rid, "submitted"), "original": None}, "复核", 422)
    api.post(url, {**receipt(rid, "submitted"), "verified": False}, "复核", 422)
    emit(api, rid, "issued", 409)
    assert api.get("/me/requests/" + rid)["stage"] == "processing"


def test_self_collection(api):
    rid = request(api, fields={**SOFT, "authorization": "代办，本人领取"})
    emit(api, rid, "submitted")
    emit(api, rid, "accepted")
    emit(api, rid, "issued")
    api.release(rid)
    r = api.get("/me/requests/" + rid)["results"][0]
    assert r["kind"] == "guide"
    api.get("/me/results/" + r["id"] + "/download", "甲", 404)
    api.get("/me/results/" + r["id"] + "/guide", "乙", 404)
    assert api.get("/me/results/" + r["id"] + "/guide")["caseNo"].startswith("DEMO-")


def work(category, bad=False):
    fields = {**BASE, "category": category, "creation": "独创", "author": "青竹", "count": "2"}
    if category == "美术":
        buf = io.BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("01-青竹.png", picture())
            z.writestr("02-其他.png" if bad else "02-青竹.png", picture("red"))
        original = ("图集.zip", buf.getvalue())
    else:
        unit = "章" if category == "小说" else "场"
        data = f"名称：青竹\n作者：青竹\n版本：V1.0\n第1{unit} 春\n第一段\n第{3 if bad else 2}{unit} 夏\n第二段"
        original = ("原作.txt", data.encode())
    return fields, {
        "original": original,
        "draft": ("创作.txt", "手稿".encode()),
        "rights": SOFT_FILES["rights"],
    }


@pytest.mark.parametrize("category", ["美术", "小说", "剧本"])
def test_three_works(api, category):
    good = request(api, "works", *work(category))
    assert api.get("/ops/requests/" + good, "复核")["state"] == "case"
    bad = request(api, "works", *work(category, True))
    assert api.get("/ops/requests/" + bad, "复核")["state"] == "exception"
    api.release(bad, status=409)


def test_latest_rule_expiry_does_not_silently_fall_back(api):
    old = request(api)
    rule = {
        "category": "软件",
        "version": "next-2",
        "authorization": "代办并代领",
        "checklist": ["权属", "原始程序"],
        "valid_until": now() + 300000,
        "reason": "内部演练版本升级",
    }
    api.post("/ops/rules", rule, "管理员")
    new = request(api)
    for rid, version in [(old, "demo-1"), (new, "next-2")]:
        assert api.get("/ops/requests/" + rid, "复核")["policy"]["rule"]["version"] == version
    with api.db.tx() as t:
        t.execute("UPDATE rules SET valid_until=? WHERE version='next-2'", (now() - 1,))
    rid = api.post("/claims", {"code": api.order("software")["code"]})["id"]
    api.post("/requests/" + rid + "/draft", {"fields": SOFT})
    for slot, (name, data) in SOFT_FILES.items():
        api.upload(rid, slot, name, data)
    revision = api.get("/me/requests/" + rid)["draft"]["revision"]
    denied = api.post("/requests/" + rid + "/submit", {"revision": revision}, status=409)
    assert "受理规则" in denied["detail"]
    assert "规则变更" in api.get("/ops/requests/" + old, "复核")["tickets"][0]["kind"]


def test_unknown_lookup_order_and_fencing(api):
    rid = request(api)
    path = "/ops/requests/" + rid
    unknown = receipt(rid, "unknown")
    api.post(path + "/receipts", unknown, "复核")
    assert api.post(path + "/receipts", unknown, "复核")["duplicate"]
    wrong = {**receipt(rid, "submitted", caseNo="DEMO-wrong"), "case_no": "DEMO-wrong", "lookup": True}
    api.post(path + "/receipts", wrong, "复核", 409)
    api.post(path + "/takeover", {"reason": "暂时接管"}, "复核", 409)
    api.post(path + "/receipts", {**receipt(rid, "submitted"), "lookup": True}, "复核")
    emit(api, rid, "accepted")
    emit(api, rid, "issued")
    api.post(path + "/retry", {"reason": "无效重跑"}, "复核", 409)
    api.post(path + "/tasks", {"kind": "file", "slot": "document", "reason": "无效补件"}, "复核", 409)
    api.release(rid)


@pytest.mark.parametrize("key", ["program", "document", "rights"])
def test_insufficient_labels_need_review(api, key):
    rid = request(api, files={**SOFT_FILES, key: ("原件.txt", "无从核对归属的内容".encode())})
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "exception" and "核对" in row["runs"][0]["error"]
    emit(api, rid, "submitted", 409)


def test_short_source_archive_and_unattributed_art(api):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("main.py", PROGRAM.encode())
        archive.writestr("lib/a.py", b"items = []")
    rid = request(api, files={**SOFT_FILES, "program": ("程序.zip", buf.getvalue())})
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "case"
    fields, files = work("美术")
    fields["count"] = "1"
    files["original"] = ("扫描.png", picture())
    bad = request(api, "works", fields, files)
    assert api.get("/ops/requests/" + bad, "复核")["state"] == "exception"


def test_ambiguous_certificate_never_reaches_release(api):
    rid = request(api)
    emit(api, rid, "submitted")
    emit(api, rid, "accepted")
    body = receipt(rid, "issued")
    body["original"] = '{"owner":"其他权利人",' + body["original"][1:]
    api.post(f"/ops/requests/{rid}/receipts", body, "复核", 422)
    assert api.get("/me/requests/" + rid)["stage"] == "accepted"
    api.release(rid, status=409)
    assert not api.get("/ops/requests/" + rid, "复核")["candidates"]
