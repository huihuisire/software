"""Check the visible text of synthetic documents and cross-check PDF structure."""

import io
import re
from contextlib import closing, contextmanager
from pathlib import Path

import pypdfium2 as pdfium
from pypdf import PdfReader


@contextmanager
def checked_pdf(source: bytes | Path, expected: list[list[str]], label: str, *, word_toc: bool = False):
    # Chromium can embed both a CJK character and its radical for one glyph.
    # Use PDFium's text on the page, retaining pypdf as a second page counter.
    # By default only whitespace may differ. Normalizing titles with NFKC hides real changes.
    data = source.read_bytes() if isinstance(source, Path) else source
    count = len(PdfReader(io.BytesIO(data)).pages)
    with pdfium.PdfDocument(data) as document:
        if not expected or count != len(document) or count != len(expected):
            raise AssertionError(f"{label} 页数不符 ({count}/{len(document)}/{len(expected)})")
        for i, words in enumerate(expected):
            with closing(document[i]) as page, closing(page.get_textpage()) as content:
                text = "".join(content.get_text_bounded().split())
                if i == 0 and word_toc:
                    # Writer prints tab leaders as literal dots. Remove only these
                    # from the contents block, preserving each heading + page pair.
                    head, sep, rest = text.partition("操作目录")
                    rows, stop, foot = rest.partition("遇到问题")
                    rows = re.sub(r"\.{5,}(?=第[2-9]页)", "", rows)
                    text = head + sep + rows + stop + foot
                for position, word in enumerate(words, 1):
                    if not word.strip() or "".join(word.split()) not in text:
                        raise AssertionError(f"{label} 第 {i + 1} 页缺少第 {position} 项文字")
        yield document
