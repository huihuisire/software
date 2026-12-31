"""Package the live build and locked contracts only. Exclude credentials, home, fixtures and demo SPA."""

import argparse
import io
import re
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def bundle(version, out, backend_only=False, *, tracked=False):
    if not re.fullmatch(r"[a-f0-9]{7,40}", version):
        raise ValueError("请记录源码版本")
    committed = (
        set(subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT, text=True).split("\0"))
        if tracked
        else None
    )
    names = [
        "services/**/*.py",
        "infra/migrations/*.sql",
        "infra/__init__.py",
        "infra/ops.py",
        "packages/contracts/*.json",
        "infra/live/*.service",
        "infra/live/*.socket",
        "infra/live/nginx.conf",
    ]
    if not backend_only:
        for path in ("index.html", "ops/index.html", "brand.svg"):
            if not (ROOT / "dist-live" / path).is_file():
                raise ValueError("请先构建生产页面")
        names.append("dist-live/**/*")
    with tarfile.open(out, "w:gz") as dest:
        for pattern in names:
            for path in sorted(ROOT.glob(pattern)):
                if not path.is_file() or path.is_symlink():
                    continue
                name = path.relative_to(ROOT).as_posix()
                if committed is not None and not name.startswith("dist-live/") and name not in committed:
                    raise ValueError("生产文件未受版本管理 " + name)
                if name in (
                    "services/api/demo.py",
                    "services/api/app.py",
                    "services/workflows/worker.py",
                    "services/runner/template/server.py",
                ):
                    continue
                if name.startswith("dist-live/") and not re.fullmatch(
                    r"dist-live/(?:(?:ops/)?index\.html|assets/[\w.-]+\.(?:js|css|woff2|svg)|brand\.svg|examples/(?:contract\.txt|facts\.json))",
                    name,
                ):
                    raise ValueError("意外构建文件 " + name)
                info = dest.gettarinfo(str(path), arcname=name)
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mode = 0o644
                dest.addfile(info, io.BytesIO(path.read_bytes()))
        info = tarfile.TarInfo("REVISION")
        info.size = len(version)
        dest.addfile(info, io.BytesIO(version.encode()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    parser.add_argument("out", type=Path)
    parser.add_argument("--backend-only", action="store_true")
    args = parser.parse_args()
    bundle(args.revision, args.out, args.backend_only)
