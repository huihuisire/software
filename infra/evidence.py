"""Validate full local gates and copy only selected synthetic evidence into documentation."""

import argparse
import json
import re
import shutil
from collections import Counter

from defusedxml.ElementTree import parse

from infra.examples import EXPECTED
from infra.ops import source_id
from infra.quality import PHASES, digests
from infra.verify import OUT
from infra.visual import WIDTHS
from services.catalog import CATALOG
from services.config import ROOT
from services.db import sha
from services.references import BOOK

DEST = ROOT / "docs/验收"
FLOWS = "playwright/flows/"
JSON_REPORTS = [
    "benchmark/manual.json",
    "load.json",
    "examples.json",
    "office/report.json",
    "playwright/contrast.json",
    FLOWS + "fields.json",
    "board/report.json",
    "progress.json",
    *[f"rehearsal/{name}.json" for name in ("chain", "device", "matrix", "recovery", "sandbox")],
]
ILLUSTRATIONS = [
    "rehearsal/chain/chain.jpg",
    "playwright/baseline.png",
    "playwright/first/overview.jpg",
    "playwright/baseline/1440-service-1.png",
    "playwright/baseline/360-service-1.png",
    *[
        FLOWS + f"contact-{k}.jpg"
        for k in ("input", "attachments", "ready", "dashboard", "review", "recovery", "deploy")
    ],
    *[
        FLOWS + k
        for k in (
            "motion.jpg",
            "390-manual-ready.png",
            "360-missing.png",
            "1440-queue-dashboard.png",
            "1440-help-dashboard.png",
            "360-finance-focus.png",
            "360-consult.png",
            "360-quick-selected.png",
            "390-quick-quote.png",
            "768-topics-dashboard.png",
            "1440-topic-drafts.png",
            "360-pilot-scope.png",
            "390-pilot-quote.png",
            "1440-pilot-handoff.png",
            "360-attribution.png",
            "1440-attribution.png",
            "390-work-agreement.png",
            "360-market-count.png",
            "360-references.png",
            "1440-references.png",
            "360-market-comparison.png",
            "1440-market-comparison.png",
            "360-dispatch-dashboard.png",
            "360-sign.png",
            "390-wrong-identity.png",
            "collation.jpg",
            "390-collation.png",
            "1440-collation.png",
            "360-reflow.png",
            "1440-reflow.png",
            "390-filing.png",
            "1440-filing.png",
            "390-software-tech.png",
            "360-development-proof.png",
            "360-correction-notice.png",
            "1440-correction-notice.png",
            "390-correction-task.png",
            "360-operations-input.png",
            "390-operations-attachments.png",
            "768-operations-confirm.png",
            "1440-operations-review.png",
        )
    ],
    *[
        FLOWS + f"motion-{flow}-{frame}.png"
        for flow in ("hero", "step", "timeline", "drawer", "add-operation")
        for frame in ("start", "middle", "end")
    ],
    *[f"rehearsal/mobile-{n}.png" for n in (1, 2, 3, 4)],
    *[f"office/{kind}.jpg" for kind in ("manual", "native", "chapters", "uploadPdf", "uploadWord")],
    *[f"office/{kind}-{n}.jpg" for kind in ("manual", "native") for n in range(1, 5)],
    "benchmark/BENCH-01.docx",
    "benchmark/BENCH-01.pdf",
    "board/overview.jpg",
]


def read(name):
    return json.loads((OUT / name).read_text("utf8"))


def ensure(result, name):
    if not result:
        raise ValueError("验收不通过 " + name)


def junit(path):
    suite = parse(path).getroot().find("testsuite")
    ensure(suite is not None and int(suite.attrib["tests"]) > 0, path.name)
    for key in ("errors", "failures", "skipped"):
        ensure(int(suite.attrib[key]) == 0, path.name + " " + key)
    results = {}
    for case in suite.iter("testcase"):
        key = case.attrib["classname"] + "." + case.attrib["name"]
        ensure(
            key not in results
            and not any(case.find(k) is not None for k in ("failure", "error", "skipped")),
            key,
        )
        results[key] = float(case.attrib["time"])
    ensure(len(results) == int(suite.attrib["tests"]), path.name + " 测试计数")
    return {"passed": len(results), "seconds": float(suite.attrib["time"]), "cases": results}


def example_checks(report):
    cases = report["cases"]
    ensure(
        report["source"] == source_id()
        and report["external"] is False
        and report["mismatches"] == 0
        and len({case["request"] for case in cases}) == len(cases) == len(EXPECTED)
        and [case["directory"] for case in cases] == list(EXPECTED),
        "演练样本和订单",
    )
    for i, case in enumerate(cases, 1):
        service, kinds = EXPECTED[case["directory"]]
        stage = "issued" if service in ("software", "works") else "ready"
        if service in ("software", "works"):
            inspection = case.get("inspection")
            ensure(
                isinstance(inspection, dict)
                and inspection.get("customerHttp") == 403
                and inspection.get("edition") == BOOK["version"],
                "内部登记核对包",
            )
            if service == "software":
                ensure(
                    inspection.get("程序") == 2 and inspection.get("文档") == 2, "登记核对稿页码及原序"
                )
        ensure(
            case["duplicateSuppressed"]
            and case["id"] == f"SAMPLE-{i:02}"
            and case["stage"] == stage
            and sorted(o["kind"] for o in case["outputs"]) == kinds
            and all(
                o["otherAccountHttp"] == 404 and re.fullmatch(r"[a-f0-9]{64}", o["sha256"])
                for o in case["outputs"]
            ),
            case["directory"],
        )
    return {"orders": len(cases), "results": sum(len(case["outputs"]) for case in cases)}


def checks():
    tests = {"SQLite": junit(OUT / "report.xml"), "PostgreSQL": junit(OUT / "pg.xml")}
    expected = {k for k in tests["SQLite"]["cases"] if not k.startswith("tests.test_backup.")}
    ensure(set(tests["PostgreSQL"]["cases"]) == expected, "两个数据库的测试范围")
    load = read("load.json")
    ensure(
        load["gate"]
        and load["concurrency"] == 20
        and load["duration"] >= 600
        and load["p95ms"] <= 500
        and load["errorRate"] < 0.01
        and load["requests"] >= 12000,
        "10 分钟并发",
    )
    benchmark = read("benchmark/manual.json")
    office = read("office/report.json")
    ensure(
        benchmark["gate"]
        and benchmark["total"] == 20
        and benchmark["firstPass"] >= 18
        and not benchmark["external"],
        "说明书样本",
    )
    ensure(
        office["docxCount"] == 29
        and office["pages"]
        == {
            "manual": 80,
            "chapters": 8,
            "native": 80,
            "uploadWord": 9,
            "uploadPdf": 9,
        },
        "独立排版",
    )
    rendered = {r["sample"]: r for r in office["results"]}
    uploaded = rendered["UPLOAD"]
    for kind, filename in [
        ("docx", "UPLOAD.docx"),
        ("uploadWord", "pdf/UPLOAD.pdf"),
        ("uploadPdf", "UPLOAD.pdf"),
    ]:
        digest = uploaded[kind] if kind == "docx" else uploaded[kind]["sha256"]
        ensure(digest == sha((OUT / "office" / filename).read_bytes()), "八项操作 " + kind)
    screenshots = set()
    shortcuts = set()
    for sample in benchmark["samples"]:
        sid = sample["id"]
        ensure(re.fullmatch(r"BENCH-(0[1-9]|1\d|20)", sid) and sid not in shortcuts, sid)
        shortcuts.add(sid)
        for kind in ("docx", "pdf"):
            ensure(
                sample[kind] == sha((OUT / f"benchmark/{sid}.{kind}").read_bytes()), "说明书文件 " + sid
            )
        ensure(
            sample["docx"] == rendered[sid]["docx"]
            and sample["pdf"] == rendered[sid]["native"]["sha256"],
            "文档版本 " + sid,
        )
        screenshots.update(sample["screenshots"])
    ensure(len(shortcuts) == 20 and len(screenshots) == 60, "三路径截图与批次")
    matrix = read("rehearsal/matrix.json")
    ensure(set(matrix["summary"]) == set(CATALOG), "服务清单")
    for name, row in matrix["summary"].items():
        cases = matrix["cases"][name]
        ensure(
            row["passed"] > 0
            and row["blocked"] > 0
            and row["mismatches"] == 0
            and not row["ramp"]
            and row["cases"] == len(cases)
            and all(c["expected"] == c["observed"] and c["matched"] for c in cases),
            name,
        )
    chain = read("rehearsal/chain.json")
    ensure(
        chain["history"] == ["interrupted", "succeeded"]
        and chain["recoveredMs"] < 300000
        and chain["otherAccountHttp"] == chain["prematureHttp"] == 404
        and chain["reconciliationIssues"] == chain["rightsAfterRefund"] == 0
        and len(chain["downloadEvents"]) == 2
        and set(chain["files"]) == {"docx", "pdf"},
        "首单链路",
    )
    recovery = read("rehearsal/recovery.json")
    ensure(
        recovery["activeSetsAfterReplay"] == 1
        and recovery["oldSessionRejected"]
        and recovery["otherAccountRejected"]
        and recovery["restoration"]["verified"]
        and 0 <= recovery["pointAgeMs"] <= 900000
        and 0 <= recovery["toQueryAndDownloadMs"] <= 7200000,
        "恢复与回滚",
    )
    sandbox = read("rehearsal/sandbox.json")
    ensure(
        set(sandbox) == {"任务看板", "客户跟进", "库存管理"}
        and all(
            row.get("interfaces") == ["lo"]
            and row.get("capabilities") == 0
            and row["restart"]
            and row["roleChecks"]
            and row["verifiedSource"]
            and not row["externalCode"]
            for row in sandbox.values()
        ),
        "隔离模板构建",
    )
    ensure(
        read("rehearsal/device.json")["digests"]
        == [sha((OUT / f"rehearsal/mobile-{i}.png").read_bytes()) for i in range(1, 5)],
        "设备采集",
    )
    fields = read(FLOWS + "fields.json")
    ensure(
        any(
            x["service"] == "manual" and x.get("order") == [1, 4, 3] and x["supplement"] == 2
            for x in fields
        ),
        "操作换序与指定补件",
    )
    ensure(
        any(x.get("agreement") and x.get("shortIntroBlocked") and x.get("countChecked") for x in fields),
        "作品协议与市场资料范围",
    )
    ensure(
        any(x.get("quote") and x.get("withdrawn") and x.get("explicit") for x in fields),
        "试点核价与撤回",
    )
    ensure(
        any(
            x.get("filing")
            and x.get("conditionalProof") == 3
            and x.get("noticeDeadline")
            and x.get("discardConfirmed")
            for x in fields
        ),
        "登记条件原件及补正通知",
    )
    ensure(
        set(x["service"] for x in fields) == set(CATALOG)
        and all(
            set(x.get("keys", []))
            <= {
                "id",
                "name",
                "stage",
                "service",
                "test",
                "notice",
                "updated",
                "timeline",
                "markets",
                "results",
                "task",
            }
            for x in fields
        ),
        "客户公开字段",
    )
    files = list((OUT / "playwright").rglob("*.png"))
    ensure(not any(re.match(r"(failure|debug)-", p.name) for p in files), "失败截图未隔离")
    contrast = read("playwright/contrast.json")["ratios"]
    ensure(len(contrast) >= 20 and min(contrast.values()) >= 4.5, "文字对比度")
    for width in WIDTHS:
        for page in (
            "manual",
            "software",
            "art",
            "novel",
            "script",
            "acceptance",
            "markets",
            "tasks",
            "stock",
            "leads",
        ):
            for step in ("input", "ready", "review"):
                name = FLOWS + f"{width}-{page}-{step}.png"
                ensure((OUT / name).is_file(), name)
    for name in ILLUSTRATIONS:
        ensure((OUT / name).is_file(), name)
    return tests, {
        "examples": example_checks(read("examples.json")),
        "screens": len(files),
        "widths": WIDTHS,
        "byService": dict(Counter(r["service"] for r in fields)),
        "minContrast": min(contrast.values()),
        "documentPages": sum(office["pages"].values()),
        "matrix": matrix["summary"],
        "recoveredMs": chain["recoveredMs"],
        "loadP95ms": load["p95ms"],
        "loadErrors": load["errors"],
    }


def gather(archive=False):
    source = source_id()
    logs = []
    for phase in PHASES:
        row = read(f"quality/{phase}.json")
        ensure(row["passed"] and row["phase"] == phase and row["source"] == source, phase + " 源码标识")
        ensure(row.pop("digests") == digests(phase), phase + " 结果摘要")
        logs.append(row)
    tests, result = checks()
    result.update(
        source=source, external=False, phases=logs, tests={k: v["passed"] for k, v in tests.items()}
    )
    plan = read("progress.json")
    ensure(
        sum(row["accepted"] for row in plan["batches"]) == read("board/report.json")["accepted"],
        "计划与看板",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not archive:
        return result
    ensure(DEST.resolve() == DEST, "证据目录")
    DEST.mkdir(parents=True, exist_ok=True)
    for name in JSON_REPORTS + ILLUSTRATIONS:
        target = DEST / name
        ensure(target.resolve() == target, name)
        if name.endswith(".json"):
            payload = (OUT / name).read_text("utf8")
            ensure(
                not re.search(
                    r"(?i)YZ-[a-z0-9_-]{20,}|Bearer [a-zA-Z0-9_-]{20,}|demoOtp|demoFactor", payload
                ),
                name,
            )
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(OUT / name, target)
    for name, data in (("tests", tests), ("summary", result)):
        path = DEST / (name + ".json")
        ensure(path.resolve() == path, name)
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n"
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", action="store_true")
    gather(parser.parse_args().archive)
