"""Private objects. No user filenames on disk, no direct object URL."""

import io
import json
import os
import re
import stat
import zipfile
from pathlib import PurePosixPath

from cryptography.exceptions import InvalidTag
from defusedxml.ElementTree import fromstring
from PIL import Image, ImageOps
from pypdf import PdfReader

from services.catalog import DAY
from services.db import now, sha, uid
from services.security import check, require, seal, unseal

IMAGE = {"jpg", "jpeg", "png"}
SOURCE = {
    "txt",
    "py",
    "ts",
    "tsx",
    "js",
    "jsx",
    "java",
    "go",
    "cs",
    "html",
    "css",
    "vue",
    "sql",
    "rs",
    "cpp",
    "c",
    "h",
    "php",
}
MAX_PIXELS = 20_000_000


def extension(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def image_from(data):
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as source:
        check(
            source.width * source.height <= MAX_PIXELS and source.width >= 32 and source.height >= 32,
            "图片请使用至少 32 像素、至多 2000 万像素的静态图",
        )
        check(getattr(source, "n_frames", 1) == 1, "请使用静态截图")
        source.load()
        return ImageOps.exif_transpose(source).convert("RGB")


def valid_text(data):
    text = data.decode("utf-8-sig")
    check(
        text.strip() and "\x00" not in text and "EICAR-STANDARD-ANTIVIRUS-TEST-FILE" not in text,
        "内容为空或未通过安全检查",
    )
    return text


def evidence_json(text):
    """Reject ambiguous originals instead of silently trusting the last field."""

    def unique(pairs):
        record = {}
        for key, value in pairs:
            if key in record:
                raise ValueError("重复字段")
            record[key] = value
        return record

    def invalid(_):
        raise ValueError("无效数字")

    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)


def members(data, *, office=False):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries = z.infolist()
        check(0 < len(entries) <= 180, "压缩包文件数量超出限制")
        check(sum(x.file_size for x in entries) <= 40 * 1024 * 1024, "解压后不能超过 40 MB")
        seen = set()
        for item in entries:
            path = PurePosixPath(item.filename)
            check(
                not path.is_absolute()
                and ".." not in path.parts
                and ":" not in item.filename
                and "\\" not in item.filename
                and not stat.S_ISLNK(item.external_attr >> 16)
                and not item.flag_bits & 1
                and str(path).casefold() not in seen,
                "压缩包内路径或权限异常",
            )
            seen.add(str(path).casefold())
            if item.is_dir():
                continue
            check(
                item.file_size <= max(2048, 150 * item.compress_size)
                and item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                "压缩格式或压缩比异常",
            )
            ext = extension(item.filename)
            check(ext in (IMAGE | ({"xml", "rels"} if office else SOURCE)), "压缩包中有不支持的类型")
            yield item.filename, z.read(item)


def scan(name, data, allowed):
    ext = extension(name)
    check(
        ext in allowed and re.fullmatch(r"[^/\\:*?\"<>|\x00-\x1f]{1,100}", name),
        "文件名或类型不支持，请按指定格式上传",
    )
    check(0 < len(data) <= 12 * 1024 * 1024, "请上传 12 MB 以内的非空文件")
    try:
        if ext in IMAGE:
            image_from(data)
            check(
                data.startswith(b"\x89PNG") if ext == "png" else data.startswith(b"\xff\xd8"),
                "图片类型与扩展名不一致",
            )
        elif ext in ("txt", "json"):
            text = valid_text(data)
            if ext == "json":
                check(isinstance(evidence_json(text), (dict, list)), "请上传 JSON 对象或数组")
        elif ext in ("docx", "zip"):
            names = []
            for path, part in members(data, office=ext == "docx"):
                names.append(path)
                if extension(path) in IMAGE:
                    image_from(part)
                elif ext == "docx":
                    xml = fromstring(part)
                    check(all(n.get("TargetMode") != "External" for n in xml.iter()), "文档含外部引用")
                else:
                    valid_text(part)
            check(names and (ext == "zip" or "word/document.xml" in names), "文档结构不完整")
        elif ext == "pdf":
            check(
                data.startswith(b"%PDF-")
                and not re.search(rb"/(?:JS|JavaScript|Launch|EmbeddedFile|OpenAction)\b", data),
                "请使用不含脚本或附件的静态 PDF",
            )
            pdf = PdfReader(io.BytesIO(data), strict=True)
            check(not pdf.is_encrypted and 0 < len(pdf.pages) <= 300, "请使用未加密的 PDF")
        else:
            check(False, "未配置该类型检查")
    except Exception as exc:
        from fastapi import HTTPException

        if isinstance(exc, HTTPException):
            raise
        check(False, "文件内容无法验证，请检查格式后重传")


def put(t, rid, area, slot, name, data, *, days=None, scan_state="clean"):
    assert area in ("original", "staging", "final", "pilot")
    key = uid("B-")
    path = t.cfg.objects / area / key
    t.rollback_files.append(path)
    with path.open("xb") as f:
        f.write(seal(t.cfg, f"{rid}/{area}/{key}", data))
        f.flush()
        os.fsync(f.fileno())
    t.insert(
        "blobs",
        id=key,
        request_id=rid,
        area=area,
        slot=slot,
        name=name,
        digest=sha(data),
        size=len(data),
        scan=scan_state,
        created=now(),
        expires=now() + DAY * (days or t.cfg.keep_days),
    )
    return key


def get(t, rid, key, *areas):
    item = t.one(
        "SELECT * FROM blobs WHERE id=? AND request_id=? AND deleted IS NULL AND scan='clean' AND expires>?",
        key,
        rid,
        now(),
    )
    require(item and item["area"] in areas, "文件不存在或已过期")
    path = t.cfg.objects / item["area"] / key
    require(path.is_file(), "文件暂不可用，请联系原渠道", 503)
    try:
        data = unseal(t.cfg, f"{rid}/{item['area']}/{key}", path.read_bytes())
    except (OSError, ValueError, InvalidTag):
        require(False, "文件校验失败，已停止读取", 503)
    require(sha(data) == item["digest"], "文件摘要异常", 503)
    return data


def redact_expired(t, ts):
    """Drop business payloads. Preserve accounting, digests and the event trail."""
    from services.api.trade import stop
    from services.security import protect_json

    cutoff = ts - t.cfg.keep_days * DAY
    for draft in t.all("SELECT id FROM requests WHERE state='draft' AND updated<=?", cutoff):
        stop(t, draft["id"], "draft_expired", "草稿长期未更新，资料已清理。请联系原店铺核实后续安排。")
    rows = t.all(
        """SELECT id,right_id FROM requests WHERE state='closed' AND redacted IS NULL
             AND (stage='draft_expired' OR closed<=? OR (stage='expired' AND released<=?))""",
        cutoff,
        cutoff,
    )
    for row in rows:
        rid = row["id"]
        empty = protect_json(t.cfg, rid, {})
        t.execute("UPDATE requests SET fields=?,redacted=? WHERE id=?", (empty, ts, rid))
        t.execute("UPDATE inputs SET fields=?,manifest='{}' WHERE request_id=?", (empty, rid))
        t.execute("UPDATE tasks SET content=NULL WHERE request_id=?", (rid,))
        t.execute("UPDATE runs SET evidence=NULL WHERE request_id=?", (rid,))
        t.execute("UPDATE facts SET payload='',valid=0 WHERE request_id=?", (rid,))
        t.execute("UPDATE citations SET valid=0 WHERE request_id=?", (rid,))
        t.execute(
            "UPDATE blobs SET name='已清理',expires=? WHERE request_id=? AND deleted IS NULL", (ts, rid)
        )
        t.execute("UPDATE blobs SET name='已清理' WHERE request_id=? AND deleted IS NOT NULL", (rid,))
        t.execute(
            "DELETE FROM chunks WHERE upload_id IN (SELECT id FROM uploads WHERE request_id=?)", (rid,)
        )
        t.execute("DELETE FROM uploads WHERE request_id=?", (rid,))
        t.execute("UPDATE rights SET digest=NULL WHERE id=?", (row["right_id"],))
        t.audit(rid, "system", "到期清理业务内容")
    t.execute(
        """UPDATE dispatches SET ciphertext=NULL WHERE ciphertext IS NOT NULL AND right_id IN
                 (SELECT id FROM rights WHERE expires<=? OR state<>'available')""",
        (ts,),
    )
    t.execute("UPDATE audit SET reason='' WHERE at<=? AND reason<>''", (ts - 90 * DAY,))
    t.execute(
        "UPDATE tickets SET resolution=NULL WHERE resolved<=? AND resolution IS NOT NULL",
        (ts - 90 * DAY,),
    )
    return len(rows)


def cleanup(t):
    ts = now()
    redact_expired(t, ts)
    expired = t.all("SELECT * FROM blobs WHERE expires<=? AND deleted IS NULL", ts)
    for blob in expired:
        t.execute("UPDATE blobs SET deleted=? WHERE id=?", (ts, blob["id"]))
        t.delete_after_commit.append(t.cfg.objects / blob["area"] / blob["id"])
    t.execute("DELETE FROM chunks WHERE upload_id IN (SELECT id FROM uploads WHERE expires<=?)", (ts,))
    t.execute("UPDATE uploads SET state='expired' WHERE expires<=? AND state='open'", (ts,))
    for table in ("throttles", "challenges", "sessions"):
        t.execute(f"DELETE FROM {table} WHERE expires<=?", (ts,))
    return len(expired)
