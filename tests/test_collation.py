"""Synthetic, private A4 copies for the software registration review desk."""

import io
import json
from zipfile import ZipFile

from test_registration import DOC, PROGRAM, SOFT_FILES, emit, request

from infra.pdf_checks import checked_pdf
from services.db import sha


def review_zip(api, rid):
    path = "/ops/requests/" + rid
    row = api.get(path, "复核")
    assert row["state"] == "case" and not row["candidates"]
    record = row["runs"][0]
    assert record["versions"]["tool"] == row["policy"]["collation"] == "a4-demo-2"
    zip_id = record["evidence"]["artifacts"][0]["file"]
    inspect = path + "/files/" + zip_id
    action = {"reason": "核对程序及文档的页序"}
    for actor in ("甲", "乙", "客服", "营销"):
        api.post(inspect, action, actor, 403)
    raw = api.request("POST", inspect, "复核", 200, binary=True, json=action)
    assert "原始程序" not in str(api.get("/me/requests/" + rid))
    assert "collation" not in str(api.get("/me/requests/" + rid))
    api.get("/me/results/" + zip_id + "/download", "甲", 404)
    with ZipFile(io.BytesIO(raw)) as z:
        index = json.loads(z.read("对照索引.json"))
        assert index["collation"] == record["evidence"]["collation"]
        assert "row_0 =" not in str(index)
        return index, {name: z.read(name) for name in z.namelist()}


def test_reviewer_has_real_pages_and_customer_receives_only_issued_record(api):
    rid = request(api)
    index, files = review_zip(api, rid)
    summaries = index["collation"]["documents"]
    assert [(x["kind"], x["lines"], x["total"], x["selected"]) for x in summaries] == [
        ("程序", 92, 2, 2),
        ("文档", 4, 1, 1),
    ]
    for entry in summaries:
        key = entry["kind"]
        pdf = files[entry["name"]]
        assert sha(pdf) == entry["digest"]
        expected = (
            [
                ["青竹", "V1.0", "原页 1 / 2", "row_0 = 0", "row_47 = 47"],
                ["原页 2 / 2", "row_48 = 48", "row_89 = 89"],
            ]
            if key == "程序"
            else [["青竹", "V1.0", "打开系统。", "原页 1 / 1"]]
        )
        with checked_pdf(pdf, expected, key) as rendered:
            assert len(rendered) == entry["selected"]
        source = (PROGRAM if key == "程序" else DOC).splitlines()
        for page in index[key]:
            data = files[f"{key}/{page['page']:04d}.txt"]
            assert page["digest"] == sha(data)
            assert data.decode() == "\n".join(source[page["from"] - 1 : page["to"]])
    for kind in ("submitted", "accepted", "issued"):
        emit(api, rid, kind)
    api.release(rid)
    me = api.get("/me/requests/" + rid)
    assert [r["kind"] for r in me["results"]] == ["certificate"]
    assert "collation" not in str(me) and "核对稿" not in str(me)


def test_original_page_numbers_boundaries_and_text_only_zip(api):
    source = io.BytesIO()
    header = "名称：青竹\n版本：V1.0\n"
    first = (
        header + "    <button>文本 & 标签</button>\n" + "\n".join(f"source_{n}" for n in range(4, 1501))
    )
    second = "\n".join(f"source_{n}" for n in range(1501, 3501))
    with ZipFile(source, "w") as z:
        z.writestr("B.py", second)
        z.writestr("a.txt", first)
    rid = request(api, files={**SOFT_FILES, "program": ("源程序.zip", source.getvalue())})
    index, files = review_zip(api, rid)
    summary = index["collation"]["documents"][0]
    assert (
        summary["total"] == 70 and summary["selected"] == 60 and summary["ranges"] == [[1, 30], [41, 70]]
    )
    assert [(x["file"], x["from"], x["to"]) for x in index["sourceIndex"]] == [
        ("a.txt", 1, 1500),
        ("B.py", 1501, 3500),
    ]
    assert "程序/0031.txt" not in files
    assert files["程序/0001.txt"].decode().splitlines()[2] == "    <button>文本 & 标签</button>"
    pages = [*range(1, 31), *range(41, 71)]
    required = [[f"原页 {n} / 70", f"source_{n * 50}"] for n in pages]
    required[0].append("<button>文本 & 标签</button>")
    with checked_pdf(files[summary["name"]], required, "原页") as rendered:
        assert len(rendered) == 60


def test_overlong_and_unreadable_input_goes_to_review_without_partial_files(api):
    for key, text in [
        ("program", PROGRAM + "\n" + "x" * 20000),
        ("document", DOC + "\n" + "\n" * 60 + "\n尾页"),
    ]:
        rid = request(api, files={**SOFT_FILES, key: ("原始.txt", text.encode())})
        row = api.get("/ops/requests/" + rid, "复核")
        assert row["state"] == "exception" and not row["candidates"]
        assert all(f["area"] == "original" for f in row["files"])
        assert row["runs"][0]["attempts"] == 1
        emit(api, rid, "submitted", 409)


def test_historical_input_keeps_text_format_and_unknown_profile_is_blocked():
    import pytest
    from test_registration import SOFT

    from services.config import Settings
    from services.production.registration import produce
    from services.production.types import Job, Review

    job = Job(
        "HISTORIC",
        "software",
        1,
        SOFT,
        {"rule": {"id": "软件-demo-1"}},
        {k: item[1] for k, item in SOFT_FILES.items()},
        {k: item[0] for k, item in SOFT_FILES.items()},
        Settings.site,
    )
    legacy = produce(job)
    assert not legacy.outputs and "collation" not in legacy.evidence
    with ZipFile(io.BytesIO(legacy.internal[0].data)) as z:
        assert "程序/0001.txt" in z.namelist()
        assert not any(name.endswith(".pdf") for name in z.namelist())
    job.policy["collation"] = "unknown-format"
    with pytest.raises(Review, match="排版规则"):
        produce(job)


def test_correction_and_retry_retire_previous_packets_immediately(api):
    from test_registration import receipt

    rid = request(api)
    path = "/ops/requests/" + rid

    def packets():
        return [f["id"] for f in api.get(path, "复核")["files"] if f["slot"] == "collation"]

    def retired(file):
        assert file not in packets()
        api.post(path + "/files/" + file, {"reason": "核对历史文件隔离"}, "复核", 404)

    (original,) = packets()
    emit(api, rid, "submitted")
    emit(api, rid, "accepted")
    api.post(path + "/receipts", {**receipt(rid, "correction"), "slot": "document"}, "复核")
    task = api.get("/me/requests/" + rid)["task"]
    replacement = (DOC + "\n补正后的原文。").encode()
    updated = api.upload(rid, "document", "文档.txt", replacement, task["id"])
    api.post("/me/tasks/" + task["id"] + "/complete", {"file": updated["file"]})
    retired(original)
    assert packets() == []
    api.run()
    retired(original)
    (corrected,) = packets()
    index, files = review_zip(api, rid)
    assert index["inputVersion"] == 2 and index["digests"]["document"] == sha(replacement)
    assert files["文档/0001.txt"] == replacement
    with checked_pdf(files["文档/核对稿.pdf"], [["输入 v2", "补正后的原文。"]], "补正后版本"):
        pass
    api.post(path + "/retry", {"reason": "重新核对分页"}, "复核")
    retired(corrected)
    assert packets() == []
    api.run()
    retired(original)
    retired(corrected)
    assert len(packets()) == 1 and "核对稿" not in str(api.get("/me/requests/" + rid))


def test_works_packets_also_follow_latest_run(api):
    from test_registration import work

    rid = request(api, "works", *work("小说"))
    path = "/ops/requests/" + rid
    file = next(f for f in api.get(path, "复核")["files"] if f["slot"] == "collation")
    api.post(path + "/retry", {"reason": "重新核对章节"}, "复核")
    api.post(path + "/files/" + file["id"], {"reason": "核对旧包隔离"}, "管理员", 404)
    api.run()
    assert file not in api.get(path, "复核")["files"]


def test_pdf_verifier_rejects_changed_lines_and_input_version(monkeypatch):
    import pytest
    from test_registration import SOFT

    from services.config import Settings
    from services.production import collation
    from services.production.registration import paginate
    from services.production.types import Job, Review
    from services.runner.browser import browser

    job = Job("SAMPLE", "software", 1, SOFT, {}, {}, {}, Settings.site)
    pages = paginate(["第一行", "", "    第三行"], 50)
    original = collation.sheet
    with browser() as engine:
        tab = engine.new_page(offline=True, java_script_enabled=False)
        for find, replace, reason in (
            ("<b>2</b>", "<b>3</b>", "行号"),
            ("原文第 1 至 3 行", "原文第 1 至 2 行", "标题"),
            ("输入 v1", "输入 v2", "版本"),
            ("第三行", "第四行", "正文"),
        ):

            def altered(*args, find=find, replace=replace):
                return original(*args).replace(find, replace)

            monkeypatch.setattr(collation, "sheet", altered)
            with pytest.raises(Review, match=reason):
                collation.render(tab, job, "程序", pages, 1)


def test_docx_text_can_be_collated_but_omitted_headers_cannot(api):
    from docx import Document

    document = Document()
    for line in DOC.splitlines():
        document.add_paragraph(line)

    def submit_document():
        content = io.BytesIO()
        document.save(content)
        return request(api, files={**SOFT_FILES, "document": ("说明.docx", content.getvalue())})

    index, files = review_zip(api, submit_document())
    assert files["文档/0001.txt"] == DOC.encode()
    assert index["collation"]["documents"][1]["lines"] == 4
    document.sections[0].header.paragraphs[0].text = "版本：V2.0"
    row = api.get("/ops/requests/" + submit_document(), "复核")
    assert row["state"] == "exception" and "复杂排版" in row["runs"][0]["error"]
    assert not any(f["slot"] == "collation" for f in row["files"])


def test_long_source_lines_keep_sensitive_information_checks():
    from services.security import sensitive

    assert sensitive("    地址 = 'demo+notes@sample.example'  ")
    assert sensitive("示例" * 20000 + " = name.last@local.invalid")
    assert not sensitive("a" * 100000)


def test_line_iterator_preserves_original_breaks_and_all_page_boundaries():
    import pytest

    from services.production.registration import original_lines, paginate
    from services.production.types import Review

    for raw in ["", "结尾", "\n", "\r\n", "甲\n\n\r\n乙\u2028丙\x1c丁\r\n", "甲\r乙\n丙\u2029"]:
        assert list(original_lines(raw)) == raw.splitlines()
    with pytest.raises(Review):
        paginate(iter(()), 50)
    for size in (30, 50):
        for n in (1, 29, 30, 31, 59, 60, 61, 62, 90):
            lines = [str(x) for x in range(n * size - 3)]
            items = paginate(iter(lines), size)
            expected = list(range(1, n + 1))
            assert [x["page"] for x in items] == (
                expected if n <= 60 else expected[:30] + expected[-30:]
            )
            assert items[-1]["to"] == len(lines)
            for item in items:
                assert item["text"] == "\n".join(lines[item["from"] - 1 : item["to"]])


def test_checklist_flags_blank_and_partial_pages_without_filling_in_content(api):
    lines = PROGRAM.splitlines()
    lines[12] = "   "
    raw = "\n".join(lines)
    rid = request(api, files={**SOFT_FILES, "program": ("原程序.txt", raw.encode())})
    index, files = review_zip(api, rid)
    code, manual = index["collation"]["documents"]
    assert code["attention"] == [
        {"page": 1, "lines": 50, "nonempty": 49},
        {"page": 2, "lines": 42, "nonempty": 42},
    ]
    assert manual["attention"] == [{"page": 1, "lines": 4, "nonempty": 4}]
    notes = files["内部核对清单.txt"]
    assert sha(notes) == index["reviewChecklist"]["digest"]
    assert index["reference"]["version"] in notes.decode()
    assert "程序原页 1" in notes.decode() and "不推定尾页例外" in notes.decode()
    assert files["程序/0001.txt"].decode().split("\n")[12] == "   "
    assert "内部核对" not in str(api.get("/me/requests/" + rid))
