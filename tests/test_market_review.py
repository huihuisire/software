"""APP packages must match the frozen channel, input, candidate and receipt."""

import io
import json
from zipfile import ZipFile

import pytest
from PIL import Image
from test_market import APP, FILES

from services import storage
from services.catalog import MARKETS
from services.db import pack, sha
from services.production.market import archive
from services.security import protect_json, reveal

MI = "小米演练"
HW = "华为演练"
WHY = {"reason": "逐项核对渠道"}
RECEIPT = {**WHY, "channel": MI, "receipt": "DEMO-closed", "status": "approved"}


def prepare(api, *, agency=False, dual=False, files=None):
    options = {"agency": True, "sku": "APP-AGENCY", "amount": 49900} if agency else {}
    item = api.order("app", markets=[MI, HW] if dual else [MI], **options)
    rid = api.submit(item["code"], APP, files or FILES)
    api.run()
    return rid


def detail(api, rid):
    return api.get("/ops/requests/" + rid, "复核")


def replace_candidate(api, rid, edit):
    # Model a packager writing a different, valid storage object. Storage itself still verifies.
    with api.db.tx() as t:
        row = t.one(
            "SELECT * FROM results WHERE request_id=? AND channel=? AND status='candidate'", rid, MI
        )
        data = storage.get(t, rid, row["blob_id"], "staging")
        with ZipFile(io.BytesIO(data)) as z:
            parts = {name: z.read(name) for name in z.namelist()}
        edit(parts)
        blob = storage.put(t, rid, "staging", "market", row["name"], archive(parts))
        t.execute("UPDATE results SET blob_id=? WHERE id=?", (blob, row["id"]))


def test_channel_rules_are_frozen_and_can_change_independently(api, monkeypatch):
    first = prepare(api, dual=True)
    before = detail(api, first)
    for run in before["runs"]:
        proof = run["evidence"]
        rule = MARKETS[run["channel"]]
        assert proof["rule"] == rule
        assert run["versions"]["rule"] == rule["version"]
        assert proof["checklist"]["members"] == 6
        assert proof["checklist"]["package"] == next(
            c["digest"] for c in before["candidates"] if c["channel"] == run["channel"]
        )
        assert proof["comparison"]["verified"] is False
    monkeypatch.setitem(MARKETS, MI, {**MARKETS[MI], "version": "mi-preview-3", "height": 2000})
    newer = prepare(api, dual=True)
    api.post("/ops/requests/" + first + "/retry", {**WHY, "channel": MI}, "复核")
    pending = detail(api, first)
    assert [c["channel"] for c in pending["candidates"]] == [HW]
    old = next(c["blob_id"] for c in before["candidates"] if c["channel"] == MI)
    url = f"/ops/requests/{first}/files/" + old
    assert old not in {f["id"] for f in pending["files"]}
    api.post(url, WHY, "复核", 404)
    api.run()
    api.post(url, WHY, "复核", 404)

    def digests(row):
        return {c["channel"]: c["digest"] for c in row["candidates"]}

    assert digests(before) == digests(detail(api, first))
    assert digests(before)[HW] == digests(detail(api, newer))[HW]
    assert digests(before)[MI] != digests(detail(api, newer))[MI]
    api.release(first)
    api.release(newer)
    public = api.get("/me/requests/" + first)
    assert all(set(m) == {"channel", "state"} for m in public["markets"])
    assert "checklist" not in str(public) and "mi-phone" not in str(public)
    assert "runs" not in api.get("/ops/requests/" + first, "客服")


def test_file_metadata_removed_and_declarations_compared(api):
    icon = Image.open(io.BytesIO(FILES["icon"][1]))
    exif = Image.Exif()
    exif[270] = "LOCAL-SOURCE-ONLY"
    buf = io.BytesIO()
    icon.save(buf, format="PNG", exif=exif)
    manifest = {
        "package": APP["package"],
        "version": APP["version"],
        "permissions": ["CAMERA"],
        "sdks": [],
    }
    files = {
        **FILES,
        "icon": ("图标.png", buf.getvalue()),
        "manifest": ("信息.json", pack(manifest).encode()),
    }
    rid = prepare(api, files=files)
    proof = detail(api, rid)["runs"][0]["evidence"]
    assert proof["comparison"]["verified"] is True
    api.release(rid)
    result = api.get("/me/requests/" + rid)["results"][0]
    payload = api.get("/me/results/" + result["id"] + "/download", binary=True)
    with ZipFile(io.BytesIO(payload)) as z:
        png = z.read(MI + "/图标.png")
        assert sha(png) == proof["checklist"]["icon"]
        assert not Image.open(io.BytesIO(png)).getexif()
        assert b"LOCAL-SOURCE-ONLY" not in png


@pytest.mark.parametrize("defect", ["extra", "wrong-version", "icon", "swap", "missing"])
def test_changed_material_stops_entire_release(api, defect):
    rid = prepare(api, dual=True)

    def change(parts):
        path = MI + "/截图/"
        if defect == "extra":
            parts["其他资料.txt"] = b"unrelated"
        if defect == "wrong-version":
            key = MI + "/填报信息.json"
            parts[key] = pack({**json.loads(parts[key]), "version": "V8.0"}).encode()
        if defect == "icon":
            parts[MI + "/图标.png"] = parts[path + "01.png"]
        if defect == "swap":
            a, b = path + "01.png", path + "02.png"
            parts[a], parts[b] = parts[b], parts[a]
        if defect == "missing":
            parts.pop(path + "03.png")

    replace_candidate(api, rid, change)
    assert "核对" in api.release(rid, status=409)["detail"]
    assert "results" not in api.get("/me/requests/" + rid)
    with api.db.tx(False) as t:
        assert not t.one("SELECT id FROM results WHERE request_id=? AND status='active'", rid)
        assert not t.one("SELECT id FROM blobs WHERE request_id=? AND area='final'", rid)


def test_receipt_requires_current_pack_and_cannot_be_rewritten(api):
    rid = prepare(api, agency=True)
    replace_candidate(api, rid, lambda p: p.pop(MI + "/图标.png"))
    api.post(f"/ops/requests/{rid}/markets", RECEIPT, "复核", 409)
    assert detail(api, rid)["markets"][0]["receipt"] is None
    other = prepare(api, agency=True)
    api.post(f"/ops/requests/{other}/markets", RECEIPT, "复核")

    def change(parts):
        name = MI + "/审核记录.json"
        parts[name] = pack({**json.loads(parts[name]), "演练回执": "DEMO-other"}).encode()

    replace_candidate(api, other, change)
    api.release(other, status=409)
    assert "results" not in api.get("/me/requests/" + other)


@pytest.mark.parametrize("broken", ["", "screens", "icon", "missing-record"])
def test_historical_packages_check_screens_and_fields_before_release(api, broken, monkeypatch):
    # Exercise the actual previous input format, even when today's API enforces 4+ images.
    legacy = {"width": 1080, "height": 1920, "icon": 512, "count": 3, "version": "mi-demo-1"}
    with monkeypatch.context() as patch:
        patch.setattr("services.api.requests.reference_snapshot", lambda *args: None)
        patch.setattr("services.production.market.submission_rules", lambda *args: {MI: legacy})
        rid = prepare(api, files={k: v for k, v in FILES.items() if k != "screen4"})
    assert detail(api, rid)["runs"][0]["evidence"]["rule"] == legacy
    with api.db.tx() as t:
        run = t.one("SELECT id,evidence,versions FROM runs WHERE request_id=?", rid)
        proof = json.loads(reveal(t.cfg, run["id"], run["evidence"]))
        proof.pop("checklist")
        if broken != "missing-record":
            versions = {**json.loads(run["versions"]), "tool": "local-1", "rule": "demo-1"}
            t.execute("UPDATE runs SET versions=? WHERE id=?", (pack(versions), run["id"]))
        t.execute(
            "UPDATE runs SET evidence=? WHERE id=?",
            (protect_json(t.cfg, run["id"], proof), run["id"]),
        )
    if broken == "icon":
        alternate = io.BytesIO()
        Image.new("RGB", (512, 512), "orange").save(alternate, "PNG")
        replace_candidate(api, rid, lambda p: p.update({MI + "/图标.png": alternate.getvalue()}))
    if broken == "screens":
        replace_candidate(api, rid, lambda p: p.update({MI + "/截图/01.png": p[MI + "/截图/02.png"]}))
    api.release(rid, status=409 if broken else 200)


def test_packaging_failure_only_stops_the_affected_market(api, monkeypatch):
    from services.production import market

    def incomplete(parts):
        parts.pop(MI + "/截图/03.png", None)
        return archive(parts)

    with monkeypatch.context() as scoped:
        scoped.setattr(market, "archive", incomplete)
        rid = prepare(api, dual=True)
    before = detail(api, rid)
    assert before["state"] == "exception"
    assert [c["channel"] for c in before["candidates"]] == [HW]
    assert any(t["owner"] == "reviewer" and MI in t["kind"] for t in before["tickets"])
    assert not api.get("/me/requests/" + rid).get("results")
    api.post(f"/ops/requests/{rid}/retry", {**WHY, "channel": MI}, "复核")
    api.run()
    after = detail(api, rid)
    assert next(c for c in after["candidates"] if c["channel"] == HW) == before["candidates"][0]
    api.release(rid)
    assert len(api.get("/me/requests/" + rid)["results"]) == 2
