"""Offline local runbook commands. No deployment or external transport."""

import hashlib
import hmac
import json
import os
import platform
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

from services.api.commerce import reconcile as ledger
from services.config import ROOT, Settings
from services.db import Database, now, pack, sha
from services.security import seal, unseal
from services.storage import cleanup as expire

ARCHIVE_VERSION = 1
EXCLUDE = {
    "__pycache__",
    "node_modules",
    ".venv",
    ".git",
    ".pytest_cache",
    ".ruff_cache",
    "work",
    "output",
    "outputs",
}


def take(db, target):
    """Serialize the WAL-consistent DB and exactly its referenced private objects."""
    if db.postgres:
        raise ValueError("本命令仅用于本地 SQLite 演练，PostgreSQL 需单独备份并验证恢复")
    target = Path(target).resolve()
    if target.exists():
        raise FileExistsError("请使用新的备份路径")
    target.parent.mkdir(parents=True, exist_ok=True)
    started = now()
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        root = Path(tmp)
        archive = root / "snapshot.zip"
        manifest = {"version": ARCHIVE_VERSION, "created": started, "files": {}}
        if not db.cfg.demo:
            manifest["mode"] = "live"
        with db.tx() as t, ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=1) as z:
            source = db.connect()
            copy = sqlite3.connect(root / "snapshot.sqlite")
            try:
                source.backup(copy)
                copy.commit()
            finally:
                copy.close()
                source.close()
            raw = seal(db.cfg, "backup", (root / "snapshot.sqlite").read_bytes())
            manifest["files"]["business.sealed"] = sha(raw)
            z.writestr("business.sealed", raw)
            for b in t.all("SELECT area,id FROM blobs WHERE deleted IS NULL"):
                name = b["area"] + "/" + b["id"]
                data = (db.cfg.objects / name).read_bytes()
                z.writestr("private/" + name, data)
                manifest["files"]["private/" + name] = sha(data)
            raw = pack(manifest).encode()
            z.writestr("manifest.json", raw)
            z.writestr("signature", hmac.digest(db.cfg.key, raw, "sha256"))
        with archive.open("rb") as stored:
            digest = hashlib.file_digest(stored, "sha256").hexdigest()
            os.fsync(stored.fileno())
        archive.chmod(0o600)
        archive.rename(target)
    return {
        "snapshot": target.name,
        "created": started,
        "objects": len(manifest["files"]) - 1,
        "durationMs": now() - started,
        "sha256": digest,
    }


def restore(source, target, key_path=None, *, live=False):
    if not source or not target:
        raise ValueError("请指定 --source 备份文件与 --target 全新目录")
    target = Path(target).resolve()
    if target.exists():
        raise FileExistsError("恢复目标必须是不存在的新目录")
    if live and not key_path:
        raise ValueError("生产恢复须指定独立保管的密钥")
    key = Path(key_path or (Path(os.environ.get("YEZHOU_HOME", ROOT / "work/demo")) / "vault.key"))
    secret = key.read_bytes()
    started = now()
    with ZipFile(source, "r") as z:
        raw = z.read("manifest.json")
        if not hmac.compare_digest(z.read("signature"), hmac.digest(secret, raw, "sha256")):
            raise ValueError("密钥或备份签名不匹配")
        manifest = json.loads(raw)
        if manifest.get("mode", "demo") != ("live" if live else "demo"):
            raise ValueError("快照运行环境不符")
        if manifest["version"] != ARCHIVE_VERSION:
            raise ValueError("不支持的快照版本")
        names = set(manifest["files"]) | {"manifest.json", "signature"}
        if (
            "business.sealed" not in names
            or set(z.namelist()) != names
            or len(z.namelist()) != len(names)
        ):
            raise ValueError("备份文件缺失、重复或含未知成员")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            home = Path(tmp) / "verified"
            home.mkdir(mode=0o700)
            if live:
                cfg = SimpleNamespace(
                    key=secret,
                    home=home,
                    db=home / "business.sqlite",
                    objects=home / "private",
                    dsn=None,
                    demo=False,
                )
                for area in ("original", "staging", "final"):
                    (cfg.objects / area).mkdir(parents=True, mode=0o700)
            else:
                with os.fdopen(
                    os.open(home / "vault.key", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
                ) as k:
                    k.write(secret)
                cfg = Settings(home)
            for name, digest in manifest["files"].items():
                data = z.read(name)
                if sha(data) != digest:
                    raise ValueError("备份文件摘要不符")
                if name == "business.sealed":
                    cfg.db.write_bytes(unseal(cfg, "backup", data))
                else:
                    file = (home / name).resolve()
                    if not file.is_relative_to(cfg.objects):
                        raise ValueError("备份文件路径异常")
                    file.write_bytes(data)
            db = Database(cfg)
            with db.tx() as t:
                if t.scalar("PRAGMA integrity_check") != "ok" or t.all("PRAGMA foreign_key_check"):
                    raise ValueError("数据库一致性检查失败")
                if t.scalar(
                    "SELECT value FROM settings WHERE key=?", "live-key" if live else "demo-key"
                ) != sha(secret):
                    raise ValueError("对象密钥不匹配")
                for b in t.all("SELECT * FROM blobs WHERE deleted IS NULL"):
                    ciphertext = (cfg.objects / b["area"] / b["id"]).read_bytes()
                    if (
                        sha(unseal(cfg, f"{b['request_id']}/{b['area']}/{b['id']}", ciphertext))
                        != b["digest"]
                    ):
                        raise ValueError("原始对象恢复失败")
                if live:
                    t.execute("DELETE FROM settings WHERE key IN ('worker','snapshotAt')")
                    t.execute("DELETE FROM live_reviews")
                    if t.scalar("SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_resets'"):
                        t.execute("DELETE FROM live_resets")
                    t.execute("""UPDATE accounts SET enabled=0,factor=NULL,epoch=epoch+1 WHERE role='admin' AND
                          id IN (SELECT account FROM live_credentials WHERE expires IS NOT NULL)""")
                t.execute("DELETE FROM sessions")
                t.execute("DELETE FROM challenges")
                t.execute("DELETE FROM throttles")
                t.execute(
                    """UPDATE runs SET token=NULL,lease=CASE WHEN lease<? THEN lease ELSE ? END
                          WHERE state='working'""",
                    (manifest["created"], manifest["created"]),
                )
                t.audit("restore", "system", "快照恢复并撤销会话")
            if live:
                cfg.db.chmod(0o600)
            home.rename(target)
    report = {
        "durationMs": now() - started,
        "snapshotAt": manifest["created"],
        "objects": len(manifest["files"]) - 1,
        "verified": True,
        "sessionsRevoked": True,
    }
    print(pack(report))
    return report


def backup(db, args):
    path = args.target or db.cfg.home / "backups" / f"backup-{now()}.zip"
    print(pack(take(db, path)))


def reconcile(db, args):
    with db.tx() as t:
        print(pack(ledger(t, "local", "命令行对账")))


def cleanup(db, args):
    with db.tx() as t:
        print(pack({"expired": expire(t)}))


ROOT_FILES = {
    "README.md",
    "manage.py",
    "pyproject.toml",
    "uv.lock",
    "package.json",
    "package-lock.json",
    "vite.config.ts",
    "tsconfig.json",
    ".python-version",
    ".node-version",
    ".env.example",
    ".gitattributes",
    ".gitignore",
}
SOURCE_FOLDERS = {"apps", "services", "packages", "infra", "docs", "tests", "dist", ".github"}
EXTENSIONS = {
    ".py",
    ".sql",
    ".json",
    ".ts",
    ".tsx",
    ".js",
    ".md",
    ".txt",
    ".yml",
    ".css",
    ".html",
    ".svg",
    ".png",
    ".jpg",
    ".pdf",
    ".docx",
}


def distributable(name):
    path = PurePosixPath(name)
    if name in ROOT_FILES or name in {
        "infra/android_sample/AndroidManifest.xml",
        "infra/android_sample/MainActivity.java",
    }:
        return True
    return (
        len(path.parts) > 1
        and path.parts[0] in SOURCE_FOLDERS
        and path.as_posix() == name
        and ".." not in path.parts
        and ":" not in name
        and "\\" not in name
        and not set(path.parts) & EXCLUDE
        and not any(part.startswith(".") for part in path.parts[1:])
        and path.name.lower() not in ("access.json", "vault.key", "credentials.json", "secrets.json")
        and path.suffix.lower() in EXTENSIONS
    )


def sources():
    for name in sorted(ROOT_FILES):
        file = ROOT / name
        if file.is_symlink():
            raise ValueError("发布入口不允许符号链接")
        yield file
    for name in sorted(SOURCE_FOLDERS):
        for file in sorted((ROOT / name).rglob("*")):
            if not file.is_file() or not distributable(file.relative_to(ROOT).as_posix()):
                continue
            if file.is_symlink() or file.resolve() != file:
                raise ValueError("发布目录不允许链接到其他文件")
            yield file


def source_id(names=None):
    if names is None:
        names = {
            f.relative_to(ROOT).as_posix(): sha(f.read_bytes())
            for f in sources()
            if f.relative_to(ROOT).parts[0] not in ("docs", "dist", "README.md")
        }
    code = {
        path: value
        for path, value in names.items()
        if not path.startswith(("docs/", "dist/")) and path != "README.md"
    }
    return sha(pack(code).encode())[:16]


def verify_release(file):
    with ZipFile(file) as z:
        names = z.namelist()
        if len(set(names)) != len(names) or "BUILD.json" not in names or z.testzip():
            raise ValueError("发布包结构损坏")
        meta = json.loads(z.read("BUILD.json"))
        files = meta["files"]
        if (
            set(names) != set(files) | {"BUILD.json"}
            or sha(pack(files).encode())[:16] != meta["build"]
            or source_id(files) != meta["source"]
        ):
            raise ValueError("发布清单不一致")
        for name, digest in files.items():
            if not distributable(name):
                raise ValueError("发布包包含非交付文件")
            if sha(z.read(name)) != digest:
                raise ValueError("发布包摘要不一致")
        from services.catalog import CATALOG

        if (
            meta["external"] is not False
            or meta["mode"] != "local-demo"
            or meta["model"] != "disabled"
            or set(meta["services"]) != set(CATALOG)
            or any(
                item["dispatch"] is not False
                or item["mode"] != "internal"
                or item["firstPaidOrder"] is not None
                or item["sku"] != CATALOG[key]["sku"]
                for key, item in meta["services"].items()
            )
        ):
            raise ValueError("未获生产发布授权")
    return meta


def release(db, args):
    if not all((ROOT / path).is_file() for path in ("dist/index.html", "dist/ops/index.html")):
        raise RuntimeError("请先构建两套前端")
    names = {str(f.relative_to(ROOT).as_posix()): sha(f.read_bytes()) for f in sources()}
    build = sha(pack(names).encode())[:16]
    destination = ROOT / "release"
    destination.mkdir(exist_ok=True)
    file = destination / f"yezhou-{build}.zip"
    from services.catalog import CATALOG

    manifest = {
        "build": build,
        "source": source_id(names),
        "created": datetime.now(UTC).isoformat(),
        "platform": platform.system(),
        "python": platform.python_version(),
        "schema": [n for n in names if n.startswith("infra/migrations/")],
        "mode": "local-demo",
        "external": False,
        "model": "disabled",
        "production": "未授权，禁止放量",
        "services": {
            key: {"sku": item["sku"], "mode": "internal", "dispatch": False, "firstPaidOrder": None}
            for key, item in CATALOG.items()
        },
        "budget": {"modelCents": 0, "compute": "未计价", "operations": "无实单数据"},
        "rollback": "保留前版目录与密钥，停止新单并恢复到已验证快照。详见运行手册。",
        "files": names,
    }
    # Never include runtime settings, authorization material or private data.
    with ZipFile(file, "w", ZIP_DEFLATED) as z:
        for name in names:
            z.write(ROOT / name, name)
        z.writestr("BUILD.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    verify_release(file)
    (destination / "SHA256SUMS").write_text(sha(file.read_bytes()) + "  " + file.name + "\n", "utf8")
    print(pack({"build": build, "files": len(names), "path": str(file), "external": False}))
    return file
