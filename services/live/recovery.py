"""Encrypted, verified live snapshots. Restoring never replaces an active directory."""

import argparse
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from infra.ops import restore, take
from services.catalog import DAY
from services.db import now, pack
from services.live.orders import MIN_FREE
from services.live.runtime import connect


def recover(source, target):
    return restore(source, target, os.environ["YEZHOU_KEY_PATH"], live=True)


def verify(source):
    with tempfile.TemporaryDirectory(dir=source.parent) as temp:
        target = Path(temp) / "recovered"
        report = recover(source, target)
        if (target / "vault.key").exists():
            raise ValueError("恢复密钥不应写入数据目录")
        with closing(sqlite3.connect(target / "business.sqlite")) as con:
            if con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]:
                raise ValueError("恢复仍包含会话")
            report["orders"] = con.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            report["released"] = con.execute(
                "SELECT COUNT(*) FROM results WHERE status='active'"
            ).fetchone()[0]
        return report


def snapshot(db):
    folder = db.cfg.home / "snapshots"
    folder.mkdir(mode=0o700, exist_ok=True)
    with db.tx(False) as t:
        size = t.scalar("SELECT COALESCE(SUM(size),0) FROM blobs WHERE deleted IS NULL")
    if shutil.disk_usage(folder).free < MIN_FREE + 3 * (size + db.cfg.db.stat().st_size):
        raise OSError("空间不足，保留上次成功快照")
    started = now()
    dest = folder / f"live-{started}.zip"
    try:
        report = take(db, dest)
        report.update(verify(dest))
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    with db.tx() as t:
        t.execute(
            """INSERT INTO settings(key,value) VALUES ('snapshotAt',?)
              ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            (str(started),),
        )
        t.audit("snapshot", "system", "加密备份与独立恢复检查完成", trace=report["sha256"])
    # Rotate only after a successful restoration. Retain at most three snapshots.
    for previous in sorted(folder.glob("live-*.zip"), reverse=True)[3:]:
        previous.unlink()
    return report


def maintain(db):
    with db.tx(False) as t:
        last = int(t.scalar("SELECT value FROM settings WHERE key='snapshotAt'") or 0)
    if last + DAY > now():
        return
    try:
        snapshot(db)
    except Exception as exc:
        with db.tx() as t:
            t.ticket("snapshot", "备份或恢复检查失败，请检查容量与对象完整性", "admin")
            t.audit("snapshot", "system", "快照失败", type(exc).__name__)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "verify", "restore"])
    parser.add_argument("--source", type=Path)
    parser.add_argument("--target", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "backup":
        print(pack(snapshot(connect())))
    elif not args.source:
        parser.error("需要 --source 备份文件")
    elif args.action == "verify":
        print(pack(verify(args.source)))
    elif not args.target:
        parser.error("需要 --target 全新目录")
    else:
        recover(args.source, args.target)


if __name__ == "__main__":
    main()
