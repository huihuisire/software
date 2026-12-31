"""Optional, local-only A14 rehearsal with a native fixture and two synthetic market packages."""

import argparse
import io
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

from infra.android_device import ICON, PATHS, RESOLUTION, capture, require
from infra.browser_case import Portal
from infra.ops import source_id
from infra.samples import market
from infra.verify import OUT, isolated, save
from infra.visual import grid
from services.db import pack, sha

EXPECTED = {"小米演练": (1080, 1920, 512), "华为演练": (450, 800, 216)}


def check_pixels(png, source, size, width):
    # Independently check the original pixels, including the two side margins for 9:16.
    with Image.open(io.BytesIO(source), formats=["PNG"]) as original:
        content = original.convert("RGB").resize((width, size[1]), Image.Resampling.LANCZOS)
    expected = Image.new("RGB", size, "#f6f7fb")
    expected.paste(content, ((size[0] - width) // 2, 0))
    with Image.open(io.BytesIO(png), formats=["PNG"]) as output:
        require(output.size == size and output.mode == "RGB", "交付图片规格不符")
        require(expected.tobytes() == output.tobytes(), "交付图片与原始采集的内容或顺序不符")


def inspect_delivery(payload, manifest, images, observed):
    with ZipFile(io.BytesIO(payload)) as bundle:
        names = bundle.namelist()
        require(len(names) == 6, "交付数量不符")
        channel = names[0].split("/")[0]
        require(channel in EXPECTED and channel not in observed, "市场不符或重复")
        width, height, icon = EXPECTED[channel]
        prefix = channel + "/"
        form = json.loads(bundle.read(prefix + "填报信息.json"))
        require(
            form["market"] == channel
            and form["title"] == "青竹"
            and form["package"] == manifest["package"]
            and form["version"] == manifest["version"]
            and form["permissions"] == form["sdks"] == "无"
            and manifest["permissions"] == manifest["sdks"] == []
            and form["status"] == "仅整理材料，未提交市场",
            "交付内容与测试应用不匹配",
        )
        check_pixels(bundle.read(prefix + "图标.png"), ICON.read_bytes(), (icon, icon), icon)
        screens = []
        for number, original in enumerate(images, 1):
            data = bundle.read(prefix + f"截图/{number:02}.png")
            check_pixels(data, original, (width, height), height // 2)
            screens.append(sha(data))
        require(len(set(screens)) == 4, "四条路径截图不全")
        observed[channel] = {
            "sha256": sha(payload),
            "screens": screens,
            "width": width,
            "height": height,
            "icon": icon,
            "pixelsMatch": True,
        }


def exercise(url, manifest, images):
    fields, _ = market()
    fields.update(
        title="青竹",
        version=manifest["version"],
        package=manifest["package"],
        path="打开项目概览，依次切换我的任务、团队统计和近期日程。",
        changes="新增项目与团队视图",
    )
    manifest = {**manifest, "digests": [sha(image) for image in images]}
    files = {
        "icon": ("青竹.png", ICON.read_bytes()),
        "manifest": ("应用信息.json", pack(manifest).encode()),
        **{
            f"screen{i}": (label + ".png", data)
            for i, ((label, _), data) in enumerate(zip(PATHS, images, strict=True), 1)
        },
    }
    client = Portal(url)
    try:
        outputs = {}
        rid, draft = client.prepare("app", fields, files)
        client.call(f"requests/{rid}/submit", draft, "甲")
        row = client.wait(rid)
        require(
            row["state"] == "review"
            and len(row["runs"]) == 2
            and all(
                r["evidence"]["comparison"]["verified"] and r["evidence"]["comparison"]["captureMatched"]
                for r in row["runs"]
            ),
            "包信息清单未通过核对",
        )
        require("results" not in client.call("me/requests/" + rid, account="甲"), "放行前出现文件")
        client.call(
            f"ops/requests/{rid}/release",
            {"reason": "核对自有样例与两份演练包", "expected": row["reviewToken"]},
            "复核",
        )
        customer = client.call("me/requests/" + rid, account="甲")
        require(customer["stage"] == "ready" and len(customer["results"]) == 2, "整单未完成")
        for result in customer["results"]:
            path = "me/results/" + result["id"] + "/download"
            client.call(path, account="乙", status=404)
            inspect_delivery(client.call(path, account="甲", binary=True), manifest, images, outputs)
        require(set(outputs) == set(EXPECTED), "缺少一个市场的交付包")
        for run in row["runs"]:
            proof = run["evidence"]
            bundle = outputs[run["channel"]]
            require(
                proof["screens"] == bundle["screens"]
                and proof["checklist"]["package"] == bundle["sha256"],
                "实际领取与本次生成记录不一致",
            )
        denied = []
        for key, value, reason in (
            ("permissions", "CAMERA 扫码", "权限清单不一致"),
            ("sdks", "SampleKit 示例库", "SDK清单不一致"),
        ):
            other, draft = client.prepare("app", {**fields, key: value}, files)
            client.call(f"requests/{other}/submit", draft, "甲")
            bad = client.wait(other)
            require(
                bad["state"] == "exception"
                and not bad["candidates"]
                and len(bad["runs"]) == 2
                and all(reason in (run["error"] or "") for run in bad["runs"]),
                "声明冲突未阻止生成",
            )
            require("results" not in client.call("me/requests/" + other, account="甲"), "冲突单可领取")
            denied.append(reason)
        return {"markets": outputs, "otherAccountHttp": 404, "blocked": denied}
    finally:
        client.http.close()


def run(sdk):
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        raise SystemExit("请启用完整断言")
    source = source_id()
    start = time.monotonic()
    print("开始自有 Android 样例演练", source, flush=True)
    folder = OUT / "android"
    require(folder.resolve() == folder, "请使用独立的本机输出目录")
    if folder.exists():
        folder.rename(folder.with_name(f"android-{time.time_ns()}"))
    manifest, images, config = capture(sdk)
    with isolated() as (url, _):
        delivery = exercise(url, manifest, images)
    require(source_id() == source, "运行时源码发生了变化，请重验")
    folder.mkdir(exist_ok=True, parents=True)
    paths = []
    for i, data in enumerate(images, 1):
        file = folder / f"native-{i}.png"
        file.write_bytes(data)
        paths.append(file)
    grid(paths, folder / "overview.jpg", w=390, h=805, cols=4)
    print(
        save(
            "android/report.json",
            {
                "source": source,
                "external": False,
                "time": datetime.now(UTC).isoformat(),
                "scope": "仅本仓库自有 Android 样例和临时无窗口模拟器。应用未申请权限，仅使用系统 SDK。未接触真机、客户应用或真实市场。",
                "seconds": round(time.monotonic() - start, 3),
                "device": config,
                "airplaneMode": True,
                "resolution": RESOLUTION,
                "manifest": manifest,
                "coldStarts": 2,
                "repeatedScreensIdentical": True,
                "paths": [
                    {"tab": label, "expected": text, "sha256": sha(data)}
                    for (label, text), data in zip(PATHS, images, strict=True)
                ],
                **delivery,
            },
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sdk",
        type=Path,
        default=os.environ.get("ANDROID_HOME", str(Path.home() / "Library/Android/sdk")),
    )
    run(parser.parse_args().sdk)
