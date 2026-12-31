"""The supplementary copy never changes the input, original copy or customer rights."""

import io
import json
from itertools import batched
from zipfile import ZipFile

import pytest
from test_collation import review_zip
from test_registration import DOC, SOFT_FILES, emit, request

from infra.pdf_checks import checked_pdf
from services.db import sha
from services.production import collation
from services.production.reflow import Reflow, SkipReflow


@pytest.mark.parametrize("size", [30, 50])
def test_edges_near_and_far_preserve_order_trailing_blanks_and_offsets(size):
    for n in [1, 2, 30, 59, 60, 61, 62, 121, 499]:
        rows = ["", " "]
        for i in range(n * size + min(5, n)):
            rows.append(f"  第{i + 1}项。")
            if i % 7 == 0:
                rows.append("\t ")
        rows.extend(["", " "])
        plan = Reflow(size, offset=4)
        for group in batched(rows, size):
            plan.observe(group)
        count, items = plan.propose()
        assert count == n and len(plan.first) <= 60 and len(plan.last) <= 61
        assert [item["page"] for item in items] == [k for k in range(1, n + 1) if k <= 30 or k > n - 30]
        assert items[0]["from"] == 5 and items[-1]["to"] == len(rows) + 4
        previous = None
        for item in items:
            if previous and previous["page"] + 1 == item["page"]:
                assert previous["to"] + 1 == item["from"]
            group = rows[item["from"] - 5 : item["to"] - 4]
            assert item["text"] == "\n".join(group)
            assert sum(bool(row.strip()) for row in group) == item["nonempty"] >= size
            previous = item


def test_sparse_or_short_content_never_silently_drops_rows():
    for rows in [["x"] * 49, ["x", *([" "] * 55), *(["y"] * 49)], ["a" * 12001] + ["b"] * 49]:
        trial = Reflow(50)
        for group in batched(rows, 50):
            trial.observe(group)
        with pytest.raises(SkipReflow):
            trial.propose()


def material():
    program = ["# 名称：青竹", "# 版本：V1.0", *(f"    entry_{i} = {i}" for i in range(99))]
    program[25:25] = ["   ", "", ""]
    program.extend(["", " "])
    prose = ["目录", "", *(f"正文段落 {i}。" for i in range(60)), "", " "]
    prefix = DOC.splitlines()[:3]
    files = {
        **SOFT_FILES,
        "program": ("原稿.txt", "\r\n".join(program).encode()),
        "document": ("说明.txt", "\n".join([*prefix, *prose]).encode()),
    }
    return files, {"程序": (program, 0), "文档": (prose, 3)}


def test_bonus_copy_includes_only_original_text_and_stays_internal(api):
    files, originals = material()
    rid = request(api, files=files)
    index, archive = review_zip(api, rid)
    for doc in index["collation"]["documents"]:
        kind = doc["kind"]
        source, offset = originals[kind]
        plan = doc["reflow"]
        assert doc["total"] == 3 and doc["attention"]
        assert plan["total"] == plan["selected"] == 2
        assert plan["ranges"] == [[1, 2]]
        assert plan["nonempty"] == sum(bool(r.strip()) for r in source)
        assert sha(archive[plan["name"]]) == plan["digest"]
        assert len(index[kind]) == 3 and plan["name"] != doc["name"]
        assert archive[f"{kind}/0001.txt"].decode() == "\n".join(source[: doc["perPage"]])
        assert "另附非空行试排稿" in archive["内部核对清单.txt"].decode()
        words = []
        at = offset + 1
        for page in plan["pages"]:
            assert page["from"] == at and "text" not in page
            rows = source[at - offset - 1 : page["to"] - offset]
            assert sha("\n".join(rows).encode()) == page["digest"]
            assert sum(bool(r.strip()) for r in rows) == page["nonempty"] >= doc["perPage"]
            words.append(
                [
                    "内部试排",
                    f"第 {page['page']} 页",
                    f"试排页 {page['page']} / 2",
                    f"非空 {page['nonempty']} 行",
                ]
            )
            at = page["to"] + 1
        assert at == len(source) + offset + 1
        with checked_pdf(archive[plan["name"]], words, "试排") as pdf:
            assert len(pdf) == 2
    for event in ("submitted", "accepted", "issued"):
        emit(api, rid, event)
    api.release(rid)
    mine = api.get("/me/requests/" + rid)
    assert "试排" not in str(mine) and "reflow" not in str(mine)
    assert [item["kind"] for item in mine["results"]] == ["certificate"]


def test_skip_for_forced_break_unknown_contents_and_overflow(api):
    files, _ = material()
    files["program"] = ("原稿.txt", files["program"][1].replace(b"entry_4 = 4\r\n", b"entry_4 = 4\f", 1))
    files["document"] = ("无目录.txt", DOC.encode())
    index, archive = review_zip(api, request(api, files=files))
    code, doc = index["collation"]["documents"]
    assert "分页符" in code["reflow"]["reason"] and "目录" in doc["reflow"]["reason"]
    assert not any("试排" in name for name in archive)
    index, archive = review_zip(api, request(api))
    code, doc = index["collation"]["documents"]
    assert "容纳" in code["reflow"]["reason"]
    assert code["attention"] and code["name"] in archive


def test_optional_pdf_content_mismatch_is_not_misreported_as_layout_overflow(api, monkeypatch):
    original = collation.sheet

    def changed(job, kind, item, *args):
        markup = original(job, kind, item, *args)
        return markup.replace("entry_0", "entry_X") if "nonempty" in item else markup

    monkeypatch.setattr(collation, "sheet", changed)
    rid = request(api, files=material()[0])
    row = api.get("/ops/requests/" + rid, "复核")
    assert row["state"] == "exception" and "正文" in row["runs"][0]["error"]
    assert all(f["area"] == "original" for f in row["files"])
    emit(api, rid, "submitted", 409)


def test_existing_v2_order_retries_keep_their_packet_and_conditions(api, monkeypatch):
    from services.api import requests

    with monkeypatch.context() as patch:
        patch.setattr(requests, "SOFTWARE_COLLATION", "a4-demo-2")
        rid = request(api, files=material()[0])
    path = "/ops/requests/" + rid
    api.post(path + "/retry", {"reason": "验证锁定的第二版原件"}, "复核")
    api.run()
    row = api.get(path, "复核")
    assert row["state"] == "case" and row["runs"][0]["versions"]["tool"] == "a4-demo-2"
    ev = row["runs"][0]["evidence"]
    assert ev["filing"] and all("reflow" not in doc for doc in ev["collation"]["documents"])
    file = ev["artifacts"][0]["file"]
    data = api.request(
        "POST", path + "/files/" + file, "复核", 200, binary=True, json={"reason": "核实旧页序"}
    )
    with ZipFile(io.BytesIO(data)) as archive:
        assert not any("试排" in name for name in archive.namelist())
        assert json.loads(archive.read("对照索引.json"))["collation"] == ev["collation"]
    emit(api, rid, "submitted")


def test_merged_line_labels_still_require_distinct_printed_rows(monkeypatch):
    from types import SimpleNamespace

    # The same text "56" can mean either a solitary row 56 or separate rows 5 and 6.
    boxes = [(71, 710, 75, 716), (71, 694, 75, 700)]
    text = SimpleNamespace(
        get_text_bounded=lambda **kwargs: "56",
        count_chars=lambda: 2,
        get_charbox=lambda index: boxes[index],
    )
    monkeypatch.setattr(collation.pdf_api, "FPDFText_GetUnicode", lambda tp, i: ord("56"[i]))
    monkeypatch.setattr(collation.pdf_api, "FPDFText_IsGenerated", lambda tp, i: 0)
    assert collation.matches_numbers(text, 735, ["5", "6"])
    assert not collation.matches_numbers(text, 735, ["5", "7"])
    boxes[0] = (67, 694, 70, 700)
    assert not collation.matches_numbers(text, 735, ["5", "6"])
    boxes[0] = (67, 690, 70, 696)
    assert not collation.matches_numbers(text, 735, ["5", "6"])


def test_no_extra_for_exact_pages_word_or_break_before_contents(api):
    from docx import Document

    files, originals = material()
    rows = [row for row in originals["程序"][0] if row.strip()][:100]
    files["program"] = ("程序.txt", "\n".join(rows).encode())
    source = files["document"][1].decode()
    word = Document()
    for para in source.splitlines():
        word.add_paragraph(para)
    output = io.BytesIO()
    word.save(output)
    for name, raw, reason in [
        ("演练.docx", output.getvalue(), "Word"),
        ("分页.txt", source.replace("目录", "\f\n目录", 1).encode(), "分页符"),
    ]:
        rid = request(api, files={**files, "document": (name, raw)})
        index, archive = review_zip(api, rid)
        program, doc = index["collation"]["documents"]
        assert not program["attention"] and "reflow" not in program
        assert reason in doc["reflow"]["reason"]
        assert all("试排" not in name for name in archive)
