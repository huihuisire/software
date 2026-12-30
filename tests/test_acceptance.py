import io
import json
from pathlib import Path
from zipfile import ZipFile

from docx import Document

EXAMPLES = Path(__file__).parents[1] / "apps/public/examples"
FIELDS = {
    "title": "青竹项目",
    "version": "V1.0",
    "description": "青竹项目演练",
    "chapters": ["需求", "设计", "数据库", "接口", "部署", "使用", "测试", "验收"],
    "consent": True,
}
FACTS = json.loads((EXAMPLES / "facts.json").read_text("utf8"))
FILES = {
    "contract": ("合同.txt", (EXAMPLES / "contract.txt").read_bytes()),
    "facts": ("记录.json", (EXAMPLES / "facts.json").read_bytes()),
}


def test_document_pack(api):
    rid = api.submit(api.order("acceptance")["code"], FIELDS, FILES)
    api.run()
    detail = api.get("/ops/requests/" + rid, "复核")
    assert detail["state"] == "review"
    evidence = detail["runs"][0]["evidence"]
    assert [r["status"] for r in evidence["matrix"]] == ["据记录通过", "未验证"]
    assert "T01" in evidence["matrix"][0]["source"]
    assert "matrix" not in str(api.get("/me/requests/" + rid))
    api.release(rid)
    key = api.get("/me/requests/" + rid)["results"][0]["id"]
    with ZipFile(io.BytesIO(api.get("/me/results/" + key + "/download", binary=True))) as z:
        assert len(z.namelist()) == 8
        for i, name in enumerate(FIELDS["chapters"], 1):
            b = z.read(f"{i:02d}-{name}.docx")
            text = "".join(p.text for p in Document(io.BytesIO(b)).paragraphs)
            assert "V1.0" in text and "性能达标" not in text
            if name in ("测试", "验收"):
                assert "未验证" in text


def test_invalidation_scope_and_isolation(api):
    rid = api.submit(api.order("acceptance")["code"], FIELDS, FILES)
    other = api.submit(api.order("acceptance")["code"], FIELDS, FILES)
    api.run()
    index = api.get(f"/ops/requests/{rid}/facts", "复核")
    key = next(f["id"] for f in index if f["key"] == "F2")
    for who in ("乙", "客服"):
        api.get(f"/ops/requests/{rid}/facts", who, 403)
    api.post(f"/ops/requests/{other}/facts/{key}/invalidate", {"reason": "不得跨单"}, "复核", 404)
    changed = api.post(f"/ops/requests/{rid}/facts/{key}/invalidate", {"reason": "接口来源变更"}, "复核")
    assert sorted(changed["chapters"]) == sorted(["接口", "设计"])
    api.release(rid, status=409)
    api.release(other)
    api.post("/ops/requests/" + rid + "/revoke", {"reason": "用途撤回"}, "复核")
    api.get(f"/ops/requests/{rid}/facts", "复核", 409)


def test_unrelated_source_or_conflict(api):
    for patch in [{"project": "其他项目"}, {"version": "V2.0"}, {"requestId": "SR-wrong"}]:
        files = {**FILES, "facts": ("证据.json", json.dumps({**FACTS, **patch}).encode())}
        rid = api.submit(api.order("acceptance")["code"], FIELDS, files)
        api.run()
        assert api.get("/ops/requests/" + rid, "复核")["state"] == "exception"
