"""Both renderers consume the same validated, evidence-linked page model."""

import base64
import html
import io
import zipfile
from contextlib import closing

import pypdfium2 as pdfium
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from PIL import ImageStat
from playwright.sync_api import Error as BrowserError
from pypdf import PdfReader

from services.catalog import manual_cost_steps, manual_order
from services.db import sha
from services.production import manual_intro
from services.production.printed_pdf import print_pdf
from services.production.types import Job, Missing, Output, Product, Review, Transient
from services.runner.browser import STEPS, Blocked, browser, capture
from services.security import sensitive
from services.storage import image_from


def uploaded(job, *, supplements=False):
    steps = []
    for n, key in enumerate(manual_order(job.fields), 1):
        slot = f"screen{key}"
        if slot not in job.files:
            if supplements:
                continue
            raise Missing(slot)
        image = image_from(job.files[slot])
        if image.width < 320 or image.height < 200 or max(ImageStat.Stat(image).stddev) < 3:
            raise Missing(slot)
        image.thumbnail((1680, 1280))
        dest = io.BytesIO()
        image.save(dest, "PNG")
        data = dest.getvalue()
        if supplements:
            title, first = STEPS[n - 1][0], STEPS[n - 1][5]
            expected = "参见本步骤截图"
        else:
            title = job.fields.get(f"heading{key}", "").strip() or f"操作 {n}"
            first = " ".join(job.fields[f"step{key}"].split())
            expected = job.fields.get(f"expected{key}", "").strip() or "参见本步骤截图"
        steps.append(
            {
                "index": n,
                "title": title,
                "first": first,
                "second": "按图核对当前界面与操作结果。",
                "expected": expected,
                "mode": slot,
                "role": job.fields["role"],
                "image": data,
                "digest": sha(data),
                "source": "委托人截图，需检查脱敏与图文匹配",
            }
        )
    return steps


def pages(job, steps):
    title = job.fields["title"]
    role = job.fields["role"]
    version = job.fields["version"]
    if len(title) > 40 or len(version) > 24 or len(role) > 32:
        raise Review("名称、版本或角色过长，请人工排版")
    order = manual_order(job.fields)
    if len(steps) != len(order) or len({step["digest"] for step in steps}) != len(order):
        raise Review("截图缺失或重复")
    if any(sensitive(x) for x in (title, version, role)) or any(
        sensitive(s[key]) for s in steps for key in ("title", "first", "second", "expected")
    ):
        raise Review("说明文字可能包含敏感信息")
    model = []
    contents = "　　".join(f"{s['index']:02d} {s['title']}" for s in steps)
    for i, step in enumerate(steps, 1):
        if i != step["index"] or sha(step["image"]) != step["digest"]:
            raise Review("步骤与证据不符")
        if job.fields["source"] == "上传截图" and step["mode"] != f"screen{order[i - 1]}":
            raise Review("截图顺序与需求不一致")
        if role != step["role"]:
            raise Review("使用角色与采集证据不一致")
        model.append(
            {
                "title": title,
                "role": role,
                "version": version,
                "heading": f"{i:02d}　{step['title']}",
                "steps": [step["first"], step["second"]],
                "expected": step["expected"],
                "caption": f"图 {i}　{step['title']}的操作界面",
                "image": step["image"],
                "contents": contents,
                "number": i,
                "template": job.policy["template"],
            }
        )
    model[0]["guide"] = manual_intro.introduction(job, model)
    return model


def word_base():
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(23)
    section.top_margin = section.bottom_margin = Mm(23)
    for name, size, color in [
        ("Normal", 12, "1A283F"),
        ("Heading 1", 18, "172845"),
        ("Title", 21, "122A50"),
        ("Caption", 10, "455976"),
    ]:
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.font.italic = False
        style.paragraph_format.line_spacing = 1.22
        style.paragraph_format.space_after = Pt(8)
        fonts = style.element.get_or_add_rPr().rFonts
        for key in list(fonts.attrib):
            if "theme" in key.lower():
                del fonts.attrib[key]
        fonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        for edge in style.element.xpath("./w:pPr/w:pBdr/w:bottom"):
            edge.set(qn("w:val"), "nil")
    doc.core_properties.author = "页舟"
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    return doc


def doc_bytes(doc):
    buff = io.BytesIO()
    doc.save(buff)
    return buff.getvalue()


def render_docx(model):
    doc = word_base()
    doc.core_properties.title = model[0]["title"] + "操作说明书"
    doc.sections[0].header.paragraphs[0].text = "软件操作说明书"
    guide = model[0].get("guide")
    if guide:
        manual_intro.word(doc, model[0])
    for p in model:
        top = doc.add_paragraph(p["title"], "Title")
        top.paragraph_format.page_break_before = bool(guide) or p["number"] > 1
        doc.add_paragraph(p["version"] + "　　适用角色　" + p["role"])
        if not guide and p["number"] == 1:
            doc.add_paragraph("目录　　" + p["contents"], "Caption")
        doc.add_heading(p["heading"], level=1)
        for i, line in enumerate(p["steps"], 1):
            doc.add_paragraph(f"{i}.  {line}")
        img = image_from(p["image"])
        height = 76 if p["number"] == 1 and len(p["contents"]) > 95 else 93
        width = min(163, height * img.width / img.height)
        para = doc.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        figure = para.add_run().add_picture(io.BytesIO(p["image"]), width=Mm(width))
        figure._inline.docPr.set("descr", p["caption"])
        doc.add_paragraph(p["caption"], "Caption").alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_paragraph("核对结果　" + p["expected"])
    return doc_bytes(doc)


def render_pdf(engine, model):
    esc = html.escape
    color = "#155B54" if model[0]["template"] == "page-2" else "#243F94"
    css = """@page{size:A4;margin:0}*{box-sizing:border-box}body{margin:0;color:#182945;
    font:12pt/1.55 'Microsoft YaHei','Noto Sans CJK SC','Noto Sans SC',sans-serif}
    section{width:210mm;height:296mm;position:relative;padding:19mm 23mm;break-after:page;overflow-wrap:anywhere}
    section:last-child{break-after:auto}header,small,footer{font-size:10pt;color:#495D79}
    header{border-bottom:1px solid #c7d2df;padding-bottom:3mm}
    h1{font-size:21pt;line-height:1.28;margin:8mm 0 2mm}h2{font-size:18pt;margin:8mm 0 4mm;color:ACCENT}
    p{margin:2mm 0 3mm}img{display:block;margin:7mm auto 2mm;max-width:164mm;max-height:93mm}
    figure{margin:0;text-align:center;font-size:10pt;color:#495D79}aside{margin-top:6mm;border-left:3px solid ACCENT;
    padding:3mm 4mm;background:#f1f5fb}footer{position:absolute;bottom:12mm;left:23mm;right:23mm;text-align:center}
    """.replace("ACCENT", color)
    guide = model[0].get("guide")
    offset = int(bool(guide))
    count = len(model) + offset
    sections = []
    if guide:
        css += manual_intro.CSS.replace("ACCENT", color)
        sections.append(manual_intro.html(model[0], count))
    for p in model:
        index = (
            "<small>目录　　" + esc(p["contents"]) + "</small>" if not guide and p["number"] == 1 else ""
        )
        sections.append(f"""<section><header>软件操作说明书</header>
        <h1>{esc(p["title"])}</h1><p>{esc(p["version"])}　　适用角色　{esc(p["role"])}</p>
        {index}<h2>{esc(p["heading"])}</h2>
        <p>1.　{esc(p["steps"][0])}</p><p>2.　{esc(p["steps"][1])}</p>
        <figure><img alt="{esc(p["caption"])}" src="data:image/png;base64,{base64.b64encode(p["image"]).decode()}">{esc(p["caption"])}</figure>
        <aside>核对结果　{esc(p["expected"])}</aside><footer>{p["number"] + offset} / {count}</footer></section>""")
    page = engine.new_page()
    try:
        page.route("**/*", lambda route: route.abort())
        page.emulate_media(media="print")
        page.set_content(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>'
            + css
            + "</style>"
            + "".join(sections)
            + "</html>"
        )
        # Measure the A4 box, not the wider desktop viewport. Keep the bitmap
        # proportional and reserve a visible gap before the printed page number.
        page.evaluate("document.fonts.ready")
        good = page.locator("section").evaluate_all("""els=>els.every(s=>{
            const img=s.querySelector('img'), result=s.querySelector('aside');
            const limit=s.querySelector('footer').getBoundingClientRect().top-16;
            if(s.classList.contains('intro')){
                return s.querySelector('p:last-of-type').getBoundingClientRect().bottom<=limit &&
                    s.scrollWidth<=s.clientWidth;
            }
            const overflow=result.getBoundingClientRect().bottom-limit;
            if(overflow>0){
                const available=img.getBoundingClientRect().height-Math.ceil(overflow)-4;
                if(available<210) return false;
                img.style.maxHeight=available+'px';
            }
            return result.getBoundingClientRect().bottom<=limit &&
                s.scrollWidth<=s.clientWidth && img.naturalWidth>0;
        })""")
        if not good:
            raise Review("版心溢出或截图缺失")
        return print_pdf(page)
    finally:
        page.close()


def check_document(docx, pdf, model):
    doc = Document(io.BytesIO(docx))
    headings = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    if len(doc.inline_shapes) != len(model) or headings != [p["heading"] for p in model]:
        raise Review("文档章节或插图数量异常")
    for figure, p in zip(doc.inline_shapes, model, strict=True):
        rel = figure._inline.xpath(".//a:blip")[0].get(qn("r:embed"))
        if doc.part.related_parts[rel].blob != p["image"]:
            raise Review("文档插图顺序与截图证据不匹配")
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        images = {sha(z.read(n)) for n in z.namelist() if n.startswith("word/media/")}
        if images != {sha(p["image"]) for p in model}:
            raise Review("文档与截图证据不匹配")
    expected = [
        [*[p[k] for k in ("heading", "expected", "title", "version", "role", "caption")], *p["steps"]]
        for p in model
    ]
    if model[0].get("guide"):
        expected.insert(0, manual_intro.expected(model[0]))
        body = "".join("".join(p.text.split()) for p in doc.paragraphs)
        if any("".join(word.split()) not in body for word in expected[0][1:]):
            raise Review("Word 导读与本次操作目录不匹配")
    reader = PdfReader(io.BytesIO(pdf))
    if len(reader.pages) != len(expected):
        raise Review("PDF 分页异常")
    with pdfium.PdfDocument(pdf) as rendered:
        for i, words in enumerate(expected):
            with (
                closing(rendered[i]) as page,
                closing(page.render(scale=0.65)) as bitmap,
                closing(page.get_textpage()) as text,
            ):
                normalized = "".join(text.get_text_bounded().split())
                footer = "".join(text.get_text_bounded(top=62).split())
                if footer != f"{i + 1}/{len(expected)}":
                    raise Review("PDF 页码缺失或正文侵入页脚")
                if max(ImageStat.Stat(bitmap.to_pil()).stddev) < 5 or any(
                    "".join(value.split()) not in normalized for value in words
                ):
                    raise Review("PDF 空白或文字缺失")


def produce(job: Job):
    try:
        with browser() as engine:
            if job.fields["source"] == "自有测试站":
                steps = capture(
                    engine, job.site, {s["index"]: s for s in uploaded(job, supplements=True)}
                )
            else:
                steps = uploaded(job)
            model = pages(job, steps)
            docx = render_docx(model)
            pdf = render_pdf(engine, model)
    except Blocked as exc:
        raise Review("未获授权的浏览器操作已停止") from exc
    except BrowserError as exc:
        raise Transient("采集或排版暂不可用") from exc
    check_document(docx, pdf, model)
    proof = [
        {k: step[k] for k in ("index", "title", "mode", "digest", "source", "role", "expected")}
        for step in steps
    ]
    return Product(
        [Output("软件操作说明书.docx", "docx", docx), Output("软件操作说明书.pdf", "pdf", pdf)],
        {
            "steps": proof,
            "pages": len(model) + int(bool(model[0].get("guide"))),
            "checks": ["步骤覆盖", "插图摘要", "边界", "文字", "空白页"],
        },
        [Output(f"操作{i + 1}.png", "screenshot", p["image"]) for i, p in enumerate(model)],
        steps=manual_cost_steps(job.fields),
    )
