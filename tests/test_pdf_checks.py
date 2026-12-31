import pytest

from infra.pdf_checks import checked_pdf
from services.runner.browser import browser


def test_chromium_cjk_visible_text_and_page_order(tmp_path):
    with browser() as engine:
        page = engine.new_page()
        page.set_content(
            '<html lang="zh-CN"><style>body {font-family: "Noto Sans CJK SC", sans-serif}</style>'
            '<section style="break-after:page">青竹出行　新建项目</section>'
            "<section>青竹出行　查询项目　角色 ①</section></html>"
        )
        data = page.pdf()
    path = tmp_path / "sample.pdf"
    path.write_bytes(data)
    words = [["青竹出行", "新建 项目"], ["查询项目", "角色①"]]
    with checked_pdf(path, words, "样本") as document:
        assert len(document) == 2
    for bad, reason in [
        (words[:1], "页数不符"),
        (words[::-1], "第 1 页"),
        ([["青竹出游"], words[1]], "第 1 页"),
        ([words[0], ["角色1"]], "第 2 页"),
        ([words[0], [" "]], "第 2 页"),
    ]:
        with pytest.raises(AssertionError, match=reason), checked_pdf(data, bad, "样本"):
            pass
