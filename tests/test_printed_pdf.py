"""Bounds adjustments only affect our freshly printed review and manual PDFs."""

import io
from contextlib import closing

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, RectangleObject

from services.production.printed_pdf import font_boxes
from services.runner.browser import browser


def test_fix_only_type3_boxes_and_keep_already_correct_pdf_bytes():
    def page_with_font(page, key, kind, bounds):
        resources = page["/Resources"]
        if "/Font" not in resources:
            resources[NameObject("/Font")] = DictionaryObject()
        entry = DictionaryObject(
            {NameObject("/Subtype"): NameObject(kind), NameObject("/FontBBox"): RectangleObject(bounds)}
        )
        resources["/Font"][NameObject(key)] = entry

    pdf = PdfWriter()
    page = pdf.add_blank_page(595, 842)
    page_with_font(page, "/A", "/Type3", [172, -282, 328, -438])
    page_with_font(page, "/B", "/Type3", [-56, -840, 1002, 91])
    page_with_font(page, "/C", "/Type0", [39, 105, 961, -821])
    pdf.add_blank_page(595, 842)
    raw = io.BytesIO()
    pdf.write(raw)
    patched = font_boxes(raw.getvalue())
    assert font_boxes(patched) == patched
    pages = PdfReader(io.BytesIO(patched)).pages
    assert len(pages) == 2
    fonts = pages[0]["/Resources"]["/Font"]
    assert list(fonts["/A"]["/FontBBox"]) == [0, -438, 328, 0]
    assert list(fonts["/B"]["/FontBBox"]) == [-56, -840, 1002, 91]
    assert list(fonts["/C"]["/FontBBox"]) == [39, 105, 961, -821]


def test_chromium_text_content_stream_and_rendered_pixels_survive_export():
    with browser() as engine:
        page = engine.new_page(offline=True, java_script_enabled=False)
        page.set_content(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            + "<style>@page{size:A4;margin:12mm}section{break-before:page}</style>"
            + "<h1>页舟 · 试排页</h1>1–32　非空 30 行<section>文件名称　V1.0<br>校验 · 结束</section></html>"
        )
        raw = page.pdf(prefer_css_page_size=True, print_background=True)
    pdf = font_boxes(raw)
    left = PdfReader(io.BytesIO(raw)).pages
    right = PdfReader(io.BytesIO(pdf)).pages
    assert len(left) == len(right) == 2
    with pdfium.PdfDocument(raw) as old, pdfium.PdfDocument(pdf) as updated:
        for i, (a, b) in enumerate(zip(left, right, strict=True)):
            assert a.get_contents().get_data() == b.get_contents().get_data()
            with (
                closing(old[i]) as x,
                closing(updated[i]) as y,
                closing(x.get_textpage()) as xt,
                closing(y.get_textpage()) as yt,
            ):
                assert xt.get_text_bounded() == yt.get_text_bounded()
                with closing(x.render()) as first, closing(y.render()) as last:
                    assert first.to_pil().tobytes() == last.to_pil().tobytes()
