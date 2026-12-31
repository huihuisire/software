"""Portable releases contain only the offline reader's verified public samples."""

import base64
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from infra import reference_check as check
from infra.reference_reader import SHEET, asset_file, verified_reader
from services.config import ROOT
from services.db import sha
from services.references import BOOK
from services.runner.browser import browser

FOLDER = ROOT / "docs/验收" / BOOK["checked"]


def inputs():
    return (FOLDER / "文档规范与样本.html").read_text("utf8"), json.loads(
        (FOLDER / "reader.json").read_text("utf8")
    )


@pytest.fixture
def reader_browser():
    if os.getenv("YEZHOU_TEST_WEBKIT") == "1":
        with sync_playwright() as driver, driver.webkit.launch(headless=True) as engine:
            yield engine
    else:
        with browser() as engine:
            yield engine


@pytest.mark.parametrize("portable", [False, True], ids=["directory", "portable"])
def test_offline_reader_keeps_the_index_open_and_filters_at_phone_width(
    tmp_path, reader_browser, portable
):
    html, record = inputs()
    if portable:
        verified_reader(FOLDER, html, record, tmp_path)
        target = next(tmp_path.glob("*.html"))
    else:
        target = FOLDER / "文档规范与样本.html"
    problems = []
    with reader_browser.new_context(
        viewport={"width": 360, "height": 860}, offline=True, reduced_motion="reduce"
    ) as context:
        page = context.new_page()
        page.on("pageerror", lambda error: problems.append(str(error)))
        context.on(
            "request",
            lambda req: problems.append(req.url) if req.url.startswith(("http:", "https:")) else None,
        )
        page.goto(target.as_uri())
        scope = page.get_by_label("检索范围")
        expect(scope).to_be_visible()
        assert scope.evaluate("s => s.offsetHeight >= 44")
        groups = page.evaluate("Object.fromEntries(services.map(s => [s.id, s.files]))")
        assert groups.keys() == BOOK["profiles"].keys()
        seen = set()

        def check_link(link, path, name):
            assert path in record["assets"] and path not in seen
            if portable:
                assert link.get_attribute("download") == name
                # Check each payload, but avoid a burst of automatic downloads in Chromium.
                if path == SHEET or path.endswith(".docx"):
                    with page.expect_download() as event:
                        link.click()
                    assert event.value.suggested_filename == name
                    digest = sha(event.value.path().read_bytes())
                else:
                    data = link.get_attribute("href").split(";base64,", 1)[1]
                    digest = sha(base64.b64decode(data, validate=True))
                assert digest == record["assets"][path]
            else:
                # Browsers may ignore download for local files of a different origin.
                expect(link).to_have_attribute("target", "_blank")
                assert "noopener" in link.get_attribute("rel").split()
                assert link.get_attribute("href") == path
            seen.add(path)

        check_link(page.locator("#sheet"), SHEET, SHEET)
        for key, files in groups.items():
            page.locator("#tab-" + key).click()
            expect(page.locator(".source")).to_have_count(len(BOOK["profiles"][key]))
            for link, (title, path, *alias) in zip(
                page.locator("#downloads a").all(), files, strict=True
            ):
                expect(link).to_have_text(title)
                check_link(link, path, alias[0] if alias else Path(path).name)
        assert len(seen) == record["checks"][0]["comparisons"]
        scope.select_option("all")
        expect(page.locator(".source")).to_have_count(len(BOOK["sources"]))
        page.get_by_role("searchbox").fill("起算日")
        expect(page.locator(".source details[open]")).to_have_count(2)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.url == target.as_uri() and not problems


def test_export_reproduces_the_verified_portable_reader_with_every_sample(tmp_path, monkeypatch):
    def offline(*args):
        pytest.fail("单文件版生成不能联网")

    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check, "observe", offline)
    check.main(["--portable"])
    file = next((tmp_path / "release").glob("*.html"))
    result = file.read_bytes()
    html, record = inputs()
    assert sha(result) == next(c["sha256"] for c in record["checks"] if c["file"] == file.name)
    assets = json.JSONDecoder().raw_decode(result.decode("utf8").split("const blobs = ", 1)[1])[0]
    assert len(assets) == 26 and assets.keys() == record["assets"].keys()
    for name, value in assets.items():
        data = base64.b64decode(value.split(";base64,")[1], validate=True)
        assert data == (FOLDER / name).read_bytes() and sha(data) == record["assets"][name]
    assert assets[SHEET].startswith("data:application/pdf;")
    record["assets"] = dict(reversed(record["assets"].items()))
    verified_reader(FOLDER, html, record, tmp_path / "release")
    assert file.read_bytes() == result


@pytest.mark.parametrize("defect", ["absent", "mismatch", "output", "marker"])
def test_no_new_file_if_reader_or_assets_are_unverified(tmp_path, defect):
    html, record = inputs()
    if defect == "absent":
        del record["assets"]["试排/程序非空行试排.pdf"]
    elif defect == "mismatch":
        record["assets"]["预览/software.jpg"] = "0" * 64
    elif defect == "output":
        record["checks"][-1]["sha256"] = "1" * 64
    else:
        html = html.replace("const blobs = {};", "")
    target = tmp_path / record["checks"][-1]["file"]
    target.write_text("保留上个版本", "utf8")
    with pytest.raises(ValueError, match="离线资料"):
        verified_reader(FOLDER, html, record, tmp_path)
    assert list(tmp_path.iterdir()) == [target] and target.read_text("utf8") == "保留上个版本"


def test_reader_only_uses_regular_files_in_the_public_sample_directories(tmp_path):
    folder = tmp_path / "docs/验收/2026-12-31"
    samples = folder / "样本"
    samples.mkdir(parents=True)
    small = tmp_path / "演练.txt"
    small.write_text("用例", "utf8")
    (samples / "副本.txt").symlink_to(small)
    for name in (
        "样本/副本.txt",
        "样本/../演练.txt",
        "./演练.txt",
        "../../演练样本/../演练.txt",
        "样本/文件.html",
        str(small),
    ):
        with pytest.raises(ValueError, match="离线资料"):
            asset_file(folder, name)


@pytest.mark.parametrize(
    "issue", ["edition", "labels", "files", "missing", "digest", "duplicates", "catalog"]
)
def test_operator_topics_cannot_drift_from_the_local_reader(issue):
    from infra.reference_reader import check_topics, embedded

    html, _ = inputs()
    data = embedded(html, "topics")
    records = check.load_archive()[0]
    if issue == "duplicates":
        html += '<script type="application/json" id="topics">{}</script>'
    elif issue == "catalog":
        html = html.replace("GB/T 9386-2008 计算机软件测试文档编制规范", "别的标准")
    elif issue == "labels":
        records["soft-law"]["sections"].pop("第三十一条 · 首日与法定节假日")
    elif issue == "files":
        records["manual-jn"]["attachments"][0]["embeddedDrawings"] += 1
    elif issue == "missing":
        del data["items"]["work-notes"]
    elif issue == "digest":
        data["sectionsSha256"] = "0" * 64
    else:
        data["edition"] = "other"
    with pytest.raises(ValueError):
        check_topics(FOLDER, html, BOOK, data, records)


@pytest.mark.parametrize("issue", ["sha", "order", "missing", "url", "name", "tip", "section", "files"])
def test_printed_index_checks_click_targets_and_visible_text_on_the_same_page(issue):
    from copy import deepcopy

    from infra.reference_reader import check_printed_index, embedded

    book = deepcopy(BOOK)
    index = FOLDER / "复查"
    proof = json.loads((index / "print.json").read_text("utf8"))
    topics = embedded(inputs()[0], "topics")
    data = (index / "规范索引.pdf").read_bytes()
    if issue == "sha":
        data += b"changed"
    elif issue == "order":
        proof["sourceOrder"].reverse()
    elif issue == "missing":
        proof["sourceOrder"].pop()
    elif issue == "files":
        topics["items"]["manual-jn"]["files"][0] = "DOCX 缺图"
    elif issue == "section":
        topics["items"]["soft-law"]["labels"][0] = "新条款"
    elif issue == "tip":
        topics["items"]["works-bj"]["tip"] = "别的办理地区"
    else:
        book["sources"]["hw-apk"][issue] += "changed"
    with pytest.raises(ValueError, match="规范索引"):
        check_printed_index(data, proof, book, topics)
