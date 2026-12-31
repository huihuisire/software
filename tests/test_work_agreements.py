"""Joint and derivative works must have identifiable originals before collation."""

import pytest
from test_registration import emit, request, work

from services.db import sha

AGREEMENT = (
    "名称：青竹\n作者：青竹\n权利人：青竹工作室\n创作方式：合作\n授权范围：代办并代领\n演练协议原件"
)


def joint(creation="合作", text=AGREEMENT):
    fields, files = work("小说")
    fields["creation"] = creation
    if creation == "改编":
        fields["origin"] = "春日手记"
    if text is not None:
        files["agreement"] = ("协议.txt", text.encode())
    return fields, files


@pytest.mark.parametrize("creation", ["合作", "委托", "职务", "改编"])
def test_agreements_retain_original_for_review(api, creation):
    contents = AGREEMENT.replace("合作", creation)
    if creation == "改编":
        contents += "\n原作来源：春日手记"
    rid = request(api, "works", *joint(creation, contents))
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "case" and not row["candidates"]
    proof = row["runs"][0]["evidence"]
    assert proof["digests"]["agreement"] == sha(contents.encode())
    assert "results" not in api.get("/me/requests/" + rid)


@pytest.mark.parametrize(
    ("creation", "key", "why"),
    [
        ("合作", "agreement", "相关合同或共同授权"),
        ("改编", "origin", "原作来源"),
    ],
)
def test_required_conditions_block_submission_before_worker(api, creation, key, why):
    fields, files = joint(creation)
    fields.pop(key, None)
    files.pop(key, None)
    rid = api.post("/claims", {"code": api.order("works")["code"]})["id"]
    draft = api.post(f"/requests/{rid}/draft", {"fields": fields})
    for slot, (name, data) in files.items():
        draft = api.upload(rid, slot, name, data)
    error = api.post(f"/requests/{rid}/submit", {"revision": draft["revision"]}, status=422)
    assert why in error["detail"]
    assert api.get("/me/requests/" + rid)["stage"] == "draft"
    with api.db.tx(False) as t:
        assert not t.one("SELECT id FROM runs WHERE request_id=?", rid)


@pytest.mark.parametrize(
    ("creation", "contents"),
    [
        ("合作", "同意"),
        ("合作", AGREEMENT.replace("作者：青竹", "")),
        ("合作", AGREEMENT.replace("名称：青竹", "")),
        ("委托", AGREEMENT.replace("合作", "委托").replace("权利人：青竹工作室", "")),
        ("合作", AGREEMENT.replace("合作", "职务")),
        ("合作", AGREEMENT.replace("代办并代领", "代办，本人领取")),
        ("合作", AGREEMENT + "\n署名：另一作者"),
        ("改编", AGREEMENT.replace("合作", "改编")),
        ("改编", AGREEMENT.replace("合作", "改编") + "\n原作来源：其他原作"),
    ],
)
def test_inconclusive_or_inconsistent_agreements_must_stop(api, creation, contents):
    rid = request(api, "works", *joint(creation, contents))
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "exception" and not row["candidates"]
    assert all(f["area"] == "original" for f in row["files"])
    assert not api.get("/me/requests/" + rid).get("results")
    emit(api, rid, "submitted", 409)
    api.release(rid, status=409)


def test_only_the_designated_file_can_correct_the_agreement(api):
    rid = request(api, "works", *joint(text="无法识别的演练文件"))
    path = "/ops/requests/" + rid
    assert api.get(path, "复核")["state"] == "exception"
    api.post(
        path + "/tasks", {"kind": "file", "slot": "agreement", "reason": "核对共同授权原件"}, "复核"
    )
    item = api.get("/me/requests/" + rid)
    task = item["task"]
    assert task["slot"] == "agreement" and "draft" not in item
    proof = api.upload(rid, "agreement", "协议.txt", AGREEMENT.encode(), task["id"])
    complete = "/me/tasks/" + task["id"] + "/complete"
    api.post(complete, {"file": proof["file"]}, "乙", 404)
    api.post(complete, {"file": proof["file"]})
    api.run()
    row = api.get(path, "复核")
    assert row["state"] == "case" and row["version"] == 2
    assert not api.get("/me/requests/" + rid).get("results")
    emit(api, rid, "submitted")
