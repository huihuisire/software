"""Deterministic, per-market app packs. Never infers runtime data practices."""

import io
import zipfile
import zlib

from PIL import Image, ImageOps, ImageStat

from services.db import pack, sha
from services.production.types import Missing, Output, Product, Review
from services.security import check, sensitive
from services.storage import evidence_json, image_from


def declared(text):
    return {line.strip().split()[0] for line in text.splitlines() if line.strip() not in ("", "无")}


def submission_rules(fields, manifest, channels, rules):
    """Select a common, contiguous set of screenshots and freeze the actual count."""
    screens = {name for name in manifest if name.startswith("screen")}
    count = len(screens)
    check(screens == {f"screen{i}" for i in range(1, count + 1)}, "竖屏截图请按序上传，不能跳号")
    for name in channels:
        rule = rules[name]
        check(
            rule["minCount"] <= count <= rule["maxCount"],
            f"{name}需要 {rule['minCount']} 至 {rule['maxCount']} 张不同的竖屏截图",
        )
    if all(isinstance(manifest[k], dict) and "digest" in manifest[k] for k in screens):
        check(len({manifest[k]["digest"] for k in screens}) == count, "竖屏截图存在重复，请选择不同画面")
    if "小米演练" in channels or "小米" in channels:
        check(len(fields["description"].strip()) >= 20, "小米手机应用介绍至少需要 20 个字符")
        check(
            sum(1 if c.isascii() else 2 for c in fields["title"]) <= 30,
            "小米应用名称超出 30 个英文字符的显示长度，请核对登记名称",
        )
        check(
            len(fields["description"].strip()) <= 34 or fields.get("brief", "").strip(),
            "请另填一句话简介，最多 34 个字符",
        )
    return {name: {**rules[name], "count": count} for name in channels}


def check_size(data, rule, *, icon=False):
    limit = rule.get("maxIconBytes" if icon else "maxImageBytes")
    if limit and len(data) > limit:
        raise Review("图标或截图超过本市场文件大小限制，请核对原图")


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
    # Do not carry EXIF or other original metadata into a deliverable.
    image.info.clear()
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


STATES = {"approved": "审核通过", "listed": "已上线", "rejected": "审核未通过"}
PREPARED = "仅整理材料，未提交市场"


def form(fields, channel, rule, status=PREPARED):
    body = {
        k: fields[k]
        for k in ("title", "version", "package", "description", "changes", "path", "permissions", "sdks")
    }
    body.update(market=channel, short=fields["description"][:30], rule=rule["version"], status=status)
    if "minCount" in rule:
        description = fields["description"].strip()
        body["short"] = fields.get("brief", "").strip() or (
            description if len(description) <= 34 else ""
        )
        body["screenshots"] = rule["count"]
        body["format"] = "PNG"
        body["review"] = "提交前核对安装包、开发者资质、隐私政策及必要的测试条件"
    return pack(body).encode()


def decision(channel, state, receipt, link):
    return {
        "渠道": channel,
        "演练回执": receipt,
        "审核结论": STATES[state],
        "演练链接": link,
        "真实上线": False,
    }


def verify_package(data, fields, channel, rule, proof, report=None, *, original_icon=None):
    """Read back only an internally produced package, with a fixed set of members."""
    prefix = channel + "/"
    icon = prefix + "图标.png"
    images = [prefix + f"截图/{i:02}.png" for i in range(1, rule["count"] + 1)]
    expected = {icon, prefix + "填报信息.json", *images}
    if report is not None:
        expected.add(prefix + "审核记录.json")
    if proof.get("channel") != channel or proof.get("rule") != rule:
        raise Review("材料与本次市场规则不一致")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            entries = bundle.infolist()
            if (
                len(entries) != len(expected)
                or set(bundle.namelist()) != expected
                or sum(i.file_size for i in entries) > 40 * 1024 * 1024
                or bundle.comment
                or any(i.comment or i.extra or i.flag_bits & 1 for i in entries)
            ):
                raise Review("材料包目录或文件数量不符")
            parts = {i.filename: bundle.read(i) for i in entries}
        status = report["审核结论"] if report is not None else PREPARED
        if parts[prefix + "填报信息.json"] != form(fields, channel, rule, status):
            raise Review("填报信息与锁定版本不一致")
        if report is not None and parts[prefix + "审核记录.json"] != pack(report).encode():
            raise Review("材料包与市场回执不一致")
        screens = [sha(parts[name]) for name in images]
        if screens != proof.get("screens") or len(set(screens)) != len(images):
            raise Review("材料包截图缺失、重复或顺序不符")
        # Historic runs recorded the ordered screenshots and rule, but no icon or ZIP digest.
        if "checklist" in proof:
            stamp = proof["checklist"]
            if (
                stamp["icon"] != sha(parts[icon])
                or stamp["members"] != len(images) + 2
                or (report is None and stamp["package"] != sha(data))
            ):
                raise Review("材料包与生成记录不一致")
        else:
            if original_icon is None:
                raise Review("缺少本次文件核对记录")
            image = image_from(original_icon).resize((rule["icon"],) * 2, Image.Resampling.LANCZOS)
            if image.tobytes() != image_from(parts[icon]).tobytes():
                raise Review("历史材料图标与锁定原件不一致")
        for name in [icon, *images]:
            check_size(parts[name], rule, icon=name == icon)
            size = (rule["icon"],) * 2 if name == icon else (rule["width"], rule["height"])
            with Image.open(io.BytesIO(parts[name]), formats=["PNG"]) as image:
                if (
                    image.size != size
                    or image.mode != "RGB"
                    or image.n_frames != 1
                    or "exif" in image.info
                ):
                    raise Review("材料包内的图像规格或附加信息不符")
                image.verify()
        return parts
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        SyntaxError,
        RuntimeError,
        zipfile.BadZipFile,
        zlib.error,
        Image.DecompressionBombError,
    ) as exc:
        raise Review("材料包无法读取，请重新生成并核对") from exc


def produce(job):
    fields, rule = job.fields, job.market_rule
    manifest = evidence_json(job.files["manifest"]) if "manifest" in job.files else None
    audit = inspect(fields, manifest)
    if any(
        sensitive(fields.get(k, ""))
        for k in ("title", "brief", "description", "changes", "path", "permissions", "sdks")
    ):
        raise Review("市场文字中含敏感信息")
    icon = image_from(job.files["icon"])
    if icon.width != icon.height or icon.width < 128:
        raise Missing("icon")
    parts = {"图标.png": png(icon.resize((rule["icon"],) * 2, Image.Resampling.LANCZOS))}
    check_size(parts["图标.png"], rule, icon=True)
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
        check_size(payload, rule)
        if image_from(payload).size != (rule["width"], rule["height"]):
            raise Review("输出画幅异常")
        parts[f"截图/{i:02}.png"] = payload
        images.append(sha(payload))
    if manifest is not None and "digests" in manifest and "minCount" in rule:
        originals = [sha(job.files[f"screen{i}"]) for i in range(1, rule["count"] + 1)]
        if manifest["digests"] != originals:
            raise Review("采集记录与原始截图内容或顺序不符")
        audit["captureMatched"] = True
    if len(set(images)) != len(images):
        raise Review("市场截图存在重复画面")
    parts["填报信息.json"] = form(fields, job.channel, rule)
    data = archive({job.channel + "/" + k: v for k, v in parts.items()})
    proof = {
        "channel": job.channel,
        "rule": rule,
        "screens": images,
        "comparison": audit,
        "checklist": {"members": len(parts), "icon": sha(parts["图标.png"]), "package": sha(data)},
        "checks": [
            "截图数量、非空与重复画面",
            "PNG 画幅",
            "包名版本",
            "权限和 SDK 声明",
            "逐文件回读核对",
        ],
    }
    verify_package(data, fields, job.channel, rule, proof)
    return Product(
        [Output(job.channel + "上架材料.zip", "market", data)],
        proof,
        steps=6,
    )
