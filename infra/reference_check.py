"""Check delivery references offline. Contact the listed publishers only with --online."""

import argparse
import json
import re
from datetime import UTC, datetime

from playwright.sync_api import Error as BrowserError
from pypdf import PdfReader

from infra.reference_pages import PUBLISHERS, host, observe
from infra.reference_reader import check_printed_index, check_topics, verified_reader
from services.config import ROOT
from services.db import sha
from services.production.types import Review
from services.references import BOOK, snapshot, stamp

TARGETS = {
    "说明书": ("manual", []),
    "软件登记": ("software", []),
    "作品登记": ("works", []),
    "项目验收": ("acceptance", []),
    "小米": ("app", ["小米演练"]),
    "华为手机 APK": ("app", ["华为演练"]),
    "双市场": ("app", ["小米演练", "华为演练"]),
}


def check(condition, issue):
    if not condition:
        raise ValueError(issue)


def load_sections(folder, sources):
    manifest = json.loads((folder / "sections.json").read_text("utf8"))
    sections = manifest["sections"]
    check(
        manifest["edition"] == BOOK["version"]
        and manifest["archiveSha256"] == sha((folder / "sources.json").read_bytes())
        and isinstance(sections, dict)
        and sections.keys() == sources.keys(),
        "段落索引与来源存档不一致",
    )
    for key, topics in sections.items():
        check(isinstance(topics, dict) and topics, f"{key} 缺少复核段落")
        for name, item in topics.items():
            check(
                isinstance(item, dict)
                and set(item)
                in (
                    {"start", "stop", "sha256"},
                    {"start", "stop", "sha256", "within"},
                ),
                f"{key} 复核段落字段不完整",
            )
            area = item.get("within", [])
            check(
                isinstance(area, list)
                and len(area) == (2 if "within" in item else 0)
                and all(
                    isinstance(t, str) and t.strip() and t.isprintable()
                    for t in (name, item["start"], item["stop"], *area)
                )
                and item["start"] != item["stop"]
                and (not area or area[0] != area[1])
                and re.fullmatch("[0-9a-f]{64}", item["sha256"]),
                f"{key} 复核段落范围或摘要无效",
            )
    return sections


def affected_services():
    targets = {key: [] for key in BOOK["sources"]}
    for label, (service, markets) in TARGETS.items():
        ref = snapshot(service, markets)
        stamp(service, {"reference": ref, "markets": markets})
        for key in ref["sources"]:
            targets[key].append(label)
    return targets


def check_pdf(path, record, sources):
    check(record["edition"] == BOOK["version"], "核对表与依据清单版本不同")
    check(sha(path.read_bytes()) == record["sha256"], "核对表文件已变动")
    pdf = PdfReader(path)
    fields = pdf.get_fields() or {}
    check(
        len(pdf.pages) == record["pages"]
        and len(fields) == record["checkboxes"]
        and all(f["/FT"] == "/Btn" and f["/V"] == "/Off" for f in fields.values()),
        "核对表的页数、控件或勾选状态异常",
    )
    links = []
    for page in pdf.pages:
        for item in page.get("/Annots", []):
            action = item.get_object().get("/A")
            if action:
                check(action["/S"] == "/URI", "核对表包含未知链接类型")
                links.append(action["/URI"])
    order = record["sourceOrder"]
    check(
        len(order) == len(sources) == record["sourceLinks"]
        and set(order) == set(sources)
        and [sources[k]["url"] for k in order] == links,
        "核对表的原文索引或链接不一致",
    )


def load_archive(root=ROOT, *, destination=None):
    folder = root / "docs/验收" / BOOK["checked"]
    archive = json.loads((folder / "sources.json").read_text("utf8"))
    catalog = (root / "packages/contracts/document-sources.json").read_bytes()
    check(
        archive["catalogSha256"] == sha(catalog)
        and archive["edition"] == BOOK["version"]
        and archive["checked"] == BOOK["checked"]
        and set(archive["sources"]) == set(BOOK["sources"]),
        "清单、核对日期与存档不一致",
    )
    sources = archive["sources"]
    targets = affected_services()
    guide = (root / "docs/06-文档规范与公开案例.md").read_text("utf8")
    reader_path = folder / "文档规范与样本.html"
    reader_record = json.loads((folder / "reader.json").read_text("utf8"))
    expected = [x["sha256"] for x in reader_record["checks"] if x["file"] == reader_path.name]
    check(
        reader_record["edition"] == BOOK["version"] and expected == [sha(reader_path.read_bytes())],
        "离线索引与验收记录不一致",
    )
    reader = reader_path.read_text("utf8")
    check(BOOK["version"] in guide and BOOK["version"] in reader, "离线资料与清单版本不一致")
    for key, row in sources.items():
        source = BOOK["sources"][key]
        url = source["url"]
        check(
            host(url) in PUBLISHERS
            and targets[key]
            and row["title"] == source["name"]
            and all(row[k] == source[k] for k in ("date", "type", "url"))
            and f"]({url})" in guide
            and f'"{url}"' in reader
            and all(re.fullmatch("[0-9a-f]{64}", row[k]) for k in ("textDigest", "visibleDigest")),
            f"{key} 来源、适用服务或索引内容不一致",
        )
        objects = row.get("attachments", [])
        formats = {"manual-jn": ["docx", "docx"], "acceptance-hn": ["pdf"]}.get(key, [])
        check(
            [obj["type"] for obj in objects] == formats
            and len({obj["sha256"] for obj in objects}) == len(formats)
            and all(obj["bytes"] > 0 and re.fullmatch("[0-9a-f]{64}", obj["sha256"]) for obj in objects),
            f"{key} 案例附件摘要不完整",
        )
    check_pdf(
        folder / "交付前核对表.pdf",
        json.loads((folder / "checklist.json").read_text("utf8")),
        sources,
    )
    for key, sections in load_sections(folder, sources).items():
        sources[key]["sections"] = sections
    topics = json.loads((root / "packages/contracts/document-topics.json").read_text("utf8"))
    check_topics(folder, reader, BOOK, topics, sources)
    printing = json.loads((folder / "复查/print.json").read_text("utf8"))
    check(
        printing["files"] == {item["file"]: item["sha256"] for item in reader_record["checks"]},
        "规范索引与离线资料的打印记录不一致",
    )
    check_printed_index((folder / "复查/规范索引.pdf").read_bytes(), printing, BOOK, topics)
    verified_reader(folder, reader, reader_record, destination)
    return sources, targets


def attachment_set(items):
    return sorted((f["bytes"], f["sha256"]) for f in items)


def compare(row, observation):
    """Differences and unavailable material are both review items, never new rules."""
    issues = []
    if "page" not in observation:
        return ["网页不可核实"]
    if observation["page"] != row["visibleDigest"]:
        issues.append("网页文字有变化")
    if "attachments" not in observation:
        issues.append("附件不可核实")
    elif attachment_set(row.get("attachments", [])) != attachment_set(observation["attachments"]):
        issues.append("附件有变化")
    return issues


def report(sources, targets, observations):
    items = {}
    for key, row in sources.items():
        seen = observations.get(key, {})
        issues = compare(row, seen)
        areas = {}
        for label, section in row["sections"].items():
            digest = seen.get("sections", {}).get(label)
            if "page" not in seen:
                state = "网页未读取"
            elif digest is None:
                state = "无法定位"
            elif digest != section["sha256"]:
                state = "文字有变化"
            else:
                state = "一致"
            areas[label] = {"status": state, "digest": digest}
            if state in ("无法定位", "文字有变化"):
                issues.append(f"{label}（{state}）")
        items[key] = {
            "type": row["type"],
            "title": row["title"],
            "url": row["url"],
            "appliesTo": targets[key],
            "issues": issues,
            "visibleDigest": seen.get("page"),
            "sections": areas,
            "attachments": seen.get("attachments"),
        }
        note = "、".join(issues) or "摘要一致"
        if "网页文字有变化" in issues and all(a["status"] == "一致" for a in areas.values()):
            note += "（已选段落一致，仍需复查全文）"
        print(key, note, " / ".join(targets[key]), flush=True)
    pending = [k for k, item in items.items() if item["issues"]]
    return {
        "edition": BOOK["version"],
        "checkedAt": datetime.now(UTC).isoformat(),
        "scope": "比对所选网页、重点段落与列明附件。段落一致不消除整页提醒。未检索新文件，未判定有效性，未变更订单或规则。",
        "selected": len(items),
        "total": len(BOOK["sources"]),
        "review": pending,
        "items": items,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="核对本地依据、离线索引与 PDF。默认不联网。")
    parser.add_argument(
        "--online", action="store_true", help="另用独立无窗口浏览器重新读取原始网页及已列案例附件"
    )
    parser.add_argument(
        "--only", choices=list(BOOK["sources"]), action="append", help="限定联网条目，可重复"
    )
    parser.add_argument(
        "--portable", action="store_true", help="核对后在 release 目录生成可断网使用的单文件版资料页"
    )
    args = parser.parse_args(argv)
    if args.only and not args.online:
        parser.error("--only 仅用于明确要求联网的核对")
    try:
        sources, targets = load_archive(destination=ROOT / "release" if args.portable else None)
    except (OSError, ValueError, KeyError, TypeError, Review) as exc:
        raise SystemExit(f"本地核对未通过，未访问外部来源。{exc}") from None
    count = sum(len(s["sections"]) for s in sources.values())
    print(
        f"{BOOK['version']} 本地核对通过，{len(sources)} 个来源，{count} 个复核段落，{len(TARGETS)} 种办理范围。",
        flush=True,
    )
    if not args.online:
        return
    selected = {k: v for k, v in sources.items() if not args.only or k in args.only}
    seen = {}
    try:
        for key, result in observe(selected):
            seen[key] = result
    except BrowserError:
        print("浏览器读取中断，请检查 Chromium 与网络环境。未取得的资料列为待核。")
    summary = report(selected, targets, seen)
    path = ROOT / "output/reference-check.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", "utf8")
    print(
        f"已检查 {len(selected)} 项，待核 {len(summary['review'])} 项。报告见 {path.relative_to(ROOT)}"
    )
    if summary["review"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
