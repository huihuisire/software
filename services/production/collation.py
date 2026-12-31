"""Read-only review sheets. An input program is always treated as inert plain text."""

import html
import io
import re
from contextlib import closing

import pypdfium2 as pdfium
import pypdfium2.raw as pdf_api
from playwright.sync_api import Error as BrowserError
from pypdf import PdfReader

from services.catalog import FILING_COLLATIONS
from services.db import sha
from services.production.printed_pdf import print_pdf
from services.production.reflow import SkipReflow, page_index
from services.production.types import Review, Transient
from services.runner.browser import browser

CSS = """
@page { size:A4; margin:0 }
* { box-sizing:border-box }
body { margin:0; color:#192844; font:10pt/1.45 'Microsoft YaHei','Noto Sans CJK SC',sans-serif }
section { position:relative; width:210mm; height:296mm; padding:13mm 17mm; break-after:page }
section:last-child { break-after:auto }
header,footer,h1 { display:flex; align-items:baseline; gap:6mm; justify-content:space-between }
header { font-size:9pt; color:#405875 }
header strong { color:#3043bf; letter-spacing:0.08em }
.folio { color:#192844; font-weight:bold; white-space:nowrap; font-variant-numeric:tabular-nums }
h1 { margin:3mm 0 4mm; border-bottom:1pt solid #364ac9; padding-bottom:3mm;
     line-height:1.3; font-size:14pt; overflow-wrap:anywhere }
h1 span { font-size:10.5pt; max-width:40% }
footer { position:absolute; bottom:11mm; left:17mm; right:17mm; font-size:9pt;
         border-top:0.5pt solid #bfcade; padding-top:3mm; color:#405875 }
.line { display:grid; grid-template-columns:13mm 1fr; align-items:baseline; font-size:10.5pt; line-height:6.5mm }
.line .token { display:inline-block; white-space:pre; font-style:normal }
.line b { padding-right:3mm; text-align:right; border-right:0.5pt solid #d7dfeb;
          font:8pt/1.2 monospace; color:#546880 }
.line span { padding-left:3mm; white-space:pre-wrap; overflow-wrap:anywhere; tab-size:4;
             font-variant-ligatures:none; min-width:0; min-height:1em }
.source .line { font-size:9pt; line-height:4.25mm; font-family:'Menlo','Liberation Mono',monospace }
.compact .line { font-size:9.5pt; line-height:5.2mm }
.source.compact .line { font-size:8pt; line-height:3.8mm }
.trial header strong { color:#006855 }
.trial h1 { border-color:#007967 }
.source.trial.compact { padding-right:13mm }
.source.trial.compact .line { line-height:3.5mm }
.source.trial.compact .line span { letter-spacing:-.014em }
.source.trial.compact .line b { font-size:7pt; line-height:1.15 }
.trial .line:has(:empty) b { font-size:6.5pt; line-height:1.1 }
.trial .line span:empty { font-size:6pt; line-height:1 }
"""


def compact(text):
    return "".join(text.split())


def format_line(line):
    # Keep short identifiers readable without substituting a different hyphen.
    def group(match):
        token = match.group()
        return f'<i class="token">{token}</i>' if len(token) <= 24 else token

    return re.sub(r"(?<![\w-])\w+(?:-+\w+)+", group, html.escape(line))


def sheet_label(job):
    return "演练材料" if job.policy.get("test", True) else "内部核对"


def sheet(job, kind, item, total, number, count):
    original = item["text"]
    if "\x02" in original:
        raise Review("选取页包含控制字符，请核对原件")
    if not original.strip() or len(original) > 12000:
        raise Review("选取页为空或过长，请核对原始分页")
    # Keep line numbers separate so the exported body can be independently read back.
    content = "".join(
        f'<div class="line"><b>{n}</b><span>{format_line(line)}</span></div>'
        for n, line in enumerate(original.split("\n"), item["from"])
    )
    title, version = (html.escape(job.fields[k]) for k in ("title", "version"))
    style = "source" if kind == "程序" else "document"
    trial = "nonempty" in item
    label = "内部试排" if trial else "内部核对"
    legend = (
        f"试排页 {item['page']} / {total}　非空 {item['nonempty']} 行"
        if trial
        else f"原页 {item['page']} / {total}"
    )
    if trial:
        style += " trial"
    folio = (
        f'<span class="folio">第 {number} 页</span>'
        if job.policy.get("collation") in FILING_COLLATIONS
        else ""
    )
    return f"""<section class="{style}">
    <header><strong>{label} · {kind}</strong><span>原文第 {item["from"]} 至 {item["to"]} 行</span>{folio}</header>
    <h1>{title}<span>{version}</span></h1><main>{content}</main>
    <footer><span>{sheet_label(job)}　输入 v{job.version}</span><span>{legend}</span>
    <span>选取 {number} / {count}</span></footer></section>"""


def matches_body(text, page, top, expected):
    """Confirm literal ASCII hyphens at PDFium's detected line breaks."""
    actual = compact(text.get_text_bounded(left=89, top=top, bottom=62))
    if actual == expected:
        return True
    # PDFium reports U+0002 for a hyphen it treats as a line break. Only
    # consider that exact mismatch. No punctuation or CJK folding is allowed.
    if "\x02" not in actual or actual.replace("\x02", "-") != expected:
        return False
    markers = 0
    for i in range(text.count_chars()):
        if pdf_api.FPDFText_GetUnicode(text, i) == 2:
            left, bottom, _, _ = text.get_charbox(i)
            if left >= 89 and 62 < bottom <= top:
                if pdf_api.FPDFText_IsHyphen(text, i) != 1:
                    return False
                markers += 1
    if markers != actual.count("\x02"):
        return False

    # Independently inspect the original PDF text operators in the same
    # rectangle. pypdf can map some CJK glyphs to radicals. PDFium above
    # checks every other character, pypdf confirms all ASCII hyphen positions.
    parts = []

    def visit(value, cm, tm, font, size):
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        if x >= 89 and 62 < y <= top:
            parts.append(value)

    page.extract_text(visitor_text=visit)
    original = compact("".join(parts))
    return len(original) == len(expected) and all(
        (a == "-") == (b == "-") for a, b in zip(original, expected, strict=True)
    )


def matches_numbers(text, top, expected):
    numbers = text.get_text_bounded(right=82, top=top, bottom=62).split()
    if numbers == expected:
        return True
    # PDFium may join the labels of a blank row and its neighbour. Re-split
    # only if *every* digit already matches and the ink is on distinct rows.
    if "".join(numbers) != "".join(expected):
        return False
    rows = []
    baseline = right = None
    for i in range(text.count_chars()):
        char = chr(pdf_api.FPDFText_GetUnicode(text, i))
        if char.isspace():
            continue
        x, y, edge, _ = text.get_charbox(i)
        if x >= 82 or not 62 < y <= top:
            continue
        if not "0" <= char <= "9" or edge > 82 or pdf_api.FPDFText_IsGenerated(text, i) != 0:
            return False
        if baseline is None or baseline - y > 5:
            rows.append(char)
            baseline = y
        elif abs(baseline - y) <= 1 and x >= right:
            rows[-1] += char
        else:
            return False
        right = edge
    return rows == expected


def verify(data, job, kind, pages, total, bounds):
    reader = PdfReader(io.BytesIO(data))
    if len(reader.pages) != len(pages):
        raise Review("核对稿页数不符，请核对原件")
    with pdfium.PdfDocument(data) as doc:
        if len(doc) != len(pages):
            raise Review("核对稿分页异常")
        for i, (item, top) in enumerate(zip(pages, bounds, strict=True)):
            with closing(doc[i]) as page, closing(page.get_textpage()) as text:
                # Coordinates in PDF points, measured from the lower left. The 13 mm
                # line-number gutter is independent of the original text column.
                if abs(page.get_width() - 595) > 2 or abs(page.get_height() - 842) > 2:
                    raise Review("核对稿纸张尺寸异常")
                start = page.get_height() - top * 0.75
                numbers = [str(n) for n in range(item["from"], item["to"] + 1)]
                if not matches_numbers(text, start + 2, numbers):
                    raise Review("核对稿原文行号不符，请核对原始分页")
                if not matches_body(text, reader.pages[i], start + 2, compact(item["text"])):
                    raise Review("核对稿正文与选取行不一致，请核对原件或字体")
                heading = compact(text.get_text_bounded(bottom=start))
                if job.policy.get("collation") in FILING_COLLATIONS:
                    folio = compact(text.get_text_bounded(left=470, bottom=780))
                    if folio != f"第{i + 1}页":
                        raise Review("核对稿右上角连续页码不符")
                footer = compact(text.get_text_bounded(top=62))
                label = "内部核对"
                sequence = f"原页{item['page']}/{total}"
                if "nonempty" in item:
                    label = "内部试排"
                    nonempty = sum(bool(line.strip()) for line in item["text"].split("\n"))
                    sequence = f"试排页{item['page']}/{total}非空{nonempty}行"
                expected = f"{sheet_label(job)}输入v{job.version}{sequence}选取{i + 1}/{len(pages)}"
                if (
                    f"{label}·{kind}原文第{item['from']}至{item['to']}行" not in heading
                    or any(compact(job.fields[k]) not in heading for k in ("title", "version"))
                    or expected != footer
                ):
                    raise Review("核对稿标题、版本或页序异常")


def render(tab, job, kind, pages, total):
    content = "".join(sheet(job, kind, item, total, n, len(pages)) for n, item in enumerate(pages, 1))
    tab.set_content(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<style>{CSS}</style><body>{content}</body></html>"
    )
    tab.evaluate("document.fonts.ready")
    bounds = tab.locator("section").evaluate_all("""els => els.map(s=>{
        const main=s.querySelector('main'), bottom=s.querySelector('footer').getBoundingClientRect().top-18;
        if(main.getBoundingClientRect().bottom>bottom) s.classList.add('compact');
        if(main.getBoundingClientRect().bottom>bottom || s.scrollWidth>s.clientWidth) return null;
        return main.getBoundingClientRect().top-s.getBoundingClientRect().top;
    })""")
    if len(bounds) != len(pages) or not all(bounds):
        if pages and "nonempty" in pages[0]:
            raise SkipReflow("试排版面容纳不下全部原行，请按原稿核实。")
        raise Review("核对稿无法按原有行数排版，请人工核实长行与原始分页")
    data = print_pdf(tab)
    verify(data, job, kind, pages, total, bounds)
    return data


def page_ranges(pages):
    ranges = []
    for page in pages:
        n = page["page"]
        if ranges and ranges[-1][1] + 1 == n:
            ranges[-1][1] = n
        else:
            ranges.append([n, n])
    return ranges


def print_trial(tab, job, archive, kind, trial):
    try:
        count, pages = trial.propose()
        data = render(tab, job, kind, pages, count)
    except SkipReflow as exc:
        return {"reason": str(exc)}
    name = kind + "/非空行试排.pdf"
    archive.writestr(name, data)
    return {
        "name": name,
        "digest": sha(data),
        "total": count,
        "selected": len(pages),
        "ranges": page_ranges(pages),
        "nonempty": trial.nonempty,
        "pages": page_index(pages),
    }


def print_copies(job, archive, selections, *, trials=None):
    documents = []
    try:
        with browser() as engine:
            tab = engine.new_page(offline=True, java_script_enabled=False, service_workers="block")
            tab.route("**/*", lambda route: route.abort())
            for kind, lines, size, pages in selections:
                total = (lines + size - 1) // size
                data = render(tab, job, kind, pages, total)
                name = kind + "/核对稿.pdf"
                archive.writestr(name, data)
                # Preserve physical lines. Flag blank lines separately and never
                # presume a short final page is exempt from the ordinary rule.
                attention = []
                if "reference" in job.policy:
                    for p in pages:
                        rows = p["text"].split("\n")
                        nonempty = sum(bool(line.strip()) for line in rows)
                        if nonempty < size:
                            attention.append(
                                {"page": p["page"], "lines": len(rows), "nonempty": nonempty}
                            )
                documents.append(
                    {
                        "name": name,
                        "kind": kind,
                        "lines": lines,
                        "perPage": size,
                        "total": total,
                        "selected": len(pages),
                        "ranges": page_ranges(pages),
                        "digest": sha(data),
                        **({"attention": attention} if "reference" in job.policy else {}),
                    }
                )
                if attention and trials and kind in trials:
                    documents[-1]["reflow"] = print_trial(tab, job, archive, kind, trials[kind])
    except BrowserError as exc:
        raise Transient("登记核对稿排版暂不可用") from exc
    return {"profile": job.policy["collation"], "documents": documents}
