"""Authority-specific checklists remain independent from a verified receipt."""

import io
import json
from datetime import datetime, timedelta
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from test_collation import review_zip
from test_registration import DOC, SOFT, SOFT_FILES, emit, receipt, request, work

from infra.pdf_checks import checked_pdf
from services import storage
from services.catalog import BEIJING, validate_fields
from services.db import pack, sha
from services.production.filing import from_contents
from services.production.types import Review
from services.references import BOOK, snapshot, stamp
from services.security import protect_json, reveal


def notice_time(days=26):
    return (datetime.now(BEIJING) + timedelta(days=days)).replace(second=0, microsecond=0)


@pytest.mark.parametrize("service", ["software", "works"])
def test_notice_controls_the_specific_customer_task_and_new_filing_version(api, service):
    fields, files = (SOFT, SOFT_FILES) if service == "software" else work("小说")
    rid = request(api, service, fields, files)
    path = "/ops/requests/" + rid
    own = "/me/requests/" + rid
    emit(api, rid, "submitted")
    due = notice_time()
    for kind, status in [("correction", 422), ("file", 409)]:
        api.post(
            path + "/tasks", {"kind": kind, "slot": "rights", "reason": "补正须走回执"}, "复核", status
        )
    expected = {"slot": "rights", "deadline": due.isoformat(timespec="minutes")}
    payload = {**receipt(rid, "correction", **expected), **expected}
    result = api.post(path + "/receipts", payload, "复核")
    assert result["matches"]["补正截止时间"] and result["matches"]["补正材料"]
    assert api.post(path + "/receipts", payload, "复核") == {"duplicate": True}
    api.post(
        path + "/receipts",
        {**payload, "deadline": notice_time(27).isoformat(timespec="minutes")},
        "复核",
        409,
    )
    detail = api.get(own)
    task = detail["task"]
    assert task["due"] == int(due.timestamp()) * 1000
    assert task["slot"] == "rights" and "已核对" in task["content"]
    assert not {"fields", "draft", "filing", "results"} & set(detail)
    api.get(own, "乙", 404)
    data = api.upload(rid, "rights", *files["rights"], task["id"])
    api.post("/me/tasks/" + task["id"] + "/complete", {"file": data["file"]})
    api.run()
    row = api.get(path, "复核")
    assert row["version"] == 2 and row["state"] == "case"
    assert row["runs"][0]["evidence"]["inputVersion"] == 2
    assert "task" not in api.get(own)
    emit(api, rid, "accepted")


def test_correction_rejects_ambiguous_invalid_or_mismatched_deadlines(api):
    rid = request(api)
    url = "/ops/requests/" + rid + "/receipts"
    notice = {"slot": "document", "deadline": notice_time().isoformat(timespec="minutes")}
    api.post(url, {**receipt(rid, "submitted"), **notice}, "复核", 422)
    emit(api, rid, "submitted")
    for invalid in [
        {"deadline": notice_time(-1).isoformat(timespec="minutes")},
        {"slot": ""},
        {"deadline": "2035-02-29T10:00+08:00"},
        {"deadline": "2035-12-31T00:30Z"},
        {"deadline": "2035-12-31T00:30+09:00"},
        {"hours": 72},
        {"slot": "other"},
    ]:
        fields = {**notice, **invalid}
        payload = {
            **receipt(rid, "correction", slot=fields["slot"], deadline=fields["deadline"]),
            **fields,
        }
        api.post(url, payload, "复核", 422)
    for other in [{"slot": "rights"}, {"deadline": notice_time(25).isoformat(timespec="minutes")}]:
        bad = {**receipt(rid, "correction", **{**notice, **other}), **notice}
        api.post(url, bad, "复核", 409)
    assert "task" not in api.get("/me/requests/" + rid)
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "case"


def test_retention_risk_adds_a_ticket_without_changing_the_notification(api):
    rid = request(api)
    emit(api, rid, "submitted")
    due = notice_time(31)
    notice = {"slot": "document", "deadline": due.isoformat(timespec="minutes")}
    api.post(
        "/ops/requests/" + rid + "/receipts", {**receipt(rid, "correction", **notice), **notice}, "复核"
    )
    assert api.get("/me/requests/" + rid)["task"]["due"] == int(due.timestamp()) * 1000
    with api.db.tx() as t:
        assert (
            t.scalar("SELECT COUNT(*) FROM tickets WHERE ref=? AND kind LIKE ?", rid, "补正截止前%") == 1
        )


def test_original_authority_must_match_the_signed_input(api):
    rid = request(api)
    with api.db.tx() as t:
        different = protect_json(t.cfg, rid, {**SOFT, "authorization": "代办，本人领取"})
        t.execute("UPDATE requests SET fields=? WHERE id=?", (different, rid))
    emit(api, rid, "submitted", 409)


def test_document_folios_start_at_an_unambiguous_table_of_contents(api):
    prefix = "软件全称：青竹\r\n版本：V1.0\r\n权利人：青竹工作室\r\n\r\n"
    text = ["目　录", "概述", *(f"第{i}项说明" for i in range(3, 32))]
    document = (prefix + "\r\n".join(text)).encode()
    program = "// 软件名称：青竹\n// 版本号：V1.0\n// 软件简称：青\nconst x = 1;".encode()
    fields = {**SOFT, "alias": "青", "languages": "JavaScript", "sourceSize": "4"}
    rid = request(
        api,
        fields=fields,
        files={**SOFT_FILES, "document": ("输入.txt", document), "program": ("程序.txt", program)},
    )
    index, files = review_zip(api, rid)
    assert index["documentStart"] == {
        "start": 5,
        "contents": True,
        "prefix": {"name": "文档/目录前文字.txt", "digest": sha(prefix.encode())},
    }
    assert files["文档/目录前文字.txt"] == prefix.encode()
    assert files["文档/0001.txt"].decode() == "\n".join(text[:30])
    assert [(p["from"], p["to"]) for p in index["文档"]] == [(5, 34), (35, 35)]
    assert index["digests"]["document"] == sha(document)
    assert files["程序/0001.txt"] == program
    with checked_pdf(
        files["文档/核对稿.pdf"],
        [["第 1 页", "目录", "原文第 5 至 34 行"], ["第 2 页", "第31项说明", "原文第 35 至 35 行"]],
        "目录起编",
    ) as pdf:
        assert len(pdf) == 2
    info = index["filing"]
    report = files[info["name"]]
    assert sha(report) == info["digest"]
    assert "JavaScript" in report.decode() and "JavaScript" not in str(info)
    assert "开发目的" in info["missing"] and "编程语言" not in info["missing"]
    assert all("总行数" not in s for s in info["notes"])
    assert "签章页" in report.decode() and "未经机构确认" in report.decode()
    assert "filing" not in str(api.get("/me/requests/" + rid))
    assert "filing" not in str(api.get("/ops/requests/" + rid, "客服"))


@pytest.mark.parametrize(
    "source", [DOC, DOC + "\n目录\n正文", "目录\n目录\n第 1 章", "标题\n目录\n正文", "内容提及目录"]
)
def test_missing_ambiguous_or_prefaced_contents_never_remove_text(source):
    with ZipFile(io.BytesIO(), "w") as archive:
        assert from_contents(source, archive) == (source, {"start": 1, "contents": False})
        assert not archive.namelist()


@pytest.mark.parametrize(
    "extra",
    [
        {"alias": "青竹"},
        {"alias": " 无 "},
        {"rightsScope": "部分权利"},
        {"sourceSize": "-1"},
        {"sourceSize": "1.1"},
        {"sourceSize": "001"},
        {"finished": "20250203"},
        {"finished": "2025-02-31"},
        {"publishPlace": "北京"},
        {"softwareNature": "修改本方软件"},
    ],
)
def test_invalid_optional_fields_block_final_only_as_applicable(extra):
    with pytest.raises(HTTPException) as failure:
        validate_fields("software", {**SOFT, **extra}, True)
    assert failure.value.status_code == 422


@pytest.mark.parametrize(
    ("extra", "slot", "line"),
    [
        *[
            ({"development": way}, "developmentProof", "开发方式：" + way)
            for way in ("合作开发", "委托开发", "下达任务开发")
        ],
        (
            {"softwareNature": "修改他人软件", "changes": "演练变更说明"},
            "license",
            "授权范围：代办并代领",
        ),
        *[
            ({"acquisition": way}, "succession", "权利取得方式：" + way)
            for way in ("受让", "承受", "继承")
        ],
    ],
)
def test_software_ownership_specific_originals_are_required(api, extra, slot, line):
    rid = api.post("/claims", {"code": api.order("software")["code"]})["id"]
    path = f"/requests/{rid}"
    api.post(path + "/draft", {"fields": {**SOFT, **extra}})
    for key, (name, data) in SOFT_FILES.items():
        draft = api.upload(rid, key, name, data)
    api.post(path + "/submit", {"revision": draft["revision"]}, status=422)
    assert api.get("/me" + path)["stage"] == "draft"
    proof = (DOC + "\n" + line).encode()
    version = api.upload(rid, slot, "演练证明.txt", proof)["revision"]
    api.post(path + "/submit", {"revision": version})
    api.run()
    index, _ = review_zip(api, rid)
    assert index["digests"][slot] == sha(proof)
    assert "results" not in api.get("/me" + path)


@pytest.mark.parametrize(
    "label",
    [
        "授权范围：代办，本人领取",
        "发表情况：已发表",
        "首次发表日期：2025-04-19",
        "首次发表地点：北京",
        "开发方式：委托开发",
        "开发完成日期：2025-04-19",
        "软件名称：另一软件",
    ],
)
def test_inconsistent_proof_stops_before_receipt(api, label):
    data = (DOC + "\n" + label).encode()
    rid = request(api, files={**SOFT_FILES, "rights": ("核对.txt", data)})
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "exception"
    emit(api, rid, "submitted", 409)


def test_checklist_distinguishes_publication_and_source_statistics(api):
    fields = {
        **SOFT,
        "sourceSize": "110",
        "published": "已发表",
        "publishDate": "2025-02-01",
        "rightsScope": "部分权利",
        "rightsItems": "演练限定权项",
    }
    index, files = review_zip(api, request(api, fields=fields))
    summary = index["filing"]
    assert "首次发表地点" in summary["missing"]
    assert all(word in str(summary["notes"]) for word in ("目录", "总行数", "早于", "部分权利"))
    assert "演练限定权项" in files[summary["name"]].decode()


def test_work_checklist_is_not_the_software_deposit_flow(api):
    rid = request(api, "works", *work("剧本"))
    row = api.get("/ops/requests/" + rid, "复核")
    info = row["runs"][0]["evidence"]["filing"]
    assert "创作完成地点" in info["missing"] and "编程语言" not in info["missing"]
    assert "承诺书" in str(info) and "目录" not in str(info)
    assert "filing" not in str(api.get("/me/requests/" + rid))


def test_valid_old_edition_can_still_run_and_wrong_market_or_changed_content_cannot():
    for markets in [["小米演练"], ["华为演练"], ["小米演练", "华为演练"]]:
        ref = snapshot("app", markets)
        assert stamp("app", {"reference": ref, "markets": markets[::-1]})
        ref["version"] = "cn-20261231.1"
        ref["digest"] = sha(pack({k: v for k, v in ref.items() if k != "digest"}).encode())
        assert stamp("app", {"reference": ref, "markets": markets})
        with pytest.raises(Review):
            stamp("app", {"reference": ref, "markets": []})
    ref = snapshot("software")
    ref["sources"].pop("r11-form")
    ref["digest"] = sha(pack({k: v for k, v in ref.items() if k != "digest"}).encode())
    with pytest.raises(Review):
        stamp("software", {"reference": ref})


def test_previous_software_order_keeps_original_checklist_folios_and_slots(api, monkeypatch):
    import services.api.requests as requests
    from services.catalog import PREVIOUS_COLLATION

    with monkeypatch.context() as patch:
        patch.setitem(BOOK, "version", "cn-20261231.1")
        patch.setitem(BOOK["profiles"], "software", ["soft-law", "soft-thu", "soft-case"])
        patch.setattr(requests, "SOFTWARE_COLLATION", PREVIOUS_COLLATION)
        rid = request(api)
    path = "/ops/requests/" + rid
    api.post(path + "/retry", {"reason": "旧版沿用原口径"}, "复核")
    api.run()
    row = api.get(path, "复核")
    proof = row["runs"][0]["evidence"]
    assert proof["reference"]["version"] == "cn-20261231.1"
    assert "referenceTopics" not in row
    assert proof["collation"]["profile"] == PREVIOUS_COLLATION and "filing" not in proof
    assert {o["key"] for o in row["options"]} == {"program", "document", "rights"}
    emit(api, rid, "submitted")


@pytest.mark.parametrize("issue", ["packetDigest", "filing", "artifacts", "versions"])
def test_changed_filing_evidence_cannot_be_recorded_or_released(api, issue):
    rid = request(api)
    for event in ("submitted", "accepted", "issued"):
        emit(api, rid, event)
    with api.db.tx() as t:
        rec = t.one("SELECT * FROM runs WHERE request_id=?", rid)
        value = json.loads(reveal(t.cfg, rec["id"], rec["evidence"]))
        if issue == "versions":
            v = json.loads(rec["versions"])
            v["tool"] = "a4-demo-1"
            t.execute("UPDATE runs SET versions=? WHERE id=?", (pack(v), rec["id"]))
        else:
            value.pop(issue)
            t.execute(
                "UPDATE runs SET evidence=? WHERE id=?",
                (protect_json(t.cfg, rec["id"], value), rec["id"]),
            )
    api.release(rid, status=409)
    assert "results" not in api.get("/me/requests/" + rid)


def test_recheck_the_actual_issued_file_at_release_even_if_comparison_was_positive(api):
    rid = request(api, "works", *work("美术"))
    for event in ("submitted", "accepted", "issued"):
        emit(api, rid, event)
    with api.db.tx() as t:
        item = t.one("SELECT * FROM case_events WHERE request_id=? AND kind='issued'", rid)
        raw = json.loads(storage.get(t, rid, item["evidence"], "staging"))
        bad = storage.put(
            t, rid, "staging", "receipt", "演练版本.json", pack({**raw, "version": "V20"}).encode()
        )
        t.execute("UPDATE case_events SET evidence=? WHERE id=?", (bad, item["id"]))
        t.execute("UPDATE results SET blob_id=? WHERE request_id=?", (bad, rid))
    api.release(rid, status=409)
    assert "results" not in api.get("/me/requests/" + rid)


@pytest.mark.parametrize("service", ["software", "works"])
def test_new_catalogue_cannot_silently_remove_filing_checks(api, monkeypatch, service):
    from services.references import EDITIONS

    # Simulate an approved editorial change, without adding a real edition.
    edition = "test-next"
    monkeypatch.setitem(BOOK, "version", edition)
    key = BOOK["profiles"][service][0]
    monkeypatch.setitem(BOOK["sources"][key], "note", "仅在本次测试中更改说明")
    reference = snapshot(service)
    with pytest.raises(Review, match="文档依据"):
        stamp(service, {"reference": reference})
    monkeypatch.setitem(EDITIONS, edition, {service: reference["digest"]})

    fields, files = (SOFT, SOFT_FILES) if service == "software" else work("小说")
    rid = request(api, service, fields, files)
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "case"
    proof = row["runs"][0]["evidence"]
    assert proof["reference"]["version"] == edition
    assert proof["filing"]["name"] == "内部填表对照.txt"
    assert proof["packetDigest"]
    assert "filing" not in api.get("/me/requests/" + rid)

    # Even this approved new version cannot record a receipt after losing its packet.
    with api.db.tx() as t:
        rec = t.one("SELECT * FROM runs WHERE request_id=?", rid)
        stored = json.loads(reveal(t.cfg, rec["id"], rec["evidence"]))
        stored.pop("packetDigest")
        t.execute(
            "UPDATE runs SET evidence=? WHERE id=?",
            (protect_json(t.cfg, rec["id"], stored), rec["id"]),
        )
    emit(api, rid, "submitted", status=409)
