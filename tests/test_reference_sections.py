"""Source comparison diagnostics use synthetic text. No external access is required."""

import json
import shutil

import pytest

from infra import reference_check as check
from infra import reference_pages as pages
from services.config import ROOT
from services.references import BOOK

FOLDER = ROOT / "docs/验收" / BOOK["checked"]


def test_all_scopes_link_to_the_appropriate_publication():
    sources, targets = check.load_archive()
    assert len(sources) == 26 and sum(len(s["sections"]) for s in sources.values()) == 64
    assert "第三十一条 · 首日与法定节假日" in sources["soft-law"]["sections"]
    assert "作品说明书与签章" in sources["works-bj"]["sections"]
    assert set(sources) == set(targets)
    assert "材料类别和排版方向" in sources["r11-files"]["sections"]
    assert "页眉与连续编号" in sources["r11-faq"]["sections"]
    for key in ("r11-notes", "work-notes"):
        assert "补正通知与起算日" in sources[key]["sections"]
    assert targets["work-notes"] != targets["r11-notes"]


@pytest.mark.parametrize("defect", ["missing", "digest", "within", "edition", "empty", "linked"])
def test_scope_registry_requires_the_same_archive_and_distinct_boundaries(tmp_path, defect):
    for name in ("sources.json", "sections.json"):
        shutil.copyfile(FOLDER / name, tmp_path / name)
    file = tmp_path / "sections.json"
    content = json.loads(file.read_text("utf8"))
    sections = content["sections"]
    first = next(iter(sections["hw-apk"].values()))
    if defect == "missing":
        del sections["manual-jn"]
    elif defect == "digest":
        first["sha256"] = "unknown"
    elif defect == "within":
        first["within"] = ["相同", "相同"]
    elif defect == "edition":
        content["edition"] = "old"
    elif defect == "empty":
        first["start"] = " "
    elif defect == "linked":
        content["archiveSha256"] = "0" * 64
    file.write_text(json.dumps(content), "utf8")
    with pytest.raises(ValueError, match="段落"):
        check.load_sections(tmp_path, BOOK["sources"])


def test_isolate_apk_from_similar_device_rows_and_dynamic_page_controls():
    row = check.load_archive()[0]["hw-apk"]
    scopes = row["sections"]
    original = (
        "更新时间: 2026-12-16 本文导读 平板 竖向截图 1张 （可选）应用介绍视频 "
        "APK应用（手机） 展开 （必传）应用图标 216 （必传）应用介绍截图 "
        "横向截图 800 竖向截图 3-5张 450*800 （可选）应用介绍视频 效果示例 应用素材"
    )

    def read(text):
        return pages.section_digests("hw-apk", text, scopes)

    digests = read(original)
    assert len(digests) == 3 and all(digests.values())
    changed_controls = original.replace("展开", "收起").replace("1张", "2张")
    assert digests == read(changed_controls)
    assert pages.page_digest("hw-apk", original) != pages.page_digest("hw-apk", changed_controls)
    new = read(original.replace("450*800", "448*800"))
    assert [label for label in new if new[label] != digests[label]] == ["手机 APK 竖图数量、尺寸和格式"]
    for token in ("APK应用（手机）", "效果示例 应用素材", "竖向截图", "（可选）应用介绍视频"):
        head, tail = original.rsplit(token, 1)
        for replacement in ("", token + token):
            assert read(head + replacement + tail)["手机 APK 竖图数量、尺寸和格式"] is None


def test_letter_of_a_rule_changes_or_cannot_be_located(capsys):
    key = "soft-law"
    before = "页面 第十条 程序 50 行 第十一条 原件 第十二条 末尾"
    topics = {
        "行数": {"start": "第十条", "stop": "第十一条"},
        "证明": {"start": "第十一条", "stop": "第十二条"},
    }
    for name, digest in pages.section_digests(key, before, topics).items():
        topics[name]["sha256"] = digest
    row = dict(
        title="演练",
        url="https://example.org/",
        type="示例",
        visibleDigest=pages.page_digest(key, before),
        sections=topics,
    )

    def compare(text):
        observed = {}
        if text:
            observed[key] = {
                "page": pages.page_digest(key, text),
                "sections": pages.section_digests(key, text, topics),
                "attachments": [],
            }
        result = check.report({key: row}, {key: ["软件登记"]}, observed)
        assert result["review"] == ([] if text == before else [key])
        assert "原件" not in json.dumps(result, ensure_ascii=False)
        return result["items"][key]

    assert compare(before)["issues"] == []
    assert compare("导航更新 " + before)["issues"] == ["网页文字有变化"]
    assert "仍需复查全文" in capsys.readouterr().out
    modified = compare(before.replace("50", "45"))
    assert modified["issues"] == ["网页文字有变化", "行数（文字有变化）"]
    assert modified["sections"]["证明"]["status"] == "一致"
    missing = compare(before.replace("第十条", ""))
    assert missing["sections"]["行数"] == {"status": "无法定位", "digest": None}
    assert missing["sections"]["证明"]["status"] == "一致"
    unavailable = compare(None)
    assert unavailable["issues"] == ["网页不可核实"]
    assert unavailable["sections"]["证明"]["status"] == "网页未读取"


def test_visitor_counter_and_material_numbers_within_a_section():
    scopes = {"时间": {"start": "公告", "stop": "合同"}}

    def get(body):
        return pages.section_digests("acceptance-hn", "公告 " + body + " 合同", scopes)

    assert get("访问次数：390 12月1日") == get("访问次数：400 12月1日")
    assert get("访问次数：390 12月1日") != get("访问次数：390 12月2日")
