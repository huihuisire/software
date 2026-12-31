"""Short transactions, single-writer lock for trade and workflow state changes."""

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from services.config import ROOT, Settings


def now():
    return time.time_ns() // 1_000_000


def uid(prefix=""):
    return prefix + secrets.token_hex(10)


def pack(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha(data: bytes):
    return hashlib.sha256(data).hexdigest()


class Transaction:
    def __init__(self, db, connection):
        self.db = db
        self.conn = connection
        self.cfg = db.cfg
        self.rollback_files: list[Path] = []
        self.delete_after_commit: list[Path] = []

    def execute(self, sql, args=()):
        if self.db.postgres:
            sql = sql.replace("?", "%s")
        return self.conn.execute(sql, args)

    def one(self, sql, *args):
        row = self.execute(sql, args).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql, *args):
        return [dict(row) for row in self.execute(sql, args).fetchall()]

    def scalar(self, sql, *args):
        row = self.one(sql, *args)
        return next(iter(row.values())) if row else None

    def insert(self, table, **values):
        # Only static, internal identifiers are accepted by callers.
        columns = ",".join(f'"{column}"' for column in values)
        markers = ",".join("?" for _ in values)
        self.execute(f"INSERT INTO {table} ({columns}) VALUES ({markers})", tuple(values.values()))
        return values

    def audit(self, ref, actor, action, reason="", trace=None):
        self.insert(
            "audit", id=uid(), ref=ref, actor=actor, action=action, reason=reason, at=now(), trace=trace
        )

    def cancel_runs(self, rid):
        ts = now()
        self.execute(
            """UPDATE attempts SET status='cancelled',finished=? WHERE status='working'
                     AND run_id IN (SELECT id FROM runs WHERE request_id=? AND state='working')""",
            (ts, rid),
        )
        self.execute(
            """UPDATE runs SET state='cancelled',token=NULL,lease=NULL,finished=?
                     WHERE request_id=? AND state IN ('working','queued','retry')""",
            (ts, rid),
        )

    def ticket(self, ref, kind, owner="reviewer"):
        self.execute(
            "INSERT INTO tickets (id,ref,kind,owner,state,created) VALUES (?,?,?,?,'open',?) ON CONFLICT DO NOTHING",
            (uid("T-"), ref, kind, owner, now()),
        )

    def event(self, kind, ref, version=0, channel="", *, suffix=""):
        key = f"{kind}:{ref}:{version}:{channel}:{suffix}"
        self.execute(
            """INSERT INTO events (id,dedup,kind,ref,version,channel,status,available,created)
                     VALUES (?,?,?,?,?,?,'pending',?,?) ON CONFLICT(dedup) DO NOTHING""",
            (uid("E-"), key, kind, ref, version, channel, now(), now()),
        )


class Database:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.postgres = bool(cfg.dsn)
        self.actor = None

    def connect(self):
        if self.postgres:
            import psycopg
            from psycopg.rows import dict_row

            return psycopg.connect(self.cfg.dsn, row_factory=dict_row, connect_timeout=5)
        conn = sqlite3.connect(self.cfg.db, timeout=20, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=20000")
        return conn

    @contextmanager
    def tx(self, write=True):
        conn = self.connect()
        tx = Transaction(self, conn)
        try:
            if self.postgres:
                if write:
                    conn.execute("SELECT pg_advisory_xact_lock(78004842)")
                else:
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            else:
                if not write:
                    conn.execute("PRAGMA query_only=ON")
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if self.actor:
                from services.security import require

                actor = self.actor
                require(
                    tx.one(
                        """SELECT s.digest FROM sessions s JOIN accounts a ON s.account=a.id
                         WHERE s.digest=? AND s.expires>? AND a.id=? AND a.role=? AND a.enabled=1 AND a.epoch=s.epoch""",
                        actor.token,
                        now(),
                        actor.id,
                        actor.role,
                    ),
                    "登录已失效，请重新登录",
                    401,
                )
            yield tx
            conn.commit()
        except BaseException:
            conn.rollback()
            for file in tx.rollback_files:
                file.unlink(missing_ok=True)
            raise
        finally:
            conn.close()
        for file in tx.delete_after_commit:
            file.unlink(missing_ok=True)

    def migrate(self):
        if not self.postgres:
            conn = self.connect()
            conn.execute("PRAGMA journal_mode=WAL")
            conn.close()
        with self.tx() as tx:
            tx.execute(
                "CREATE TABLE IF NOT EXISTS migrations (version TEXT PRIMARY KEY, checksum TEXT NOT NULL, at BIGINT NOT NULL)"
            )
            key_name = "demo-key" if self.cfg.demo else "live-key"
            if tx.scalar("SELECT COUNT(*) FROM migrations") and not tx.one(
                "SELECT key FROM settings WHERE key=?", key_name
            ):
                raise RuntimeError("禁止不同运行环境混用同一数据库")
            for file in sorted((ROOT / "infra/migrations").glob("*.sql")):
                source = file.read_text("utf-8")
                digest = sha(source.encode())
                old = tx.scalar("SELECT checksum FROM migrations WHERE version=?", file.name)
                if old:
                    if old != digest:
                        raise RuntimeError(f"已应用的迁移被改动 {file.name}")
                    continue
                for statement in source.split(";"):
                    if statement.strip():
                        # Legacy 002 is checksummed in existing SQLite databases.
                        if self.postgres and file.name == "002_verticals.sql":
                            statement = statement.replace(" authorization TEXT", ' "authorization" TEXT')
                        tx.execute(statement)
                if file.name == "003_retention.sql":
                    from services.security import protect

                    for task in tx.all("SELECT id,content FROM tasks WHERE content IS NOT NULL"):
                        sealed = protect(self.cfg, "task/" + task["id"], task["content"])
                        tx.execute("UPDATE tasks SET content=? WHERE id=?", (sealed, task["id"]))
                tx.insert("migrations", version=file.name, checksum=digest, at=now())
            fingerprint = sha(self.cfg.key)
            stored = tx.scalar("SELECT value FROM settings WHERE key=?", key_name)
            if stored and fingerprint != stored:
                raise RuntimeError("数据目录与数据库密钥不匹配")
            if not stored:
                tx.insert("settings", key=key_name, value=fingerprint)
