"""Run only pre-validated first-party files. Never fall back when isolation is selected."""

import base64
import json
import os
import subprocess
from pathlib import Path

from services.config import ROOT
from services.db import sha
from services.production.types import Review


def sandbox_command(mode):
    prefix = []
    path = "/usr/bin/bwrap"
    if mode == "wsl":
        if os.name != "nt":
            raise Review("指定的 WSL 隔离环境不可用")
        prefix = ["wsl.exe", "--distribution", "Ubuntu", "--cd", "/", "--exec"]
        # Optional local copy from Ubuntu's signed package cache. No executable is shipped.
        local = ROOT / "work/runner/unpacked/usr/bin/bwrap"
        if local.exists():
            if (
                sha(local.read_bytes())
                != "bf6cf3d4456665f5d80c14eb79a76e0ce87b39a0883e614a161658b4ec33492c"
            ):
                raise Review("本地演练隔离组件摘要不匹配")
            prefix[4] = str(local.parent)
            path = "./bwrap"
    elif mode != "linux" or os.name != "posix":
        raise Review("指定的试点隔离方式不可用")
    return [
        *prefix,
        "/usr/bin/prlimit",
        "--as=402653184",
        "--fsize=16777216",
        "--cpu=15",
        "--nofile=64",
        "--",
        path,
        "--unshare-all",
        "--new-session",
        "--die-with-parent",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv",
        "HOME",
        "/work",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--ro-bind",
        "/usr/bin/python3",
        "/usr/bin/python3",
        "--ro-bind",
        "/usr/lib",
        "/usr/lib",
        "--symlink",
        "usr/lib",
        "/lib",
        "--ro-bind",
        "/usr/lib64",
        "/usr/lib64",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/work",
        "--chdir",
        "/work",
        "/usr/bin/python3",
        "-I",
        "-B",
        "-S",
        "-c",
        Path(__file__).with_name("probe.py").read_text("utf8"),
    ]


def run_isolated(files, mode):
    from services.production.pilot import validate_bundle

    validate_bundle(files)
    cmd = sandbox_command(mode)
    data = json.dumps({k: base64.b64encode(v).decode("ascii") for k, v in files.items()}).encode()
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "LOCALAPPDATA", "USERPROFILE"}
    }
    try:
        result = subprocess.run(
            cmd,
            env=env,
            input=data,
            capture_output=True,
            timeout=32,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        report = json.loads(result.stdout)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise Review("隔离构建未通过，请检查运行环境和内置模板") from exc
    if not (
        report.get("digests") == {k: sha(v) for k, v in files.items()}
        and report.get("interfaces") == ["lo"]
        and report.get("capabilities") == 0
        and report.get("restart")
        and report.get("roleChecks")
    ):
        raise Review("隔离构建回执异常")
    return report
