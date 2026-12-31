import io
import json
import re
import tempfile
import time
from pathlib import Path

from docx import Document

from infra.pdf_checks import checked_pdf
from services.config import ROOT, Settings
from services.db import sha
from services.production.manual import Job, produce
from services.references import snapshot


def run(dest: Path):
    with tempfile.TemporaryDirectory(prefix="yezhou-fixtures-") as folder:
        return _run(dest, Path(folder))


def _run(dest: Path, fixtures: Path):
    expected = json.loads((ROOT / "tests/fixtures/baseline.json").read_text("utf-8"))
    records = json.loads((ROOT / "tests/fixtures/manual_cases.json").read_text("utf8"))
    site = Settings.site.read_text("utf8")
    marker = 'const projects=["青竹改造","白露更新","山林优化"]'
    assert len(records) == len(expected["sampleTitles"]) == 20 and site.count(marker) == 1
    assert site.count("青竹工作台") == 1
    dest.mkdir(exist_ok=True, parents=True)
    samples = []
    distinct = set()
    for i, name in enumerate(expected["sampleTitles"], 1):
        # Local QA data only. The public API cannot provide a site, markup or script.
        projects = records[i - 1]
        assert len(projects) == 3 and sum("青竹" in x for x in projects) == 1
        assert all(re.fullmatch(r"[一-鿿]{2,12}", x) for x in [name, *projects])
        sample_page = site.replace(marker, "const projects=" + json.dumps(projects)).replace(
            "青竹工作台", name
        )
        path = fixtures / f"case-{i}.html"
        path.write_text(sample_page, encoding="utf8", newline="\n")
        job = Job(
            f"BENCH-{i:02d}",
            "manual",
            1,
            {
                "title": name,
                "version": f"V{1 + i // 10}.{i % 10}",
                "role": "项目管理员",
                "source": "自有测试站",
            },
            {"template": "page-1", "reference": snapshot("manual")},
            {},
            {},
            path,
        )
        sample = {"id": job.rid, "name": name, "firstPass": False}
        stamp = time.monotonic()
        stage = "生成"
        try:
            result = produce(job)
            stage = "采集证据"
            sample["fixture"] = sha(path.read_bytes())
            sample["screenshots"] = [s["digest"] for s in result.evidence["steps"]]
            assert len(set(sample["screenshots"])) == 3 and distinct.isdisjoint(sample["screenshots"])
            distinct.update(sample["screenshots"])
            assert sorted(o.kind for o in result.outputs) == expected["files"]
            assert [a["title"] for a in result.evidence["steps"]] == expected["manualPaths"]
            for o in result.outputs:
                stage = o.kind
                if o.kind == "pdf":
                    words = [
                        [name, "开始之前", "项目管理员", "操作目录", "查看统计第 4 页", "遇到问题"]
                    ] + [
                        [name, f"{k:02d} {title}", f"图 {k} {title}的操作界面", "核对结果"]
                        for k, title in enumerate(expected["manualPaths"], 1)
                    ]
                    with checked_pdf(o.data, words, job.rid):
                        pass
                else:
                    doc = Document(io.BytesIO(o.data))
                    assert len(doc.inline_shapes) == 3
                    assert [
                        p.text.split()[-1] for p in doc.paragraphs if p.style.name == "Heading 1"
                    ] == expected["manualPaths"]
                sample[o.kind] = sha(o.data)
                (dest / (job.rid + "." + o.kind)).write_bytes(o.data)
            sample.update(firstPass=True, cost=result.cost, pages=4)
        except Exception as e:  # noqa: BLE001 - retain every failed fixture, including renderer errors
            sample["failure"] = type(e).__name__
            sample["stage"] = stage
            sample["action"] = "转人工复核"
            print(job.rid, stage, type(e).__name__, str(e) if isinstance(e, AssertionError) else "")
        sample["seconds"] = round(time.monotonic() - stamp, 3)
        samples.append(sample)
        print(job.rid, sample["firstPass"], sample["seconds"], flush=True)
    score = sum(1 for s in samples if s["firstPass"])
    report = {
        "samples": samples,
        "firstPass": score,
        "total": len(samples),
        "gate": score >= 18,
        "template": "page-1",
        "fixture": "自有站三条固定路径、20 组脱敏名称、版本与独立项目数据",
        "distinctScreenshots": len(distinct),
        "model": "禁用",
        "external": False,
    }
    (dest / "manual.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
    if not report["gate"]:
        raise RuntimeError("未通过说明书技术门槛")
    return report


if __name__ == "__main__":
    run(ROOT / "output/benchmark")
