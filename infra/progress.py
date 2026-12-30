"""Read the development checklist and optionally aggregate explicitly recorded effort."""

import argparse
import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from services.config import ROOT

PLAN = ROOT / "docs/01-目标与开发计划.md"
BOARD = ROOT / "docs/开发计划看板.html"
DEFAULT_LOG = ROOT / "work/engineering.json"
TASK = re.compile(r"^- \[([ x])\] \*\*([AFB]\d\d)　(.+?)\*\*")


class Effort(BaseModel):
    """One cumulative record for a task. An absent measurement is unknown."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    humanEdited: bool | None = None
    decisionMinutes: float | None = Field(default=None, ge=0)
    repeatQuestions: int | None = Field(default=None, ge=0)
    firstPass: bool | None = None
    rework: int | None = Field(default=None, ge=0)
    modelCents: int | None = Field(default=None, ge=0)
    elapsedSeconds: float | None = Field(default=None, ge=0)


def tasks():
    checklist = {}
    stage = 0
    for line in PLAN.read_text("utf8").splitlines():
        if match := re.match(r"^### S(\d\d)　", line):
            stage = int(match[1])
        if match := TASK.match(line):
            mark, key, title = match.groups()
            if key in checklist:
                raise ValueError("重复任务 " + key)
            checklist[key] = (title, stage, mark == "x")
    source = BOARD.read_text("utf8")
    before, data = source.split("const data=", 1)
    board, end = json.JSONDecoder().raw_decode(data)
    seen = set()
    for task in board["tasks"]:
        key = task["id"]
        if key in seen or key not in checklist or (task["name"], task["stage"]) != checklist[key][:2]:
            raise ValueError("看板与任务清单不一致 " + key)
        if not set(task["deps"]) <= seen:
            raise ValueError("前置任务标识或排序不正确 " + key)
        seen.add(key)
        task["local"] = checklist[key][2]
    expected = {f"{role}{num:02}" for role in "ABF" for num in range(1, 21)}
    if (
        seen != expected
        or seen != set(checklist)
        or any(sum(t["stage"] == n for t in board["tasks"]) != 6 for n in range(1, 11))
    ):
        raise ValueError("需要 10 批共 60 个已知编号")
    content = before + "const data=" + json.dumps(board, ensure_ascii=False) + data[end:]
    return board["tasks"], content


def summarize(data, records):
    if not isinstance(records, dict) or not set(records) <= {row["id"] for row in data}:
        raise ValueError("投入记录必须以有效任务编号为键")
    known = {k: Effort.model_validate(v).model_dump() for k, v in records.items()}
    results = []
    for batch in range(1, 11):
        group = [t for t in data if t["stage"] == batch]
        totals = {}
        for field in Effort.model_fields:
            values = [known.get(t["id"], {}).get(field) for t in group]
            n = sum(v is not None for v in values)
            value = None
            if n == len(group):
                value = sum(values) / n if field == "firstPass" else sum(values)
            totals[field] = {"measured": n, "value": value}
        results.append(
            {
                "batch": f"S{batch:02}",
                "tasks": [t["id"] for t in group],
                "accepted": sum(t["local"] for t in group),
                "externalChecks": [t["id"] for t in group if t["external"]],
                "effort": totals,
            }
        )
    return {
        "scope": "仅计显式登记的研发投入。缺测记为空，完整批次汇总总量，firstPass 为一次通过率。经营费用和本机测试时长不计入研发投入。",
        "batches": results,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sync", action="store_true", help="同步清单与看板的技术验收状态")
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    args = parser.parse_args()
    data, content = tasks()
    records = json.loads(args.log.read_text("utf8")) if args.log.is_file() else {}
    report = summarize(data, records)
    if args.sync:
        BOARD.write_text(content, encoding="utf8", newline="\n")
    if BOARD.read_text("utf8") != content:
        raise SystemExit("看板状态与计划有差异，请运行 uv run python -m infra.progress --sync")
    output = ROOT / "output/progress.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(output)
    for row in report["batches"]:
        print(row["batch"], row["accepted"], "/ 6", " ".join(row["tasks"]))


if __name__ == "__main__":
    main()
