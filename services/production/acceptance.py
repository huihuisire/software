"""Contract coverage and versioned, purpose-scoped document citations."""

import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from services.catalog import CATALOG
from services.db import pack, sha, uid
from services.production.manual import doc_bytes, word_base
from services.production.market import archive
from services.production.types import Output, Product, Review
from services.security import protect, sensitive

CHAPTERS = next(f["choices"] for f in CATALOG["acceptance"]["fields"] if f["key"] == "chapters")


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Execution(Model):
    type: Literal["功能", "性能", "安全", "兼容性", "其他"]
    case: str = Field(min_length=1, max_length=50)
    status: Literal["通过", "失败", "未执行"]
    observed: str = Field(min_length=1, max_length=900)
    at: datetime


class Fact(Model):
    id: str = Field(pattern=r"^[A-Za-z][a-zA-Z0-9_-]{0,39}$")
    kind: Literal["需求", "设计", "数据库", "接口", "部署", "使用", "测试", "验收"]
    value: str = Field(min_length=1, max_length=2500)
    source: str = Field(min_length=1, max_length=120)
    clauses: list[str] = Field(min_length=1, max_length=80)
    chapters: list[str] = Field(min_length=1, max_length=8)
    execution: Execution | None = None


class Source(Model):
    project: str
    version: str
    requestId: str | None = None
    facts: list[Fact] = Field(max_length=400)


def contract(data, version, *, change=False):
    rows = {}
    for n, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith(("版本：", "版本:")):
            if line[3:].strip() != version:
                raise Review("合同与项目版本不一致")
            continue
        if sensitive(line) or len(line) > 1600:
            raise Review("条款含敏感信息或需人工拆分")
        if line.count("|") >= 2:
            key, typ, content = map(str.strip, line.split("|", 2))
        else:
            key, typ, content = f"C{len(rows) + 1}", "功能", line
        if re.search("性能|并发|压测|吞吐|响应时间", content):
            typ = "性能"
        if (
            not re.fullmatch(r"[A-Za-z][\w-]{0,39}", key)
            or key in rows
            or not content
            or typ not in ("功能", "性能", "安全", "兼容性", "其他")
        ):
            raise Review("条款编号、分类或正文需要复核")
        rows[key] = {
            "id": key,
            "requirement": content,
            "type": typ,
            "basis": ("变更" if change else "合同") + f"第 {n} 行",
        }
    if not rows or len(rows) > 200:
        raise Review("请核对合同条款数量")
    return rows


def verify(job):
    f = job.fields
    clauses = contract(job.files["contract"], f["version"])
    if "changes" in job.files:
        clauses.update(contract(job.files["changes"], f["version"], change=True))
    try:
        source = Source.model_validate_json(job.files["facts"])
    except ValidationError as exc:
        raise Review("证据清单格式不符，请按示例核对") from exc
    if (
        source.project != f["title"]
        or source.version != f["version"]
        or source.requestId not in (None, job.rid)
    ):
        raise Review("证据属于其他项目、订单或版本")
    if sensitive(pack(source.model_dump(mode="json"))) or sensitive(pack(f)):
        raise Review("验收资料含敏感字段")
    if len({fact.id for fact in source.facts}) != len(source.facts):
        raise Review("证据编号重复")
    for fact in source.facts:
        if not set(fact.clauses) <= set(clauses) or not set(fact.chapters) <= set(CHAPTERS):
            raise Review("引用的条款或章节不存在")
        if fact.execution:
            history = fact.execution
            if fact.kind != "测试" or history.at.tzinfo is None or history.at > datetime.now(UTC):
                raise Review("测试证据的时间或来源待核实")
    matrix = []
    for key, clause in clauses.items():
        matches = [
            x
            for x in source.facts
            if key in x.clauses
            and x.execution
            and x.execution.type == clause["type"]
            and x.execution.status != "未执行"
        ]
        outcomes = {x.execution.status for x in matches}
        if len(outcomes) > 1:
            raise Review("同一条款出现相互冲突的测试结论")
        status = ("据记录通过" if "通过" in outcomes else "记录未通过") if matches else "未验证"
        matrix.append(
            {
                **clause,
                "status": status,
                "source": "、".join(x.source + " / " + x.execution.case for x in matches)
                or "缺少对应运行记录",
                "facts": [x.id for x in matches],
            }
        )
    return source.facts, matrix


def chapter(job, title, position, facts, matrix):
    doc = word_base()
    doc.core_properties.title = job.fields["title"] + " " + title + "文档"
    doc.add_heading(job.fields["title"] + "　" + title + "文档", 0)
    doc.add_paragraph("项目版本　" + job.fields["version"])
    doc.add_paragraph("交付目录　" + "、".join(job.fields["chapters"]))
    doc.add_heading("项目说明", 1)
    doc.add_paragraph(job.fields["description"])
    doc.add_heading(title + "依据", 1)
    selected = [f for f in facts if title in f.chapters]
    if selected:
        for fact in selected:
            doc.add_heading(fact.id + "　" + fact.kind, 2)
            doc.add_paragraph(fact.value)
            doc.add_paragraph(
                "来源　" + fact.source + "　　对应条款　" + "、".join(fact.clauses), "Caption"
            )
            if fact.execution:
                doc.add_paragraph(
                    "记录时间　"
                    + fact.execution.at.isoformat()
                    + "　　观察结果　"
                    + fact.execution.observed
                )
    else:
        doc.add_paragraph("未提供该部分的可核实记录。本项待补充，当前未验证。")
    if title in ("需求", "测试", "验收"):
        doc.add_heading("合同条款核对", 1)
        for row in matrix:
            doc.add_paragraph(row["id"] + "　" + row["requirement"])
            doc.add_paragraph(row["basis"] + "　" + row["status"] + "　" + row["source"], "Caption")
    if title == "验收":
        doc.add_heading("未决事项", 1)
        outstanding = [r["id"] for r in matrix if r["status"] != "据记录通过"]
        doc.add_paragraph(
            ("需进一步核对的条款为 " + "、".join(outstanding) + "。")
            if outstanding
            else "未发现缺少运行记录的条款。"
        )
        doc.add_paragraph("本文件汇总所附记录，最终验收结论和签署由合同双方确认。")
    return doc_bytes(doc)


def produce(job):
    facts, matrix = verify(job)
    files = {}
    chapters = job.fields["chapters"]
    for i, title in enumerate(chapters, 1):
        files[f"{i:02}-{title}.docx"] = chapter(job, title, i, facts, matrix)
    if len(files) != len(chapters):
        raise Review("约定文档目录不完整")
    proof = {
        "matrix": matrix,
        "facts": [f.model_dump(mode="json") for f in facts],
        "contract": sha(job.files["contract"]),
        "chapters": chapters,
        "checks": ["合同条款覆盖", "章节清单", "版本一致", "证据引用"],
    }
    return Product([Output("项目验收文档.zip", "zip", archive(files))], proof, steps=len(files) + 3)


def index(t, job, evidence):
    if t.one("SELECT id FROM facts WHERE request_id=? AND version=?", job.rid, job.version):
        if t.one(
            "SELECT id FROM facts WHERE request_id=? AND version=? AND valid=0", job.rid, job.version
        ):
            raise Review("证据已失效，须指定补件")
        return
    for row in evidence["facts"]:
        key = uid("F-")
        t.insert(
            "facts",
            id=key,
            request_id=job.rid,
            version=job.version,
            key=row["id"],
            kind=row["kind"],
            payload=protect(t.cfg, key, pack(row)),
            origin=sha(job.files["facts"]),
            purpose="acceptance",
            valid=1,
        )
        linked = set(row["chapters"])
        if row["execution"]:
            linked.update(["需求", "测试", "验收"])
        for title in linked & set(job.fields["chapters"]):
            t.insert("citations", request_id=job.rid, chapter=title, fact_id=key, valid=1)
