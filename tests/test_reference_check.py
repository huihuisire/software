"""Publishing checks exercise local records only. A live publisher is never a CI dependency."""

import copy
import json
import shutil
from contextlib import contextmanager

import httpx
import pytest

from infra import reference_check as check
from infra import reference_pages as pages
from services.config import ROOT
from services.db import sha
from services.references import BOOK

FOLDER = ROOT / "docs/验收" / BOOK["checked"]


def test_offline_archive_covers_scoped_profiles_and_real_pdf_links(monkeypatch):
    def no_network(*args):
        pytest.fail("本地检查不应启动浏览器或访问外部服务")

    monkeypatch.setattr(check, "observe", no_network)
    monkeypatch.setattr(pages, "browser", no_network)
    check.main([])
    records, scopes = check.load_archive()
    assert len(records) == 26 and len(check.TARGETS) == 7
    assert scopes["gb-doc"] == ["说明书", "项目验收"]
    assert scopes["app-case"] == ["小米", "双市场"]
    assert scopes["hw-apk"] == ["华为手机 APK", "双市场"]
    assert scopes["r11-faq"] == ["软件登记"]
    assert sum(len(row.get("attachments", [])) for row in records.values()) == 3
    with pytest.raises(SystemExit):
        check.main(["--only", "r11-faq"])


@pytest.mark.parametrize("defect", ["title", "date", "edition", "file", "count", "links", "reader"])
def test_changed_offline_material_blocks_check(tmp_path, defect):
    folder = tmp_path / FOLDER.relative_to(ROOT)
    folder.mkdir(parents=True)
    for source in (
        ROOT / "packages/contracts/document-sources.json",
        ROOT / "docs/06-文档规范与公开案例.md",
        *(
            FOLDER / p
            for p in (
                "sources.json",
                "sections.json",
                "reader.json",
                "文档规范与样本.html",
                "checklist.json",
                "交付前核对表.pdf",
            )
        ),
    ):
        target = tmp_path / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    file = folder / "sources.json"
    data = json.loads(file.read_text("utf8"))
    if defect in ("title", "date"):
        data["sources"]["r11-form"][defect] = "变更"
    elif defect == "edition":
        data["edition"] = "other"
    elif defect == "file":
        (folder / "交付前核对表.pdf").write_bytes(b"changed")
    elif defect == "count":
        data["sources"]["manual-jn"]["attachments"].pop()
    elif defect == "links":
        file = folder / "checklist.json"
        data = json.loads(file.read_text("utf8"))
        data["sourceOrder"].reverse()
    else:
        (folder / "文档规范与样本.html").write_bytes(b"old")
    file.write_text(json.dumps(data), "utf8")
    with pytest.raises(ValueError):
        check.load_archive(tmp_path)


def test_ignore_visitor_counters_only_in_the_two_selected_publications():
    first = "验收日期 2026-12-21 访问次数：31 今日本站访问人数：81，累计全站访问量：10"
    later = "验收日期  2026-12-21\n访问次数：1 今日本站访问人数：8，累计全站访问量：5"
    digest = pages.page_digest
    assert digest("acceptance-hn", first) == digest("acceptance-hn", later)
    assert digest("acceptance-hn", first) != digest("acceptance-hn", later.replace("21", "23"))
    assert digest("soft-thu", "浏览量: 50 V1") == digest("soft-thu", "浏览量: 2 V1")
    assert digest("soft-thu", "浏览量: 50 V1") != digest("soft-thu", "浏览量: 50 V2")
    assert digest("soft-law", first) != digest("soft-law", later)
    assert digest("soft-law", "每页 50 行") != digest("soft-law", "每页 30 行")
    assert digest("manual-jn", "é\t 页面") == digest("manual-jn", "e\u0301 页面")


def test_material_change_and_absent_responses_stay_separate():
    rows, _ = check.load_archive()
    record = rows["manual-jn"]
    observed = {"page": record["visibleDigest"], "attachments": copy.deepcopy(record["attachments"])}
    observed["attachments"].reverse()
    assert check.compare(record, observed) == []
    observed["attachments"][0]["sha256"] = "c" * 64
    assert check.compare(record, observed) == ["附件有变化"]
    observed["page"] = "b" * 64
    assert check.compare(record, observed) == ["网页文字有变化", "附件有变化"]
    del observed["attachments"]
    assert check.compare(record, observed) == ["网页文字有变化", "附件不可核实"]
    assert check.compare(record, {}) == ["网页不可核实"]


def test_online_subset_reports_only_the_affected_services_and_keeps_the_original(tmp_path, monkeypatch):
    before = (FOLDER / "sources.json").read_bytes()
    original = copy.deepcopy(BOOK)

    def selected(rows):
        assert set(rows) == {"manual-jn", "hw-apk", "r11-notes"}
        for key in ("manual-jn", "hw-apk"):
            yield (
                key,
                {
                    "page": rows[key]["visibleDigest"],
                    "attachments": [],
                    "sections": {k: v["sha256"] for k, v in rows[key]["sections"].items()},
                },
            )
        raise check.BrowserError("temporary private download URL")

    monkeypatch.setattr(check, "observe", selected)
    monkeypatch.setattr(check, "ROOT", tmp_path)
    with pytest.raises(SystemExit) as exc:
        check.main(["--online", "--only", "manual-jn", "--only", "hw-apk", "--only", "r11-notes"])
    assert exc.value.code == 1
    report = (tmp_path / "output/reference-check.json").read_text("utf8")
    assert "temporary private" not in report
    info = json.loads(report)
    assert info["selected"] == 3 and info["total"] == 26
    assert info["review"] == ["manual-jn", "r11-notes"]
    assert info["items"]["manual-jn"]["issues"] == ["附件有变化"]
    assert info["items"]["r11-notes"]["issues"] == ["网页不可核实"]
    assert info["items"]["hw-apk"]["appliesTo"] == ["华为手机 APK", "双市场"]
    assert original == BOOK and before == (FOLDER / "sources.json").read_bytes()


def test_page_resources_stay_in_the_approved_read_paths():
    hw = BOOK["sources"]["hw-apk"]["url"]
    page = hw.partition("#")[0]
    assert pages.allowed("hw-apk", hw, page, "GET", "document")
    assert not pages.allowed("hw-apk", hw, page + "?other", "GET", "document")
    assert not pages.allowed("hw-apk", hw, page, "POST", "fetch")
    assert not pages.allowed("hw-apk", hw, page.replace("https:", "http:"), "GET", "script")
    assert not pages.allowed("hw-apk", hw, "https://example.org/app", "GET", "script")
    api = "https://svc-drcn.developer.huawei.com/community/servlet/consumer/cn/documentPortal/"
    assert pages.allowed("hw-apk", hw, api + "getDocumentById", "POST", "xhr")
    assert not pages.allowed("hw-apk", hw, api + "other", "POST", "xhr")
    assert not pages.allowed("app-case", hw, api + "getDocumentById", "POST", "xhr")


def test_attachment_comparison_is_bounded_and_only_follows_a_local_manual_redirect(monkeypatch):
    domain, prefix = pages.ATTACHMENTS["manual-jn"]
    url = "https://" + domain + prefix
    doc = "/cms_files/filemanager/48628/attach/202612/" + "a" * 32 + ".docx"
    target = doc
    data = b"docx bytes"
    visits = []

    @contextmanager
    def stream(method, location, **options):
        visits.append(location)
        assert method == "GET" and options["follow_redirects"] is False
        if location == url:
            yield httpx.Response(302, headers={"location": target})
        else:
            yield httpx.Response(200, content=data)

    monkeypatch.setattr(pages.httpx, "stream", stream)
    assert pages.attachment_digest("manual-jn", url) == {"bytes": len(data), "sha256": sha(data)}
    assert visits == [url, "https://" + domain + doc]
    target = "https://example.org" + doc
    with pytest.raises(ValueError, match="范围"):
        pages.attachment_digest("manual-jn", url)
    assert visits[-1] == url and len(visits) == 3
    target = doc
    data = b"x" * (8 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="超出读取范围"):
        pages.attachment_digest("manual-jn", url)


def test_beijing_guide_uses_one_bounded_read_including_collapsed_questions(monkeypatch):
    url = BOOK["sources"]["works-bj"]["url"]
    http = {
        "content": "<body>问<div hidden>答</div><script>未执行</script><style>不计</style><template>无关</template></body>".encode(),
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "status_code": 200,
    }
    calls = []

    @contextmanager
    def stream(method, target, **options):
        assert method == "GET" and target == url
        assert options["follow_redirects"] is False and options["trust_env"] is False
        calls.append(target)
        yield httpx.Response(**http)

    monkeypatch.setattr(pages.httpx, "stream", stream)
    config = {"works-bj": {"url": url, "visibleDigest": "unknown", "sections": {}}}
    seen = dict(pages.observe(config))["works-bj"]
    assert seen == {"page": pages.page_digest("works-bj", "问答"), "sections": {}, "attachments": []}
    for invalid in ("https://example.org/fwmh/item/v3/test", "https://gjzwfw.www.gov.cn/other"):
        with pytest.raises(ValueError, match="公开栏目"):
            pages.guide_html(invalid)
    assert calls == [url]
    for change in (
        {"status_code": 302},
        {"status_code": 502},
        {"headers": {"Content-Type": "text/plain"}},
        {"content": b"x" * (2 * 1024 * 1024 + 1)},
        {"content": b"\xff"},
    ):
        with monkeypatch.context() as patch:
            for key, value in change.items():
                patch.setitem(http, key, value)
            with pytest.raises(ValueError):
                pages.guide_html(url)
