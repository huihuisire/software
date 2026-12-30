"""Read-only collation of supplied files. No generation or external submission."""

import io
import re
from pathlib import PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document

from services.db import pack, sha
from services.production.types import Job, Missing, Output, Product, Review
from services.security import sensitive
from services.storage import IMAGE, extension, members


def paginate(lines, per_page):
    """演练版普通交存。仅选择已有行，不补行、不改写。"""
    if per_page < 1 or not lines:
        raise Review("缺少可分页内容")
    total = (len(lines) + per_page - 1) // per_page
    indexes = range(total) if total <= 60 else [*range(30), *range(total - 30, total)]
    return [
        {
            "page": i + 1,
            "from": i * per_page + 1,
            "to": min((i + 1) * per_page, len(lines)),
            "text": "\n".join(lines[i * per_page : (i + 1) * per_page]),
        }
        for i in indexes
    ]


def match(text, fields, required=()):
    names = {
        "名称": "title",
        "软件全称": "title",
        "标题": "title",
        "版本": "version",
        "权利人": "owner",
        "作者": "author",
        "署名": "author",
    }
    found = set()
    for label, value in re.findall(
        r"(?m)^\s*(名称|软件全称|标题|版本|权利人|作者|署名)\s*[:：]([^\r\n]*)", text
    ):
        key = names[label]
        found.add(key)
        if key in fields and value.strip() != fields[key]:
            raise Review(label + "与本单不符，需核对原件")
    if sensitive(text) or re.search("涉密|内部机密|绝密", text):
        raise Review("存在敏感信息或保密标识，请核实交存方式")
    if set(required) - found:
        raise Review("原件缺少关键字段，无法核对归属，请人工确认")
    return found


def check_rights(job):
    fields = job.fields
    if fields["ai"] != "未使用" or fields["truthful"] != "可以":
        raise Review("需人工核实实际开发、AI 参与和签署条件")
    if fields.get("origin", "ok").strip() == "":
        raise Review("缺少改编原作来源")
    if fields.get("creation", "独创") != "独创" and not job.files.get("agreement"):
        raise Missing("agreement")
    for key in ("agreement", "rights", "draft"):
        if key in job.files and extension(job.names[key]) == "txt":
            match(job.files[key].decode("utf-8-sig"), fields, ("owner",) if key == "rights" else ())
        elif key in job.files and key in ("rights", "agreement"):
            raise Review("非文本权属文件，请人工核对原件与授权")


def software(job, archive):
    raw = job.files["program"]
    source = (
        list(members(raw)) if extension(job.names["program"]) == "zip" else [(job.names["program"], raw)]
    )
    lines = []
    mapping = []
    labels = set()
    for name, content in sorted(source, key=lambda x: x[0].casefold()):
        if extension(name) in IMAGE:
            raise Review("程序包含非文本文件，请核对文件范围")
        text = content.decode("utf-8-sig")
        labels.update(match(text, job.fields))
        begin = len(lines) + 1
        lines.extend(text.splitlines())
        mapping.append({"file": name, "digest": sha(content), "from": begin, "to": len(lines)})
    if not {"title", "version"} <= labels:
        raise Review("程序缺少名称或版本，请核对原件")
    document = job.files["document"]
    if extension(job.names["document"]) == "docx":
        doc = Document(io.BytesIO(document))
        if doc.core_properties.author == "页舟":
            raise Review("不能使用平台生成的说明书进行登记")
        if doc.tables or doc.inline_shapes:
            raise Review("原始文档含图表，需人工按原始分页核对")
        text = "\n".join(p.text for p in doc.paragraphs)
    else:
        text = document.decode("utf-8-sig")
    match(text, job.fields, ("title", "version", "owner"))
    result = {"sourceIndex": mapping}
    for key, content, per_page in (("程序", lines, 50), ("文档", text.splitlines(), 30)):
        pages = paginate(content, per_page)
        result[key] = [{k: v for k, v in p.items() if k != "text"} for p in pages]
        for page in pages:
            archive.writestr(f"{key}/{page['page']:04d}.txt", page["text"])
    return result


def works(job, archive):
    f = job.fields
    typ = f["category"]
    count = int(f["count"])
    data = job.files["original"]
    ext = extension(job.names["original"])
    inventory = []
    if typ == "美术":
        originals = list(members(data)) if ext == "zip" else [(job.names["original"], data)]
        if len(originals) != count:
            raise Review("图集数量不符或缺页")
        pages = []
        for filename, image in originals:
            if extension(filename) not in IMAGE:
                raise Review("图集仅支持静态原图")
            stem = PurePosixPath(filename).stem
            found = re.fullmatch(r"(\d+)[-_](.+)", stem)
            if not found:
                raise Review("请按序号与作者署名核对图集")
            if found[2] != f["author"]:
                raise Review("图集署名冲突")
            index = int(found[1])
            pages.append((index, filename, image))
        if sorted(p[0] for p in pages) != list(range(1, count + 1)):
            raise Review("图集缺页或重复编号")
        for n, name, image in sorted(pages):
            archive.writestr(f"原图/{n:03d}.{extension(name)}", image)
            inventory.append({"page": n, "name": name, "digest": sha(image)})
        if len({r["digest"] for r in inventory}) != count:
            raise Review("图集存在重复原图")
    else:
        if ext != "txt":
            raise Review("章节或场次须使用可核对的文本原件")
        text = data.decode("utf-8-sig")
        match(text, f, ("title", "version", "author"))
        unit = "章" if typ == "小说" else "场"
        headers = list(re.finditer(r"(?m)^第\s*(\d+)\s*" + unit + r"[^\n]*", text))
        if [int(h[1]) for h in headers] != list(range(1, count + 1)):
            raise Review("章节或场次缺失、重复或顺序有误")
        for i, h in enumerate(headers):
            part = text[h.end() : headers[i + 1].start() if i + 1 < len(headers) else len(text)]
            if not part.strip():
                raise Review("章节或场次正文缺失")
            inventory.append(
                {"name": h[0], "characters": len(re.sub(r"\s", "", part)), "digest": sha(part.encode())}
            )
        archive.writestr("原作.txt", data)
    return {"category": typ, "inventory": inventory}


def produce(job: Job):
    check_rights(job)
    index = {
        "rule": job.policy["rule"]["id"],
        "source": "委托人提供，办理前复核原件与授权",
        "digests": {k: sha(v) for k, v in job.files.items()},
        "checks": [
            "程序与文档字段" if job.service == "software" else "页序与署名",
            "原件摘要",
            "授权范围",
        ],
    }
    dest = io.BytesIO()
    with ZipFile(dest, "w", ZIP_DEFLATED) as archive:
        index.update((software if job.service == "software" else works)(job, archive))
        archive.writestr("对照索引.json", pack(index))
    return Product([], index, [Output("内部登记核对.zip", "collation", dest.getvalue())], steps=5)
