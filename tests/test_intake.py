import hashlib
import io
from zipfile import ZipFile

import pytest
from conftest import MANUAL
from fastapi import HTTPException
from PIL import Image

from services.db import now
from services.storage import cleanup, scan


def picture(color="navy", size=(640, 400)):
    image = Image.new("RGB", size, color)
    for n in range(10, 120):
        image.paste("white", (n, 12, n + 1, 80))
    fp = io.BytesIO()
    image.save(fp, "PNG")
    return fp.getvalue()


def test_file_resumption(api):
    rid = api.post("/claims", {"code": api.order()["code"]})["id"]
    fields = {
        **MANUAL,
        "source": "上传截图",
        "step1": "新建项目",
        "step2": "查询项目",
        "step3": "查看统计",
    }
    draft = f"/requests/{rid}/draft"
    saved = api.post(draft, {"fields": fields})
    api.post(draft, {"fields": MANUAL}, "甲", 409)
    api.login("甲")
    assert api.get(f"/me/requests/{rid}")["draft"]["fields"] == fields
    data = picture()
    info = {
        "slot": "screen1",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "name": "第一项.png",
        "revision": saved["revision"],
    }
    url = f"/requests/{rid}/uploads"
    key = api.post(url, info)["id"]
    api.request("PUT", f"/uploads/{key}?offset=0", "乙", 404, content=data[:80])
    api.request("PUT", f"/uploads/{key}?offset=0", "甲", 200, content=data[:80])
    api.post(f"/uploads/{key}/finish", {}, "甲", 409)
    assert api.post(url, info)["offset"] == 80
    result = api.upload(rid, "screen1", "第一项.png", data)
    assert result["digest"] == info["sha256"]
    api.upload(rid, "screen2", "伪造.png", b"not a screenshot", status=422)
    with api.db.tx() as t:
        t.execute("UPDATE blobs SET scan='pending' WHERE id=?", (result["file"],))
    api.post(f"/requests/{rid}/submit", {"revision": result["revision"]}, "甲", 422)
    with api.db.tx() as t:
        t.execute("UPDATE blobs SET expires=?", (now() - 10,))
        assert cleanup(t) == 1
    assert not (api.db.cfg.objects / "original" / result["file"]).exists()


def test_zips_are_bounded():
    for name, data in [
        ("../oops.txt", "unsafe"),
        ("test.exe", "invalid"),
        ("test.txt", "EICAR-STANDARD-ANTIVIRUS-TEST-FILE"),
    ]:
        fp = io.BytesIO()
        with ZipFile(fp, "w") as z:
            z.writestr(name, data)
        with pytest.raises(HTTPException):
            scan("source.zip", fp.getvalue(), ["zip"])


def test_outbox_locked_and_private(api):
    rid = api.submit(api.order()["code"])
    api.post(f"/requests/{rid}/submit", {})
    with api.db.tx(False) as t:
        assert t.scalar("SELECT count(*) FROM inputs") == 1
        assert t.scalar("SELECT count(*) FROM events WHERE kind='produce' AND status='pending'") == 1
        assert MANUAL["title"] not in t.scalar("SELECT fields FROM requests")
    assert "draft" not in api.get(f"/me/requests/{rid}")
    api.post(f"/requests/{rid}/draft", {"fields": {}}, "甲", 409)
    api.post(f"/requests/{rid}/submit", {"fields": {}}, "甲", 422)


def test_fixture_role_must_match_capture(api):
    rid = api.post("/claims", {"code": api.order()["code"]})["id"]
    saved = api.post(f"/requests/{rid}/draft", {"fields": {**MANUAL, "role": "只读访客"}})
    denied = api.post(f"/requests/{rid}/submit", saved, status=422)
    assert "项目管理员" in denied["detail"]
    with api.db.tx(False) as t:
        assert not t.scalar("SELECT COUNT(*) FROM inputs WHERE request_id=?", rid)
    assert api.get("/me/requests/" + rid)["stage"] == "draft"


def test_upload_respects_draft_revision_and_recovers_lost_receipt(api):
    rid = api.post("/claims", {"code": api.order()["code"]})["id"]
    fields = {**MANUAL, "source": "上传截图", "step1": "新建项目", "step2": "查询", "step3": "查看"}
    url = f"/requests/{rid}"
    rev = api.post(url + "/draft", {"fields": fields})["revision"]

    def prepare(color):
        img = picture(color)
        body = {
            "slot": "screen1",
            "size": len(img),
            "name": "图.png",
            "sha256": hashlib.sha256(img).hexdigest(),
            "revision": rev,
        }
        key = api.post(url + "/uploads", body)["id"]
        api.request("PUT", f"/uploads/{key}?offset=0", "甲", 200, content=img)
        return key, body

    first, body = prepare("red")
    stale, stale_body = prepare("green")
    receipt = api.post("/uploads/" + first + "/finish", {})
    assert receipt["revision"] == rev + 1
    # A retry after losing the network reply returns the committed object.
    resumed = api.post(url + "/uploads", body)
    assert resumed["id"] == first and resumed["offset"] == body["size"]
    assert api.post("/uploads/" + first + "/finish", {}) == receipt
    api.post("/uploads/" + stale + "/finish", {}, status=409)
    api.post(url + "/uploads", stale_body, status=409)
    api.post(url + "/submit", {"revision": rev}, status=409)
    api.post(url + "/submit", {"revision": rev + 1})
    with api.db.tx(False) as t:
        assert t.scalar("SELECT blob_id FROM attachments WHERE request_id=?", rid) == receipt["file"]
        assert t.scalar("SELECT COUNT(*) FROM blobs WHERE request_id=?", rid) == 1


@pytest.mark.parametrize("data", [b'{"a":true,"a":false}', b'{"x":[{"k":1,"k":2}]}', b'{"a":NaN}'])
def test_ambiguous_json_is_not_usable(data):
    with pytest.raises(HTTPException):
        scan("原始证据.json", data, ["json"])
