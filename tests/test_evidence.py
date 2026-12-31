import pytest

from infra.evidence import junit
from services.references import BOOK


def test_report_rejects_failed_or_incomplete_runs(tmp_path):
    file = tmp_path / "result.xml"
    text = '<testsuites><testsuite hostname="hidden" tests="1" errors="0" failures="0" skipped="0" time="0.3"><testcase classname="tests.test_a" name="test_one" time="0.2"/></testsuite></testsuites>'
    file.write_text(text, encoding="utf8")
    assert junit(file) == {"passed": 1, "seconds": 0.3, "cases": {"tests.test_a.test_one": 0.2}}
    for mutation in [
        ('skipped="0"', 'skipped="1"'),
        ('tests="1"', 'tests="2"'),
        ('time="0.2"/>', 'time="0.2"><failure/></testcase>'),
    ]:
        file.write_text(text.replace(*mutation), encoding="utf8")
        with pytest.raises(ValueError, match="验收不通过"):
            junit(file)


def test_example_inputs_and_download_guards(monkeypatch):
    from infra import evidence
    from infra.examples import EXPECTED, read_file, samples

    monkeypatch.setattr(evidence, "source_id", lambda: "source")
    orders, inputs = samples()
    assert {row["service"] for row in inputs} == {
        "manual",
        "software",
        "works",
        "acceptance",
        "app",
        "pilot",
    }
    assert len({o["child"] for o in orders}) == 11
    cases = []
    for i, (folder, (service, kinds)) in enumerate(EXPECTED.items(), 1):
        cases.append(
            {
                "id": f"SAMPLE-{i:02}",
                "request": f"request-{i}",
                "stage": "issued" if service in ("software", "works") else "ready",
                "directory": folder,
                "duplicateSuppressed": True,
                "outputs": [{"kind": k, "otherAccountHttp": 404, "sha256": "a" * 64} for k in kinds],
            }
        )
        if service in ("software", "works"):
            cases[-1]["inspection"] = {"customerHttp": 403, "edition": BOOK["version"]}
            if service == "software":
                cases[-1]["inspection"].update(程序=2, 文档=2)
    report = {"source": "source", "external": False, "cases": cases, "mismatches": 0}
    assert evidence.example_checks(report) == {"orders": 11, "results": 14}
    software = cases[1]
    valid = software.pop("inspection")
    with pytest.raises(ValueError, match="内部登记核对包"):
        evidence.example_checks(report)
    for changed in [{"customerHttp": 200}, {"edition": "obsolete"}, {"程序": 1}, {"文档": 0}]:
        software["inspection"] = {**valid, **changed}
        with pytest.raises(ValueError, match="验收不通过"):
            evidence.example_checks(report)
    software["inspection"] = valid
    assert evidence.example_checks(report) == {"orders": 11, "results": 14}
    cases[-1]["outputs"][0]["otherAccountHttp"] = 200
    with pytest.raises(ValueError, match="验收不通过"):
        evidence.example_checks(report)
    with pytest.raises(ValueError, match="路径"):
        read_file(evidence.ROOT / "docs/演练样本", "../01-目标与开发计划.md")
