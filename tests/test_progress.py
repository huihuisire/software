import pytest

from infra.progress import BOARD, summarize, tasks


def test_plan_dependencies_and_missing_effort():
    items, sheet = tasks()
    assert BOARD.read_text("utf8") == sheet
    assert len(items) == 60
    assert sum(bool(t["external"]) for t in items) == 10
    records = {
        t["id"]: {"humanEdited": False, "firstPass": True, "modelCents": 0, "decisionMinutes": 0}
        for t in items[:6]
    }
    records[items[0]["id"]]["firstPass"] = False
    records[items[2]["id"]]["humanEdited"] = True
    report = summarize(items, records)
    first = report["batches"][0]["effort"]
    assert first["humanEdited"] == {"measured": 6, "value": 1}
    assert first["firstPass"]["value"] == 5 / 6
    assert first["modelCents"]["value"] == 0
    assert first["elapsedSeconds"]["value"] is None
    assert report["batches"][1]["effort"]["humanEdited"]["value"] is None
    with pytest.raises(ValueError):
        summarize(items, {"X99": {}})
    with pytest.raises(ValueError):
        summarize(items, {"A01": {"modelCents": -1}})
