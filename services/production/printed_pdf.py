"""Only repair bounds in PDFs freshly printed by our own headless Chromium."""

import io

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, RectangleObject


def print_pdf(page):
    data = page.pdf(prefer_css_page_size=True, print_background=True)
    return font_boxes(data)


def font_boxes(data):
    # Chromium on macOS emits inverted font coordinates and bounds that
    # exclude the origin of blank glyphs. Some rasterisers warn or clip them.
    doc = PdfReader(io.BytesIO(data))
    changed = False
    seen = set()
    for page in doc.pages:
        fonts = page["/Resources"].get("/Font")
        if not fonts:
            continue
        for ref in fonts.get_object().values():
            font = ref.get_object()
            if id(font) in seen or font.get("/Subtype") != "/Type3":
                continue
            seen.add(id(font))
            left, bottom, right, top = font["/FontBBox"]
            bounds = [min(0, left, right), min(0, bottom, top), max(0, left, right), max(0, bottom, top)]
            if list(font["/FontBBox"]) != bounds:
                font[NameObject("/FontBBox")] = RectangleObject(bounds)
                changed = True
    if not changed:
        return data
    out = io.BytesIO()
    PdfWriter(clone_from=doc).write(out)
    return out.getvalue()
