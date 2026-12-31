import io
import json
from zipfile import ZipFile

from PIL import Image
from test_intake import picture

from services.production.types import Review
from services.workflows import engine

APP = {
    "title": "青竹应用",
    "version": "V3.1",
    "package": "cn.example.qingzhu",
    "description": "查看项目进度与待办任务，按团队统计完成情况并跟踪近期日程。",
    "changes": "新增项目看板",
    "path": "打开首页，选择项目",
    "permissions": "CAMERA 扫码",
    "sdks": "无",
    "consent": True,
}
FILES = {
    "icon": ("图标.png", picture("blue", (512, 512))),
    **{
        f"screen{n}": (f"{n}.png", picture(c, (720, 1280)))
        for n, c in enumerate(["green", "red", "navy", "gold"], 1)
    },
}


def test_only_failed_channel_retries(api, monkeypatch):
    rid = api.submit(api.order("app")["code"], APP, FILES)
    origin = engine.build

    def partial(job):
        if job.channel == "小米演练":
            raise Review("市场演练规则不满足")
        return origin(job)

    monkeypatch.setattr(engine, "build", partial)
    api.run()
    op = "/ops/requests/" + rid
    assert api.get(op, "复核")["state"] == "exception"
    assert "results" not in api.get("/me/requests/" + rid)
    api.release(rid, status=409)
    monkeypatch.setattr(engine, "build", origin)
    api.post(op + "/retry", {"channel": "小米演练", "reason": "按市场重跑"}, "复核")
    api.run()
    review = api.get(op, "复核")
    assert len(review["runs"]) == 3 and sum(r["channel"] == "华为演练" for r in review["runs"]) == 1
    api.release(rid)
    item = api.get("/me/requests/" + rid)
    assert len(item["results"]) == 2 and all(r["state"] != "已上线" for r in item["markets"])
    for res in item["results"]:
        data = api.get("/me/results/" + res["id"] + "/download", binary=True)
        with ZipFile(io.BytesIO(data)) as z:
            assert len(z.namelist()) == 6
            screenshot = next(n for n in z.namelist() if n.endswith("01.png"))
            assert Image.open(io.BytesIO(z.read(screenshot))).size == (
                (1080, 1920) if "小米" in res["name"] else (450, 800)
            )


def test_permission_conflict_and_purchased_channel(api):
    manifest = {
        "package": "cn.example.qingzhu",
        "version": "V3.1",
        "permissions": ["LOCATION"],
        "sdks": [],
    }
    rid = api.submit(
        api.order("app", markets=["华为演练"])["code"],
        APP,
        {**FILES, "manifest": ("包信息.json", json.dumps(manifest).encode())},
    )
    api.run()
    assert api.get("/ops/requests/" + rid, "复核")["state"] == "exception"
    assert [m["channel"] for m in api.get("/me/requests/" + rid)["markets"]] == ["华为演练"]
    api.post(
        "/ops/requests/" + rid + "/retry", {"channel": "小米演练", "reason": "越权核验"}, "复核", 422
    )


def test_agency_requires_evidence(api):
    rid = api.submit(
        api.order("app", agency=True, sku="APP-AGENCY", amount=49900, markets=["小米演练"])["code"],
        APP,
        FILES,
    )
    api.run()
    api.release(rid, status=409)
    body = {
        "channel": "小米演练",
        "status": "listed",
        "reason": "合成审核回执",
        "receipt": "DEMO-001",
        "link": "https://evil.invalid/",
    }
    api.post(f"/ops/requests/{rid}/markets", body, "复核", 422)
    api.post(
        f"/ops/requests/{rid}/markets", {**body, "link": "https://demo.invalid/market/test-1"}, "复核"
    )
    api.release(rid)
    assert api.get("/me/requests/" + rid)["markets"][0]["state"] == "已上线"


def test_agency_preserves_materials_with_market_decision(api):
    rid = api.submit(api.order("app", agency=True, sku="APP-AGENCY", amount=49900)["code"], APP, FILES)
    api.run()
    for index, channel in enumerate(["小米演练", "华为演练"]):
        body = {
            "channel": channel,
            "receipt": "DEMO-APP-" + str(index),
            "status": "rejected" if index else "approved",
            "reason": "核对演练市场回执",
        }
        api.post(f"/ops/requests/{rid}/markets", body, "复核")
        assert api.post(f"/ops/requests/{rid}/markets", body, "复核")["duplicate"]
    api.release(rid)
    results = api.get("/me/requests/" + rid)["results"]
    assert len(results) == 2
    for item in results:
        channel = item["name"][:4]
        assert item["name"].endswith(".zip")
        data = api.get("/me/results/" + item["id"] + "/download", binary=True)
        with ZipFile(io.BytesIO(data)) as z:
            assert len(z.namelist()) == 7
            assert all(n.startswith(channel + "/") for n in z.namelist())
            decision = json.loads(z.read(channel + "/审核记录.json"))
            assert decision["渠道"] == channel and not decision["真实上线"]
            assert json.loads(z.read(channel + "/填报信息.json"))["status"] == decision["审核结论"]
            assert sum("/截图/" in n for n in z.namelist()) == 4


def test_blank_images_and_empty_manifest_enforce_review(api):
    blank = io.BytesIO()
    Image.new("RGB", (720, 1280), "white").save(blank, "PNG")
    rid = api.submit(
        api.order("app")["code"], APP, {**FILES, "screen2": ("空白图.png", blank.getvalue())}
    )
    other = api.submit(api.order("app")["code"], APP, {**FILES, "manifest": ("空清单.json", b"{}")})
    api.run()
    row = api.get("/me/requests/" + rid)
    assert row["task"]["slot"] == "screen2" and not row.get("results")
    assert api.get("/ops/requests/" + other, "复核")["state"] == "exception"
    for key in (rid, other):
        api.release(key, status=409)
