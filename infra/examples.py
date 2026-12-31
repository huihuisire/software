"""Verify the same files that operators receive, via a fresh local HTTP service."""

import json
import os
from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZipFile

from infra.android_check import EXPECTED as MARKET_SIZES
from infra.android_check import check_pixels
from infra.browser_case import Portal
from infra.ops import source_id
from infra.verify import isolated, save
from services.config import ROOT
from services.db import now, pack, sha

SAMPLES = ROOT / "docs/演练样本"
WHY = {"reason": "核对配套演练样本"}
EXPECTED = {
    "01-manual": ("manual", ["docx", "pdf"]),
    "02-software": ("software", ["certificate"]),
    "03-art": ("works", ["certificate"]),
    "04-novel": ("works", ["guide"]),
    "05-script": ("works", ["certificate"]),
    "06-docs": ("acceptance", ["zip"]),
    "07-markets": ("app", ["market", "market"]),
    "08-agency": ("app", ["market", "market"]),
    "09-tasks": ("pilot", ["zip"]),
    "10-stock": ("pilot", ["zip"]),
    "11-leads": ("pilot", ["zip"]),
}


def read_file(folder, name):
    path = folder / name
    if path.parent != folder or path.resolve() != path or not path.is_file():
        raise ValueError("演练附件路径不正确")
    return path.read_bytes()


def samples():
    orders = json.loads(read_file(SAMPLES, "orders.json"))
    cases = json.loads(read_file(SAMPLES, "cases.json"))
    assert len(orders) == len(cases) == len(EXPECTED)
    for n, (folder, case, order) in enumerate(zip(EXPECTED, cases, orders, strict=True), 1):
        assert case["folder"] == folder and case["service"] == EXPECTED[folder][0]
        assert order["child"] == f"SAMPLE-{n:02}" and order["buyer"] == "甲" and order["test"] is True
        assert json.loads(read_file(SAMPLES / folder, "order.json")) == [order]
        if case["service"] == "app":
            files = case["uploads"]
            package = json.loads(read_file(SAMPLES / folder, files["manifest"]))
            assert package["digests"] == [
                sha(read_file(SAMPLES / folder, files[f"screen{i}"])) for i in range(1, 5)
            ]
            assert len(set(package["digests"])) == 4
            for key in ("version", "package"):
                assert package[key] == case["fields"][key]
        if case["service"] == "acceptance":
            for name in ("contract.txt", "facts.json"):
                assert read_file(SAMPLES / folder, name) == read_file(
                    ROOT / "apps/public/examples", name
                )
    return orders, cases


def case_events(portal, rid, fields):
    for action in ("submitted", "accepted", "issued"):
        payload = {
            "kind": action,
            "request": rid,
            "caseNo": "DEMO-" + rid[-10:],
            "channel": "演练受理处",
            "demo": True,
            **{k: fields[k] for k in ("title", "owner", "version")},
        }
        body = {
            **WHY,
            "kind": action,
            "channel": payload["channel"],
            "case_no": payload["caseNo"],
            "event": "evt-" + rid + "-" + action,
            "at": now(),
            "verified": True,
            "original": pack(payload),
        }
        result = portal.call(f"ops/requests/{rid}/receipts", body, "复核")
        assert result["status"] == "confirmed" and all(result["matches"].values())


def inspect_output(rid, kind, content, agency, directory):
    if kind == "guide":
        info = json.loads(content)
        assert "演练" in info["instructions"] and info["caseNo"] == "DEMO-" + rid[-10:]
    elif kind == "certificate":
        info = json.loads(content)
        assert info["request"] == rid and info["demo"] and info["kind"] == "issued"
    elif kind == "pdf":
        assert content.startswith(b"%PDF-")
    else:
        with ZipFile(BytesIO(content)) as archive:
            assert archive.testzip() is None
            names = archive.namelist()
            if kind == "docx":
                assert "word/document.xml" in names
            elif kind == "market":
                assert len(names) == (7 if agency else 6)
                assert sum(n.endswith("/审核记录.json") for n in names) == int(agency)
                market = names[0].split("/")[0]
                width, height, icon = MARKET_SIZES[market]
                form = json.loads(archive.read(market + "/填报信息.json"))
                assert form["market"] == market and form["screenshots"] == 4 and form["title"] == "青竹"
                check_pixels(
                    archive.read(market + "/图标.png"),
                    read_file(SAMPLES / directory, "图标.png"),
                    (icon, icon),
                    icon,
                )
                for pos in range(1, 5):
                    check_pixels(
                        archive.read(f"{market}/截图/{pos:02}.png"),
                        read_file(SAMPLES / directory, f"界面{pos}.png"),
                        (width, height),
                        height // 2,
                    )
            elif directory == "06-docs":
                assert sum(n.endswith(".docx") for n in names) == 8
            else:
                assert set(names) == {
                    "README.md",
                    "server.py",
                    "app.js",
                    "index.html",
                    "style.css",
                    "config.json",
                    "LICENSES.txt",
                }


def rehearse(portal, case, order, reply):
    folder = case["folder"]
    service, kinds = EXPECTED[folder]
    role = "试点" if service == "pilot" else "复核"
    registration = service in ("software", "works")
    agency = folder == "08-agency"
    echo = portal.call("ops/orders/import", {**WHY, "orders": [order]}, "财务")[0]
    assert echo["duplicate"] and not echo["items"]
    code = {"code": reply["items"][0]["code"]}
    portal.call("claims", code, "乙", status=403)
    rid = portal.call("claims", code, "甲")["id"]
    own = "me/requests/" + rid
    path = "ops/requests/" + rid
    portal.call(own, account="乙", status=404)
    fields = case["fields"]
    version = portal.call(f"requests/{rid}/draft", {"revision": 0, "fields": fields}, "甲")["revision"]
    for key, name in case["uploads"].items():
        version = portal.upload(rid, key, (name, read_file(SAMPLES / folder, name)), version)
    portal.call(f"requests/{rid}/submit", {"revision": version}, "甲")
    detail = portal.wait(rid)
    assert detail["service"] == service
    assert detail["state"] == ("case" if registration else "market_review" if agency else "review")
    assert "results" not in portal.call(own, account="甲")
    if registration:
        case_events(portal, rid, fields)
    if agency:
        for channel, suffix, status in [("小米演练", "mi", "approved"), ("华为演练", "hw", "rejected")]:
            body = {**WHY, "channel": channel, "receipt": "DEMO-sample-" + suffix, "status": status}
            portal.call(path + "/markets", body, role)
    detail = portal.call(path, account=role)
    assert detail["state"] == "review"
    prior = {r["id"]: r["digest"] for r in detail["candidates"]}
    assert sorted(item["kind"] for item in detail["candidates"]) == kinds
    portal.call(path + "/release", {**WHY, "expected": detail["reviewToken"]}, role)
    active = portal.call(own, account="甲")
    assert active["stage"] == ("issued" if registration else "ready")
    assert set(prior) == {item["id"] for item in active["results"]}
    files = []
    for item in active["results"]:
        kind = item["kind"]
        get = "me/results/" + item["id"] + ("/guide" if kind == "guide" else "/download")
        portal.call(get, account="乙", status=404)
        content = portal.call(get, account="甲", binary=True)
        if kind != "guide":
            assert sha(content) == prior[item["id"]]
        inspect_output(rid, kind, content, agency, folder)
        files.append(
            {"name": item["name"], "kind": kind, "sha256": sha(content), "otherAccountHttp": 404}
        )
    print(folder, active["stage"], len(files), flush=True)
    return {
        "id": order["child"],
        "directory": folder,
        "request": rid,
        "stage": active["stage"],
        "duplicateSuppressed": True,
        "outputs": files,
    }


def run():
    orders, cases = samples()
    proof = {
        "source": source_id(),
        "started": datetime.now(UTC).isoformat(),
        "scope": "本机合成订单，HTTP 核单、重复导入、核销、附件、生产、演练回执、审批与本人领取",
        "external": False,
        "isolation": os.getenv("YEZHOU_ISOLATION", "builtin"),
    }
    with isolated() as (url, _):
        portal = Portal(url)
        with portal.http:
            result = portal.call("ops/orders/import", {**WHY, "orders": orders}, "财务")
            assert all(len(r["items"]) == 1 for r in result)
            proof["cases"] = [
                rehearse(portal, case, order, reply)
                for case, order, reply in zip(cases, orders, result, strict=True)
            ]
            check = portal.call("ops/reconcile", WHY, "财务")
            assert check["mismatches"] == 0 and check["orders"] == len(EXPECTED)
            assert all(row["collected"] == 1 for row in check["records"])
            proof["mismatches"] = check["mismatches"]
    assert source_id() == proof["source"]
    print(save("examples.json", proof))


if __name__ == "__main__":
    run()
