"""Render locally generated OOXML with the isolated browser preview in QA only."""

import base64
import sys
from pathlib import Path

from services.config import ROOT
from services.runner.browser import browser


def render(source: Path, dest: Path):
    dest.mkdir(exist_ok=True, parents=True)
    with browser() as b:
        page = b.new_page(viewport={"width": 1100, "height": 1400})
        page.route("**/*", lambda r: r.abort())
        page.set_content('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><body><main></main>')
        for script in ("jszip/dist/jszip.min.js", "docx-preview/dist/docx-preview.min.js"):
            page.add_script_tag(path=ROOT / "node_modules" / script)
        page.evaluate(
            """async data=>{
            const bytes=Uint8Array.from(atob(data), c=>c.charCodeAt(0));
            await docx.renderAsync(bytes,document.querySelector('main'),null,{useBase64URL:true});
            await document.fonts.ready;
            await Promise.all([...document.images].map(img=>img.decode()))
        }""",
            base64.b64encode(source.read_bytes()).decode(),
        )
        pages = page.locator("section.docx")
        assert pages.count() > 0
        for i, section in enumerate(pages.all(), 1):
            section.screenshot(path=dest / f"page-{i}.png")
            assert section.evaluate("s=>s.scrollWidth<=s.clientWidth+1")
        return pages.count()


if __name__ == "__main__":
    print(render(Path(sys.argv[1]), Path(sys.argv[2])))
