"""Run reproducible local checks and stamp the source code and output digests."""

import argparse
import os
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from infra.ops import source_id
from infra.verify import OUT, save
from manage import NPM
from services.config import ROOT
from services.db import sha

OUTPUTS = {
    "static": [
        "../dist/index.html",
        "../dist/ops/index.html",
        "../dist-live/index.html",
        "../dist-live/ops/index.html",
    ],
    "sqlite": ["report.xml"],
    "postgres": ["pg.xml"],
    "browser": [
        "playwright/flows/fields.json",
        "playwright/baseline.png",
        "playwright/flows/motion.jpg",
    ],
    "recovery": [f"rehearsal/{k}.json" for k in ("chain", "matrix", "recovery", "device", "sandbox")],
    "manual": ["benchmark/manual.json"],
    "examples": ["examples.json"],
    "office": ["office/report.json"],
    "load": ["load.json"],
    "board": [
        "board/report.json",
        "progress.json",
        "../docs/开发计划看板.html",
        "../docs/01-目标与开发计划.md",
    ],
}
PHASES = list(OUTPUTS)
FOLDERS = {"browser": "playwright", "manual": "benchmark", "recovery": "rehearsal", "board": "board"}


def command_groups(args):
    py = sys.executable
    lint = ["services", "infra", "tests", "manage.py"]
    test = ["-q", "--tb=short"]
    office = [py, "-m", "infra.documents"]
    if args.renderer:
        office += ["check", "--renderer", args.renderer]
    checks = {
        "static": [
            [py, "-m", "ruff", "check", *lint],
            [py, "-m", "ruff", "format", "--check", *lint],
            [NPM, "run", "check"],
            [NPM, "run", "build"],
            [NPM, "run", "build:live"],
        ],
        "sqlite": [[py, "-m", "pytest", *test, "--junitxml=output/report.xml"]],
        "postgres": [
            [py, "-m", "infra.postgres_check", str(args.pg_bin), *test, "--junitxml=output/pg.xml"]
        ],
        "browser": [[py, "manage.py", "verify"]],
        "recovery": [[py, "manage.py", "rehearse"]],
        "manual": [[py, "manage.py", "benchmark"]],
        "examples": [[py, "-m", "infra.examples"]],
        "office": [office],
        "load": [[py, "manage.py", "load"]],
        "board": [[py, "-m", "infra.progress"], [py, "-m", "infra.board"]],
    }
    if "postgres" in args.phases and not args.pg_bin:
        raise SystemExit("PostgreSQL 验收需要 --pg-bin 指定本机工具目录")
    return checks


def digests(phase):
    files = [(OUT / f).resolve() for f in OUTPUTS[phase]]
    if phase == "static":
        files.extend((ROOT / "dist/assets").glob("*"))
        files.extend((ROOT / "dist-live/assets").glob("*"))
    if phase == "examples":
        files.extend(p for p in (ROOT / "docs/演练样本").rglob("*") if p.is_file())
    if phase in FOLDERS:
        folder = OUT / FOLDERS[phase]
        files.extend(p for p in folder.rglob("*") if p.is_file())
    return {f.relative_to(ROOT).as_posix(): sha(f.read_bytes()) for f in sorted(set(files))}


def run(phase, commands):
    # Keep failed captures separate, without deleting earlier evidence.
    old = OUT / FOLDERS[phase] if phase in FOLDERS else None
    if old and old.exists():
        if old.resolve() != old or OUT.resolve() != OUT:
            raise RuntimeError("验收输出不能是符号链接")
        old.rename(old.with_name(old.name + "-" + str(time.time_ns())))
    start = time.monotonic()
    source = source_id()
    name = f"quality/{phase}.json"
    info = {
        "phase": phase,
        "source": source,
        "started": datetime.now(UTC).isoformat(),
        "passed": False,
        "platform": platform.system() + " " + platform.machine(),
        "python": platform.python_version(),
        "isolation": os.getenv("YEZHOU_ISOLATION", "builtin"),
    }
    save(name, info)
    print(phase, source, flush=True)
    for cmd in commands:
        subprocess.run(cmd, cwd=ROOT, check=True)
    if source_id() != source:
        raise RuntimeError("执行期间代码发生改变，请按最终版本复测")
    info.update(seconds=round(time.monotonic() - start, 3), passed=True, digests=digests(phase))
    print(save(name, info), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phases", nargs="+", choices=PHASES)
    parser.add_argument("--pg-bin", type=Path)
    parser.add_argument("--renderer", help="外部隔离转换后仅校验 DOCX 输出，指定实际转换工具")
    args = parser.parse_args()
    checks = command_groups(args)
    if os.getenv("YEZHOU_TEST_DSN"):
        raise SystemExit("请先移除外部测试 DSN，验收程序使用独立本地集群")
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        raise SystemExit("验收需要启用 Python 断言")
    for name in args.phases:
        run(name, checks[name])


if __name__ == "__main__":
    main()
