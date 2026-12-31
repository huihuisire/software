"""Regression coverage for physical hyphens at the edge of an A4 text column."""

import html
import re
from types import SimpleNamespace

import pytest

from services.catalog import SOFTWARE_COLLATION
from services.config import Settings
from services.production import collation
from services.production.registration import paginate
from services.production.types import Job, Review
from services.runner.browser import browser

JOB = Job(
    "TYPESET",
    "software",
    1,
    {"title": "页舟排版演练", "version": "V1.0"},
    {"collation": SOFTWARE_COLLATION},
    {},
    {},
    Settings.site,
)


def test_identifiers_preserve_text_and_quote_markup():
    source = '名称 <label> = "app-pack-1" && 设计-中文 A--B a-b-c &amp; 2-3'
    markup = collation.format_line(source)
    assert ">app-pack-1<" in markup
    assert "<label>" not in markup
    assert html.unescape(re.sub(r"<[^>]+>", "", markup)) == source
    with pytest.raises(Review, match="控制字符"):
        collation.sheet(JOB, "程序", paginate(["a\x02b"], 50)[0], 1, 1, 1)


def test_page_reader_checks_both_hyphen_detection_and_literal_positions(monkeypatch):
    # Force the line-break interpretation irrespective of the installed fonts.
    text = SimpleNamespace(
        get_text_bounded=lambda **options: "ab\x02cd-1",
        count_chars=lambda: 7,
        get_charbox=lambda i: (250, 300, 254, 301),
    )
    monkeypatch.setattr(collation.pdf_api, "FPDFText_GetUnicode", lambda tp, i: 2 if i == 2 else 0)
    monkeypatch.setattr(collation.pdf_api, "FPDFText_IsHyphen", lambda tp, i: 1)

    def confirmed(printed, expected="ab-cd-1"):
        def extract_text(*, visitor_text):
            transform = (1, 0, 0, -1, 0, 842)
            for x, y, value in [(36, 142, "1"), (102, 142, printed), (150, 815, "页脚")]:
                visitor_text(value, transform, (1, 0, 0, 1, x, y), {}, 9)

        return collation.matches_body(text, SimpleNamespace(extract_text=extract_text), 741, expected)

    assert confirmed("ab-cd-1")
    for bad in ("ab‐cd-1", "ab－cd-1", "abcd-1", "a-bcd-1", "ab-cd1-", "ab-cd-12"):
        assert not confirmed(bad)
    assert not confirmed("ab-cd-1", "ab-cd-2")
    assert not confirmed("ab-cd-1", "ab－cd-1")
    monkeypatch.setattr(collation.pdf_api, "FPDFText_IsHyphen", lambda tp, i: 0)
    assert not confirmed("ab-cd-1")


def test_long_and_wrapped_source_and_document_survive_real_pdf_roundtrip(monkeypatch):
    lines = [
        "            \"base-uri 'none'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; form-action 'self'\"",
        '            and versions.get("tool") == ("app-pack-2" if "minCount" in rule else "app-pack-1"),',
        "编号-1",
        "接口--明细",
        "b-",
        "c-  d",
        "输入-中文",
        "a-é",
        "very-" * 20 + "long-name",
        "from-environment-to-result",
        "x-" * 55 + "y",
        "A-_part",
        *("v" * n + "-ascii" for n in range(50, 110, 3)),
    ]
    with browser() as engine:
        tab = engine.new_page(offline=True, java_script_enabled=False)
        for kind, size in (("程序", 50), ("文档", 30)):
            pages = paginate(lines, size)
            assert collation.render(tab, JOB, kind, pages, len(pages)).startswith(b"%PDF")
        sheet = collation.sheet

        def changed(*args):
            return sheet(*args).replace("app-pack-1", "app-pack-2")

        monkeypatch.setattr(collation, "sheet", changed)
        with pytest.raises(Review, match="正文"):
            collation.render(tab, JOB, "程序", paginate(lines, 50), 1)
