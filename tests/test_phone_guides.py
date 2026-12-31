"""Public phone guide boundaries and release of a continuous set of screenshots."""

import io
import json
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from PIL import Image
from test_intake import picture
from test_market import APP, FILES
from test_market_review import HW, MI, detail, prepare

from services.catalog import MARKETS
from services.db import pack, sha
from services.production.market import check_size, submission_rules
from services.production.types import Review


def samples(count):
    files = {**FILES, "screen5": ("第五张.png", picture("purple", (720, 1280)))}
    return {key: value for key, value in files.items() if key == "icon" or int(key[-1]) <= count}


@pytest.mark.parametrize(("markets", "count"), [([HW], 3), ([MI], 4), ([MI, HW], 5)])
def test_real_phone_sizes_variable_screens_and_order(api, markets, count):
    fields = {**APP, "brief": "按团队跟踪计划", "description": APP["description"] * 2}
    files = samples(count)
    manifest = {
        "permissions": ["CAMERA"],
        "sdks": [],
        "package": APP["package"],
        "version": APP["version"],
        "digests": [sha(files["screen" + str(i)][1]) for i in range(1, count + 1)],
    }
    files["manifest"] = ("信息.json", pack(manifest).encode())
    rid = api.submit(api.order("app", markets=markets)["code"], fields, files)
    api.run()
    row = detail(api, rid)
    assert all(r["evidence"]["comparison"]["captureMatched"] for r in row["runs"])
    api.release(rid)
    outputs = api.get("/me/requests/" + rid)["results"]
    assert len(outputs) == len(markets)
    for item in outputs:
        data = api.get("/me/results/" + item["id"] + "/download", binary=True)
        with ZipFile(io.BytesIO(data)) as z:
            market = z.namelist()[0].split("/")[0]
            assert market in markets and len(z.namelist()) == count + 2
            prefix = market + "/"
            form = json.loads(z.read(prefix + "填报信息.json"))
            assert form["short"] == fields["brief"] and form["description"] == fields["description"]
            assert form["screenshots"] == count
            dims, icon, limit = (
                ((450, 800), 216, 2_000_000) if market == HW else ((1080, 1920), 512, 5_000_000)
            )
            assert Image.open(io.BytesIO(z.read(prefix + "图标.png"))).size == (icon, icon)
            for i in range(1, count + 1):
                screen = z.read(prefix + f"截图/{i:02}.png")
                image = Image.open(io.BytesIO(screen))
                assert image.format == "PNG" and image.size == dims and len(screen) <= limit


@pytest.mark.parametrize(
    ("markets", "count", "patch", "why"),
    [
        ([MI], 3, {}, "4 至 5"),
        ([MI, HW], 3, {}, "4 至 5"),
        ([MI], 4, {"description": "中" * 19}, "20 个字符"),
        ([MI], 5, {"description": "文" * 35}, "一句话简介"),
        ([MI], 4, {"title": "中" * 15 + "a"}, "30 个英文字符"),
        ([HW], 2, {}, "3 至 5"),
    ],
)
def test_guide_rejected_boundaries(markets, count, patch, why):
    with pytest.raises(HTTPException) as exc:
        submission_rules({**APP, **patch}, samples(count), markets, MARKETS)
    assert why in exc.value.detail and exc.value.status_code == 422


def test_short_intro_and_weighted_title_limits():
    for length in (20, 34):
        frozen = submission_rules(
            {**APP, "title": "中" * 14 + "AB", "description": "中" * length}, samples(4), [MI], MARKETS
        )
        assert frozen[MI]["count"] == 4


@pytest.mark.parametrize("case", ["skip", "repeat", "three"])
def test_bad_group_leaves_draft_and_no_processing(api, case):
    files = samples(3)
    markets = [HW]
    if case == "skip":
        files["screen5"] = samples(5)["screen5"]
    elif case == "repeat":
        files["screen3"] = files["screen2"]
    else:
        markets = [MI, HW]
    rid = api.post("/claims", {"code": api.order("app", markets=markets)["code"]})["id"]
    api.post(f"/requests/{rid}/draft", {"fields": APP})
    for key, pair in files.items():
        d = api.upload(rid, key, *pair)
    api.post(f"/requests/{rid}/submit", {"revision": d["revision"]}, status=422)
    assert api.get("/me/requests/" + rid)["stage"] == "draft"
    with api.db.tx(False) as t:
        for table in ("markets", "inputs", "runs"):
            assert not t.one(f"SELECT request_id FROM {table} WHERE request_id=?", rid)


def test_package_capture_hash_order_mismatch_stops_processing(api):
    manifest = {
        "package": APP["package"],
        "version": APP["version"],
        "permissions": ["CAMERA"],
        "sdks": [],
        "digests": [sha(FILES[f"screen{i}"][1]) for i in (1, 3, 2, 4)],
    }
    rid = prepare(api, files={**FILES, "manifest": ("信息.json", pack(manifest).encode())})
    row = detail(api, rid)
    assert row["state"] == "exception" and not row["candidates"]
    assert "顺序不符" in row["runs"][0]["error"]


@pytest.mark.parametrize(
    ("channel", "icon", "size"), [(MI, False, 5000000), (HW, False, 2000000), (HW, True, 2000000)]
)
def test_conservative_decimal_byte_boundary(channel, icon, size):
    check_size(b"x" * size, MARKETS[channel], icon=icon)
    with pytest.raises(Review, match="大小限制"):
        check_size(b"x" * (size + 1), MARKETS[channel], icon=icon)
