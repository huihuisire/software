"""Uploaded steps must stay paired with their screenshots from draft to release."""

import io
import json

import pytest
from conftest import MANUAL
from docx import Document
from docx.oxml.ns import qn

from infra.pdf_checks import checked_pdf
from infra.samples import picture
from services.db import sha
from services.workflows import engine


def upload_case(order):
    fields = {**MANUAL, "source": "上传截图", "stepOrder": order}
    files = {}
    for key in order:
        fields["heading" + key] = "管理区域 " + key
        fields["step" + key] = "打开工作台，切换到区域 " + key
        fields["expected" + key] = "显示区域 " + key + " 的清单"
        files["screen" + key] = ("区域" + key + ".png", picture(int(key)))
    return fields, files


def test_order_validation_and_discard(api):
    rid = api.post("/claims", {"code": api.order()["code"]})["id"]
    path = f"/requests/{rid}"
    fields, files = upload_case(["8", "1"])
    api.post(path + "/draft", {"fields": fields})
    api.upload(rid, "screen8", *files["screen8"])
    for patch in [
        {"stepOrder": order}
        for order in ([], None, "1", {"1": True}, [["1"]], [1], ["8", "8"], ["0"], ["9"])
    ] + [
        {"step2": "不在需求范围内"},
        {"stepOrder": ["1"]},
        {"source": "自有测试站"},
        {"heading8": "字" * 17},
        {"expected1": False},
        {"expected1": "字" * 65},
    ]:
        api.post(path + "/draft", {"fields": {**fields, **patch}, "revision": 2}, "甲", 422)
    shorter, _ = upload_case(["1"])
    api.post(path + "/draft", {"fields": shorter, "revision": 2})
    api.post(path + "/draft", {"fields": fields, "revision": 2}, "甲", 409)
    api.post(path + "/draft", {"fields": fields, "revision": 3})
    assert not api.get("/me" + path)["draft"]["files"]
    api.post(path + "/submit", {"revision": 4}, "甲", 422)
    api.upload(rid, "screen1", *files["screen1"])
    api.post(path + "/draft", {"fields": {**fields, "step8": " "}, "revision": 5})
    api.post(path + "/submit", {"revision": 6}, "甲", 422)
    api.post(path + "/draft", {"fields": {**MANUAL, "stepOrder": ["1"]}, "revision": 6}, "甲", 422)


@pytest.mark.parametrize("order", [["7"], ["3", "1", "8", "5", "4", "6", "7", "2"]])
def test_upload_to_private_delivery_preserves_order(api, order):
    fields, files = upload_case(order)
    rid = api.submit(api.order()["code"], fields, files)
    path = f"/requests/{rid}"
    api.run()
    detail = api.get("/ops" + path, "复核")
    assert detail["state"] == "review"
    run = detail["runs"][0]
    assert run["steps"] == 2 * len(order) + 2
    evidence = run["evidence"]["steps"]
    assert [e["mode"] for e in evidence] == ["screen" + key for key in order]
    assert [e["title"] for e in evidence] == [fields["heading" + k] for k in order]
    assert [e["expected"] for e in evidence] == [fields["expected" + k] for k in order]
    assert api.get("/me" + path).keys() <= {
        "id",
        "name",
        "stage",
        "service",
        "test",
        "notice",
        "updated",
        "timeline",
    }
    api.post(path + "/draft", {"fields": fields}, "甲", 409)
    api.release(rid)
    me = api.get("/me" + path)
    assert "管理区域" not in str(me) and "screen" not in str(me)
    docs = {}
    for output in me["results"]:
        url = f"/me/results/{output['id']}/download"
        api.get(url, "乙", 404)
        docs[output["kind"]] = api.get(url, binary=True)
    doc = Document(io.BytesIO(docs["docx"]))
    expected = []
    for i, k in enumerate(order, 1):
        heading = f"{i:02d}　管理区域 {k}"
        expected.append([heading, fields["step" + k], fields["expected" + k], f"图 {i} 管理区域 {k}"])
        rel = doc.inline_shapes[i - 1]._inline.xpath(".//a:blip")[0].get(qn("r:embed"))
        assert sha(doc.part.related_parts[rel].blob) == evidence[i - 1]["digest"]
    assert [p.text for p in doc.paragraphs if p.style.name == "Heading 1"] == [v[0] for v in expected]
    expected.insert(
        0,
        [
            "操作目录",
            "开始之前",
            "遇到问题",
            *[f"管理区域 {key} 第 {i} 页" for i, key in enumerate(order, 2)],
        ],
    )
    with checked_pdf(docs["pdf"], expected, "交付结果") as rendered:
        assert len(rendered) == len(order) + 1
        assert run["evidence"]["pages"] == len(rendered)


def test_missing_reordered_step_only_allows_its_file(api):
    fields, files = upload_case(["1", "7", "3", "6"])
    missing = files.pop("screen7")
    rid = api.submit(api.order()["code"], fields, files)
    api.run()
    task = api.get("/me/requests/" + rid)["task"]
    assert task["slot"] == "screen7" and "操作 2" in task["label"]
    api.post(
        f"/requests/{rid}/uploads",
        {"slot": "screen2", "task": task["id"], "name": "图片.png", "size": 42, "sha256": "0" * 64},
        "甲",
        409,
    )
    restored = api.upload(rid, "screen7", *missing, task["id"])
    api.post(f"/me/tasks/{task['id']}/complete", {"file": restored["file"]})
    api.run()
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "review" and row["version"] == 2
    with api.db.tx(False) as t:
        entries = t.all("SELECT manifest FROM inputs WHERE request_id=? ORDER BY version", rid)
    before, after = (json.loads(item["manifest"]) for item in entries)
    assert after.pop("screen7")["id"] == restored["file"]
    assert before == after


def test_budget_precedes_render_and_sensitive_fields_go_to_review(api, monkeypatch):
    with api.db.tx() as t:
        t.execute("UPDATE packages SET max_steps=8 WHERE id='manual'")
    fields, files = upload_case(["1", "2", "3", "4"])
    rid = api.submit(api.order()["code"], fields, files)
    with monkeypatch.context() as patch:
        patch.setattr(engine, "build", lambda job: pytest.fail("未检查预算"))
        api.run()
    assert "超过费用" in api.get("/ops/requests/" + rid, "复核")["runs"][0]["error"]
    for key in ("heading1", "expected1"):
        fields, files = upload_case(["1"])
        fields[key] = "密码=合成示例"
        rid = api.submit(api.order()["code"], fields, files)
        api.run()
        assert "敏感" in api.get("/ops/requests/" + rid, "复核")["runs"][0]["error"]
        assert "results" not in api.get("/me/requests/" + rid)


def test_review_uses_only_submitted_originals(api):
    rid = api.post("/claims", {"code": api.order()["code"]})["id"]
    path = f"/requests/{rid}"
    fields, files = upload_case(["4", "3"])
    api.post(path + "/draft", {"fields": fields})
    removed = api.upload(rid, "screen4", *files["screen4"])
    replaced = api.upload(rid, "screen3", "旧截图.png", picture(5))
    shorter, _ = upload_case(["3"])
    api.post(path + "/draft", {"fields": shorter, "revision": replaced["revision"]})
    current = api.upload(rid, "screen3", *files["screen3"])
    api.post(path + "/submit", {"revision": current["revision"]})
    row = api.get("/ops" + path, "复核")
    assert [item["id"] for item in row["files"]] == [current["file"]]
    url = "/ops" + path + "/files/"
    for receipt in (removed, replaced):
        api.post(url + receipt["file"], {"reason": "检查草稿隔离"}, "复核", 404)
    raw = api.request(
        "POST", url + current["file"], "复核", 200, binary=True, json={"reason": "核对截图"}
    )
    assert raw == files["screen3"][1]
