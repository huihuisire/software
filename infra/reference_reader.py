"""Rebuild the standalone offline reader from reviewed public assets only."""

import base64
import json
import re
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader

from infra.pdf_checks import checked_pdf
from services.db import sha

MIME = {
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".json": "application/json",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
SHEET = "交付前核对表.pdf"
INSERTION = "const blobs = {};"


def embedded(html, key):
    """The file reader and console must use the same data, without executing JS here."""
    tag = f'<script type="application/json" id="{key}">'
    if html.count(tag) != 1:
        raise ValueError("离线资料缺少唯一的数据块")
    body, end, _ = html.partition(tag)[2].partition("</script>")
    if not end:
        raise ValueError("离线资料数据块不完整")
    return json.loads(body)


def check_topics(folder, html, book, topics, sources):
    items = topics["items"]
    if (
        topics["edition"] != book["version"]
        or topics["checked"] != book["checked"]
        or topics["sectionsSha256"] != sha((folder / "sections.json").read_bytes())
        or not isinstance(items, dict)
        or items.keys() != sources.keys()
        or embedded(html, "catalog") != book
        or embedded(html, "topics") != topics
    ):
        raise ValueError("运营端与离线资料的依据或分段索引不一致")
    for key, row in sources.items():
        item = items[key]
        files = [
            f"DOCX（{doc['embeddedDrawings']} 个内嵌图形）"
            if doc["type"] == "docx"
            else f"PDF 验收单（{doc['pages']} 页）"
            for doc in row.get("attachments", [])
        ]
        if (
            not isinstance(item, dict)
            or item.keys() - {"labels", "files", "tip"}
            or item.get("labels") != list(row["sections"])
            or item.get("files", []) != files
            or ("tip" in item and (not isinstance(item["tip"], str) or not item["tip"].strip()))
        ):
            raise ValueError(f"{key} 段落或附件说明与出处不一致")


def check_printed_index(data, record, book, topics):
    """Match each page's visible words with the original links on that same page."""
    proof = record["checks"]["all"]
    if sha(data) != record["indexSha256"]:
        raise ValueError("规范索引 PDF 已变动")
    pages = PdfReader(BytesIO(data)).pages
    sources = book["sources"]
    order = record["sourceOrder"]
    if (
        len(pages) != proof["pages"]
        or len(order) != len(sources)
        or len(order) != proof["links"]
        or set(order) != sources.keys()
        or proof["sections"] != sum(len(item["labels"]) for item in topics["items"].values())
        or [len(p.get("/Annots", [])) for p in pages] != proof["linksPerPage"]
    ):
        raise ValueError("规范索引的页数、来源或段落数量不符")
    expected = []
    offset = 0
    for page in pages:
        words = []
        for link in page.get("/Annots", []):
            if offset >= len(order):
                raise ValueError("规范索引包含多余链接")
            key = order[offset]
            offset += 1
            entry, item = sources[key], topics["items"][key]
            action = link.get_object().get("/A")
            if not action or action.get("/S") != "/URI" or action.get("/URI") != entry["url"]:
                raise ValueError(f"{key} 规范索引链接与清单不一致")
            words.extend(
                [
                    entry["name"],
                    entry["date"] or "原页未标日期",
                    entry["type"],
                    entry["note"],
                    entry["url"],
                ]
            )
            words.extend(item["labels"])
            words.extend(item.get("files", []))
            if "tip" in item:
                words.append(item["tip"])
        if not words:
            raise ValueError("规范索引有无来源的页面")
        expected.append(words)
    if offset != len(order):
        raise ValueError("规范索引缺少链接")
    expected[-1].append(book["version"])
    try:
        with checked_pdf(data, expected, "规范索引"):
            pass
    except AssertionError as exc:
        raise ValueError(str(exc)) from exc


def asset_file(folder, name):
    if name == SHEET or re.fullmatch(r"(?:预览|样本|试排)/[^./\\][^/\\]*", name):
        path = folder / name
    elif re.fullmatch(r"\.\./\.\./演练样本/\d\d-[a-z]+/[^./\\][^/\\]*", name):
        path = folder.parents[1] / name.removeprefix("../../")
    else:
        raise ValueError("离线资料只能使用指定的公开样本")
    if path.resolve() != path or path.suffix not in MIME or not path.is_file():
        raise ValueError(f"离线资料路径或格式异常，{name}")
    return path


def verified_reader(folder, html, record, destination=None):
    """Verify every linked file. Optionally emit the byte-exact signed-off HTML."""
    names = set(re.findall(r'"((?:预览/|样本/|试排/|\.\./\.\./演练样本/)[^"]+)"', html))
    assets = record["assets"]
    if (
        html.count(INSERTION) != 1
        or f'"{SHEET}"' not in html
        or not names
        or not isinstance(assets, dict)
        or names | {SHEET} != assets.keys()
    ):
        raise ValueError("离线资料引用与文件索引不一致")

    blobs = {}
    for name in [*sorted(names), SHEET]:
        path = asset_file(folder, name)
        raw = path.read_bytes()
        if sha(raw) != assets[name]:
            raise ValueError(f"离线资料内容与已核对版本不同，{name}")
        if destination is not None:
            data = base64.b64encode(raw).decode("ascii")
            blobs[name] = f"data:{MIME[path.suffix]};base64,{data}"

    if destination is None:
        return
    filename = f"页舟-文档规范与样本-{folder.name}.html"
    expected = [item["sha256"] for item in record["checks"] if item["file"] == filename]
    assignment = "const blobs = " + json.dumps(blobs, ensure_ascii=False) + ";"
    data = html.replace(INSERTION, assignment).encode("utf8")
    if [sha(data)] != expected:
        raise ValueError("单文件版与已核对的离线资料不同")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / filename
    with TemporaryDirectory(dir=destination) as tmp:
        temp = Path(tmp) / filename
        temp.write_bytes(data)
        temp.replace(target)
    print(f"已生成单文件版 {target}，内嵌 {len(blobs)} 个文件。")
