"""Rebuild the standalone offline reader from reviewed public assets only."""

import base64
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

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
