"""A test run is evidence only for its own contract clause and applicable change."""

import io
import json
from copy import deepcopy
from zipfile import ZipFile

import pytest
from docx import Document
from test_acceptance import FACTS, FIELDS, FILES

from services.config import Settings
from services.db import sha
from services.production.acceptance import produce
from services.production.types import Job, Review
from services.references import snapshot

CHANGE = "改为按项目编号查询"


def make_job(patch=None, change=None, *, legacy=False):
    obj = deepcopy(FACTS)
    run = obj["facts"][2]["execution"]
    run.update(patch or {})
    files = {k: v[1] for k, v in FILES.items()}
    files["facts"] = json.dumps(obj, ensure_ascii=False).encode()
    if change is not None:
        files["changes"] = ("版本：V1.0\nC1|功能|" + change).encode()
    return Job(
        "DOC-TEST",
        "acceptance",
        1,
        FIELDS,
        {} if legacy else {"reference": snapshot("acceptance")},
        files,
        {},
        Settings.site,
    )


def read_chapter(product, filename):
    with ZipFile(io.BytesIO(product.outputs[0].data)) as folder:
        doc = Document(io.BytesIO(folder.read(filename)))
    return "\n".join(p.text for p in doc.paragraphs)


def test_test_report_contains_observation_and_excludes_signatures():
    product = produce(make_job())
    record = read_chapter(product, "07-测试.docx")
    for value in (
        "DEMO-P01",
        "DEMO-C01",
        "T01",
        "记录状态",
        "2025-05-01T10:30:00+08:00",
        "环境",
        "输入",
        "预期",
        "观察",
        "测试基线",
        "未验证",
    ):
        assert value in record
    opinion = read_chapter(product, "08-验收.docx")
    assert "待核对条款　C2" in opinion and "正式验收时确认" in opinion
    assert "验收合格" not in opinion


def test_compact_evidence_and_its_citation_stay_together_without_linking_every_clause():
    product = produce(make_job())
    with ZipFile(io.BytesIO(product.outputs[0].data)) as folder:
        paragraphs = Document(io.BytesIO(folder.read("07-测试.docx"))).paragraphs
    run = next(i for i, p in enumerate(paragraphs) if "记录状态" in p.text)
    end = next(i for i, p in enumerate(paragraphs) if p.text.startswith("测试基线"))
    assert all(p.paragraph_format.keep_with_next for p in paragraphs[run - 2 : end])
    assert paragraphs[end].paragraph_format.keep_with_next is False
    for index, p in enumerate(paragraphs):
        if "据记录通过" in p.text or "未验证" in p.text:
            assert paragraphs[index - 1].paragraph_format.keep_with_next
            assert p.paragraph_format.keep_with_next is False


@pytest.mark.parametrize(
    ("patch", "why"),
    [
        ({"environment": None}, "缺少环境"),
        ({"expected": None}, "缺少预期"),
        ({"input": None}, "缺少输入"),
        ({"issue": "超时原因待核实"}, "存在未决问题"),
        ({"status": "未执行"}, "未执行"),
        ({"type": "性能"}, "缺少对应运行记录"),
        ({"against": {"C1": "另一合同"}}, "测试基线"),
    ],
)
def test_missing_evidence_stays_unverified(patch, why):
    product = produce(make_job(patch))
    row = product.evidence["matrix"][0]
    assert row["status"] == "未验证" and why in row["source"] and not row["facts"]
    assert "据记录通过" not in read_chapter(product, "08-验收.docx")


def test_current_contract_change_requires_explicit_test_basis_and_both_sources():
    old = produce(make_job(change=CHANGE))
    row = old.evidence["matrix"][0]
    assert row["status"] == "未验证" and "测试基线" in row["source"]
    assert row["original"]["requirement"] == "支持按名称查询项目"
    revised = make_job(
        {
            "input": "编号 Q01",
            "expected": "显示项目 Q01",
            "observed": "显示项目 Q01",
            "against": {"C1": CHANGE},
        },
        change=CHANGE,
    )
    facts = json.loads(revised.files["facts"])
    facts["facts"][2]["value"] = "按编号执行项目检索"
    revised.files["facts"] = json.dumps(facts).encode()
    product = produce(revised)
    assert product.evidence["changes"] == sha(revised.files["changes"])
    assert product.evidence["matrix"][0]["status"] == "据记录通过"
    record = read_chapter(product, "07-测试.docx")
    assert "合同第 2 行" in record and "变更第 2 行" in record and CHANGE in record


@pytest.mark.parametrize(
    "patch",
    [
        {"at": "2099-01-01T00:00:00+08:00"},
        {"at": "2025-01-01T12:00:00"},
        {"against": {"C2": "错误条款"}},
    ],
)
def test_misdated_or_mislinked_runs_are_returned_for_review(patch):
    with pytest.raises(Review):
        produce(make_job(patch))


def test_failures_are_kept_and_conflicting_statuses_are_blocked():
    job = make_job({"status": "失败", "issue": "结果数量错误"})
    product = produce(job)
    assert product.evidence["matrix"][0]["status"] == "记录未通过"
    assert "结果数量错误" in read_chapter(product, "07-测试.docx")
    facts = json.loads(job.files["facts"])
    facts["facts"].append({**FACTS["facts"][2], "id": "F8"})
    job.files["facts"] = json.dumps(facts).encode()
    with pytest.raises(Review, match="冲突"):
        produce(job)


def test_legacy_jobs_keep_their_content_layout():
    result = produce(make_job({"input": None, "environment": None, "expected": None}, legacy=True))
    assert result.evidence["matrix"][0]["status"] == "据记录通过"
    assert "测试基线" not in read_chapter(result, "07-测试.docx")
