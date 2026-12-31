"""Contract-selected extracts, with no generated approvals, signatures or test outcomes."""

from docx.shared import Pt, RGBColor

from services.production.manual import doc_bytes, word_base

SECTIONS = {
    "需求": ("适用范围与需求基线", "功能、约束与验收条件"),
    "设计": ("设计范围与边界", "模块职责与接口依赖"),
    "数据库": ("数据范围与使用约束", "实体、字段与完整性约束"),
    "接口": ("接口范围与调用条件", "请求、响应与异常约定"),
    "部署": ("部署目标与环境", "配置、部署与回退"),
    "使用": ("适用对象与使用条件", "操作步骤与结果"),
    "测试": ("测试范围与依据", "用例与执行记录"),
    "验收": ("项目范围与合同标的", "交付与完成情况"),
}


def keep_record(paragraphs):
    """Keep compact records and their citations together without pinning long evidence to a page."""
    if (
        sum(len(p.text) for p in paragraphs) <= 600
        and sum(1 + p.text.count("\n") for p in paragraphs) <= 14
    ):
        for paragraph in paragraphs[:-1]:
            paragraph.paragraph_format.keep_with_next = True
        for paragraph in paragraphs:
            paragraph.paragraph_format.keep_together = True
    else:
        paragraphs[0].paragraph_format.keep_with_next = True
    # Word templates may set this on the Caption style. Never chain adjacent records.
    paragraphs[-1].paragraph_format.keep_with_next = False


def write(job, title, position, source, matrix):
    doc = word_base()
    f = job.fields
    doc.core_properties.title = source.project + " " + title + "文档"
    sheet = doc.sections[0]
    header = sheet.header.paragraphs[0]
    header.style = "Caption"
    header.add_run(f"项目文档　/　{position:02}　　{title}　　{source.version}")
    for name, size in [("Normal", 11), ("Heading 1", 14), ("Caption", 10), ("Title", 20)]:
        style = doc.styles[name]
        style.font.size = Pt(size)
        style.paragraph_format.space_after = Pt(5)
        style.paragraph_format.space_before = Pt(9 if name == "Heading 1" else 0)
        style.paragraph_format.line_spacing = 1.18
    doc.styles["Heading 1"].font.color.rgb = RGBColor.from_string("243F94")
    doc.add_heading(source.project + "　" + title + "文档", 0)
    doc.add_paragraph(
        "版本　"
        + source.version
        + "　　项目编号　"
        + (source.projectCode or "待核对")
        + "　　 合同编号　"
        + (source.contractCode or "待核对"),
        "Caption",
    )
    scope, section = SECTIONS[title]
    doc.add_heading("01　" + scope, 1)
    doc.add_paragraph(f["description"])
    if title == "验收":
        doc.add_paragraph("本次文档　" + "、".join(f["chapters"]))
    doc.add_heading("02　" + section, 1)
    selected = [
        fact for fact in source.facts if title in fact.chapters or (title == "测试" and fact.execution)
    ]
    if not selected:
        doc.add_paragraph("未提供本节所需的原始记录，内容待核对。当前未验证。")
    for fact in selected:
        line = doc.add_paragraph()
        line.add_run(fact.id + "　").bold = True
        line.add_run(fact.value)
        record = [
            line,
            doc.add_paragraph(f"出处　{fact.source}　　条款　{'、'.join(fact.clauses)}", "Caption"),
        ]
        run = fact.execution
        if run and title == "测试":
            record.append(
                doc.add_paragraph(
                    f"用例　{run.case}　　{run.type}　　记录状态　{run.status}　　{run.at.isoformat()}"
                )
            )
            for label, value in [
                ("环境", run.environment),
                ("输入", run.input),
                ("预期", run.expected),
                ("观察", run.observed),
                ("未决问题", run.issue),
            ]:
                record.append(doc.add_paragraph(label + "　" + (value or "未提供")))
            for code, basis in run.against.items():
                record.append(doc.add_paragraph(f"测试基线　{code}　{basis}", "Caption"))
        keep_record(record)
    if title in ("需求", "测试", "验收"):
        doc.add_heading("03　合同条款核对", 1)
        for row in matrix:
            original = row.get("original")
            if original:
                previous = doc.add_paragraph(
                    f"{original['basis']}　{row['id']}　{original['requirement']}（已变更）", "Caption"
                )
                previous.paragraph_format.keep_with_next = True
            line = doc.add_paragraph()
            line.add_run(f"{row['id']}　{row['type']}　").bold = True
            line.add_run(row["requirement"])
            citation = doc.add_paragraph(f"{row['basis']}　{row['status']}　{row['source']}", "Caption")
            keep_record([line, citation])
    if title == "验收":
        doc.add_heading("04　未决事项与签署", 1)
        gaps = [r["id"] for r in matrix if r["status"] != "据记录通过"]
        pending = doc.add_paragraph(
            "待核对条款　" + "、".join(gaps) if gaps else "已逐项列出所附运行记录，仍需双方核对。"
        )
        pending.paragraph_format.keep_with_next = True
        doc.add_paragraph("验收日期、验收组、最终意见及签署由合同双方在正式验收时确认。")
    return doc_bytes(doc)
