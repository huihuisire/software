"""Reader-oriented start page for the short Web operations manual."""

from html import escape

from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.shared import Mm, Pt, RGBColor

from services.production.types import Review
from services.security import sensitive

CSS = """
.intro .kicker { display:flex; justify-content:space-between; color:ACCENT; font-weight:bold;
    font-size:10pt; border-bottom:2px solid ACCENT; padding-bottom:4mm }
.intro h1 { font-size:23pt; margin-top:9mm; letter-spacing:0.02em }
.intro h2 { font-size:14pt; margin:7mm 0 2mm }
.intro p { line-height:1.45; margin:1mm 0 3mm }
.intro .scope { color:#415477; font-size:11pt }
.intro .toc { display:flex; align-items:baseline; gap:3mm; line-height:1.9; font-size:11.5pt }
.toc em { flex:1; border-bottom:1px dotted #97a7c4 }
.toc b { color:ACCENT; font-size:10pt; font-weight:500 }
"""


def introduction(job, model):
    if "reference" not in job.policy:
        return None
    f = job.fields
    preparation = f.get("preparation", "").strip()
    recovery = f.get("recovery", "").strip()
    if sensitive(preparation) or sensitive(recovery):
        raise Review("使用条件或异常说明含敏感信息，请人工核对")
    if f["source"] == "自有测试站":
        preparation = "使用桌面浏览器进入项目工作台。先核对当前项目列表，再按左侧导航选择任务。"
        recovery = "若查不到项目，核对名称后再查询。保存结果不明确时先查看列表，避免重复创建。"
    return {
        "preparation": preparation or "进入获准使用的 Web 系统，核对版本、当前账号和操作权限。",
        "recovery": recovery
        or "界面或结果不符时，先核对所用版本和角色。保留脱敏的错误提示，联系系统负责人确认后再操作。",
        "toc": [(step["heading"], i) for i, step in enumerate(model, 2)],
    }


def expected(first):
    intro = first["guide"]
    return [
        "软件操作说明书",
        first["title"],
        first["version"],
        first["role"],
        "开始之前",
        intro["preparation"],
        "操作目录",
        *[f"{heading}第 {page} 页" for heading, page in intro["toc"]],
        "遇到问题",
        intro["recovery"],
    ]


def word(doc, first):
    intro = first["guide"]
    doc.add_paragraph(first["title"], "Title")
    doc.add_paragraph(first["version"] + "　　适用角色　" + first["role"])

    def heading(label):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(11)
        p.paragraph_format.space_after = Pt(6)
        run = p.add_run(label)
        run.bold = True
        run.font.size = Pt(14)
        run.font.color.rgb = RGBColor.from_string("243F94")

    heading("开始之前")
    doc.add_paragraph(intro["preparation"])
    heading("操作目录")
    for title, page in intro["toc"]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(5)
        p.paragraph_format.tab_stops.add_tab_stop(Mm(162), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        p.add_run(title)
        p.add_run(f"\t第 {page} 页")
    heading("遇到问题")
    doc.add_paragraph(intro["recovery"])


def html(first, count):
    intro = first["guide"]
    rows = "".join(
        f'<div class="toc"><span>{escape(title)}</span><em></em><b>第 {page} 页</b></div>'
        for title, page in intro["toc"]
    )
    return f"""<section class="intro"><div class="kicker">
        <span>软件操作说明书</span><span>{escape(first["version"])}</span></div>
        <h1>{escape(first["title"])}</h1>
        <p class="scope">适用角色　{escape(first["role"])}</p>
        <h2>开始之前</h2><p>{escape(intro["preparation"])}</p>
        <h2>操作目录</h2>{rows}
        <h2>遇到问题</h2><p>{escape(intro["recovery"])}</p>
        <footer>1 / {count}</footer></section>"""
