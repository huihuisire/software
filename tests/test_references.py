"""Only approved operators see reference snapshots. Corrections retain the same edition."""

import json
from datetime import date
from urllib.parse import urlsplit

import pytest
from test_acceptance import FIELDS, FILES
from test_market_review import HW, MI, RECEIPT, prepare
from test_registration import emit, request, work

from services.config import ROOT
from services.db import pack
from services.production.types import Review
from services.references import BOOK, review_topics, snapshot, stamp
from services.security import protect_json, reveal


def test_public_document_matches_the_selected_official_pages_and_cases():
    document = (ROOT / "docs/06-文档规范与公开案例.md").read_text("utf8")
    assert BOOK["version"] in document and f"{len(BOOK['sources'])} 条来源" in document
    urls = [entry["url"] for entry in BOOK["sources"].values()]
    assert len(set(urls)) == len(urls)
    for url in urls:
        assert f"]({url})" in document
    assert {key for key in BOOK["profiles"]["software"] if key.startswith("r11-")} == {
        "r11-notes",
        "r11-files",
        "r11-form",
        "r11-faq",
        "r11-integrity",
    }
    assert {"work-notes", "work-files", "work-form"} <= set(BOOK["profiles"]["works"])
    for markets in [[MI], [HW], [HW, MI]]:
        stamp("app", {"reference": snapshot("app", markets), "markets": markets})


def test_sources_are_scoped_and_current_when_captured():
    assert set(BOOK["profiles"]) == {"software", "works", "manual", "acceptance", "app"}
    assert set(BOOK["sources"]) == set().union(*BOOK["profiles"].values())
    for source in BOOK["sources"].values():
        parsed = urlsplit(source["url"])
        assert parsed.scheme == "https" and parsed.hostname and not parsed.username
        assert not source["date"] or date.fromisoformat(source["date"]) <= date.fromisoformat(
            BOOK["checked"]
        )
        assert source["note"] and source["name"]
    for service in BOOK["profiles"]:
        ref = snapshot(service, [MI, HW])
        assert "公开案例" in {s["type"] for s in ref["sources"].values()}
        stamp(service, {"reference": ref, "markets": [MI, HW]})
        if service == "app":
            with pytest.raises(Review):
                stamp(service, {"reference": ref})
        ref["sources"].clear()
        with pytest.raises(Review):
            stamp(service, {"reference": ref, "markets": [MI, HW]})
    assert snapshot("pilot") is None
    assert set(snapshot("app", [HW])["sources"]) == {"hw-apk"}
    assert "hw-apk" not in snapshot("app", [MI])["sources"]


def test_inputs_frozen_and_private_through_retries(api, monkeypatch):
    rid = api.submit(api.order("acceptance")["code"], FIELDS, FILES)
    path = "/ops/requests/" + rid
    locked = api.get(path, "复核")["policy"]["reference"]
    monkeypatch.setitem(BOOK["sources"]["gb-doc"], "name", "后续版本名称")
    api.run()
    api.post(path + "/retry", {"reason": "按锁定版本复核"}, "复核")
    api.run()
    detail = api.get(path, "复核")
    assert detail["policy"]["reference"] == locked != snapshot("acceptance")
    assert detail["referenceTopics"].keys() == locked["sources"].keys()
    assert detail["referenceTopics"]["acceptance-hn"]["files"] == ["PDF 验收单（1 页）"]
    assert "验收日期" in str(detail["referenceTopics"]["acceptance-hn"]["labels"])
    assert len(detail["runs"]) == 2
    assert all(
        r["versions"]["reference"] == locked["version"]
        and r["evidence"]["reference"]["digest"] == locked["digest"]
        for r in detail["runs"]
    )
    api.release(rid)
    for data in [api.get(path, "客服"), api.get("/me/requests/" + rid)]:
        assert "reference" not in str(data) and "gov.cn" not in str(data)
        assert "验收意见及附件入口" not in str(data)


def test_topics_follow_only_the_verified_market_scope():
    for markets in [[MI], [HW], [HW, MI]]:
        policy = {"markets": markets, "reference": snapshot("app", markets)}
        frozen = pack(policy)
        topics = review_topics("app", policy)
        assert set(topics) == set(policy["reference"]["sources"])
        assert ("hw-apk" in topics) == (HW in markets)
        assert ("mi-create" in topics) == (MI in markets)
        assert pack(policy) == frozen
        assert review_topics("app", {**policy, "markets": []}) is None
        assert review_topics("software", policy) is None
        policy["reference"]["sources"].clear()
        assert review_topics("app", policy) is None
    assert review_topics("pilot", {}) is None


def test_software_and_work_instruction_topics_remain_separate(api):
    for service, form, key, notice, absent in (
        ("software", (), "r11-notes", "发出补正通知", "works-bj"),
        ("works", work("小说"), "work-notes", "接到补正通知书", "soft-law"),
    ):
        rid = request(api, service, *form)
        for role in ("管理员", "复核"):
            detail = api.get("/ops/requests/" + rid, role)
            topics = detail["referenceTopics"]
            assert notice in topics[key]["tip"] and absent not in topics
            assert topics.keys() == detail["policy"]["reference"]["sources"].keys()
        assert "referenceTopics" not in api.get("/ops/requests/" + rid, "客服")
        assert "referenceTopics" not in api.get("/me/requests/" + rid)


def damage(api, rid, defect, channel=""):
    with api.db.tx() as t:
        if defect == "policy":
            item = t.one("SELECT policy FROM inputs WHERE request_id=?", rid)
            policy = json.loads(item["policy"])
            policy.pop("reference")
            t.execute("UPDATE inputs SET policy=? WHERE request_id=?", (pack(policy), rid))
            return
        r = t.one("SELECT * FROM runs WHERE request_id=? AND channel=?", rid, channel)
        proof = json.loads(reveal(t.cfg, r["id"], r["evidence"]))
        versions = json.loads(r["versions"])
        if defect == "versions":
            versions.pop("reference")
        elif defect == "missing":
            proof.pop("reference")
        elif defect == "sources":
            proof["reference"]["sources"].pop()
        else:
            proof["reference"]["digest"] = "0" * 64
        t.execute(
            "UPDATE runs SET versions=?,evidence=? WHERE id=?",
            (pack(versions), protect_json(t.cfg, r["id"], proof), r["id"]),
        )


@pytest.mark.parametrize("defect", ["policy", "versions", "missing", "digest", "sources"])
def test_inconsistent_document_edition_cannot_be_released(api, defect):
    rid = api.submit(api.order("acceptance")["code"], FIELDS, FILES)
    api.run()
    damage(api, rid, defect)
    assert "文档依据" in api.release(rid, status=409)["detail"]
    assert "results" not in api.get("/me/requests/" + rid)


def test_both_receipt_kinds_and_second_channel_require_proof(api):
    rid = request(api, "works", *work("小说"))
    damage(api, rid, "digest")
    emit(api, rid, "submitted", status=409)
    agency = prepare(api, agency=True)
    damage(api, agency, "versions", MI)
    api.post(f"/ops/requests/{agency}/markets", RECEIPT, "复核", 409)
    rid = prepare(api, dual=True)
    damage(api, rid, "missing", HW)
    api.release(rid, status=409)
    assert "results" not in api.get("/me/requests/" + rid)
