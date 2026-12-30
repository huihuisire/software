"""Deterministic, per-market app packs. Never infers runtime data practices."""

import io
import zipfile

from PIL import Image, ImageOps, ImageStat

from services.db import pack, sha
from services.production.types import Missing, Output, Product, Review
from services.security import sensitive
from services.storage import evidence_json, image_from


def declared(text):
    return {line.strip().split()[0] for line in text.splitlines() if line.strip() not in ("", "无")}


def inspect(fields, manifest=None):
    if manifest is None:
        return {"basis": "客户说明，未取得包信息", "verified": False}
    if not isinstance(manifest, dict) or any(
        manifest.get(k) != fields[k] for k in ("package", "version")
    ):
        raise Review("包名或版本与客户说明不一致")
    differences = []
    for key, label in (("permissions", "权限"), ("sdks", "SDK")):
        values = manifest.get(key)
        if not isinstance(values, list) or not all(isinstance(i, str) and i.strip() for i in values):
            raise Review("包信息格式不完整")
        difference = set(values) ^ declared(fields[key])
        if difference:
            differences.append(label + "清单不一致")
    if differences:
        raise Review("、".join(differences) + "，请核对用途，不能推断数据行为")
    return {"basis": "所附包信息与声明的标识核对一致，未经运行时验证", "verified": True}


def png(image):
    buff = io.BytesIO()
    image.save(buff, "PNG")
    return buff.getvalue()


def archive(parts):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for path, data in sorted(parts.items()):
            z.writestr(
                zipfile.ZipInfo(path, (2000, 1, 1, 0, 0, 0)), data, compress_type=zipfile.ZIP_DEFLATED
            )
    return stream.getvalue()


def produce(job):
    fields, rule = job.fields, job.market_rule
    manifest = evidence_json(job.files["manifest"]) if "manifest" in job.files else None
    audit = inspect(fields, manifest)
    if any(
        sensitive(fields[k]) for k in ("title", "description", "changes", "path", "permissions", "sdks")
    ):
        raise Review("市场文字中含敏感信息")
    icon = image_from(job.files["icon"])
    if icon.width != icon.height or icon.width < 128:
        raise Missing("icon")
    parts = {"图标.png": png(icon.resize((rule["icon"],) * 2, Image.Resampling.LANCZOS))}
    images = []
    for i in range(1, rule["count"] + 1):
        key = f"screen{i}"
        if key not in job.files:
            raise Missing(key)
        image = image_from(job.files[key])
        if image.height <= image.width or image.width < 320 or max(ImageStat.Stat(image).stddev) < 3:
            raise Missing(key)
        # Fit the complete screenshot, padding instead of clipping visible controls.
        output = ImageOps.pad(
            image, (rule["width"], rule["height"]), method=Image.Resampling.LANCZOS, color="#f6f7fb"
        )
        payload = png(output)
        if image_from(payload).size != (rule["width"], rule["height"]):
            raise Review("输出画幅异常")
        parts[f"截图/{i:02}.png"] = payload
        images.append(sha(payload))
    if len(set(images)) != len(images):
        raise Review("市场截图存在重复画面")
    body = {
        k: fields[k]
        for k in ("title", "version", "package", "description", "changes", "path", "permissions", "sdks")
    }
    body.update(
        market=job.channel,
        short=fields["description"][:30],
        rule=rule["version"],
        status="仅整理材料，未提交市场",
    )
    parts["填报信息.json"] = pack(body).encode()
    data = archive({job.channel + "/" + k: v for k, v in parts.items()})
    return Product(
        [Output(job.channel + "上架材料.zip", "market", data)],
        {
            "channel": job.channel,
            "rule": rule,
            "screens": images,
            "comparison": audit,
            "checks": ["截图数量、非空与重复画面", "PNG 画幅", "包名版本", "权限和 SDK 声明"],
        },
        steps=6,
    )
