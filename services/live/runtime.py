"""The live process must be provisioned explicitly. Never create a key on startup."""

import os
import stat
from pathlib import Path
from urllib.parse import urlsplit

from services.catalog import CATALOG, DAY
from services.db import Database, now, pack

SERVICES = ("manual", "software", "works", "acceptance", "app")


class LiveSettings:
    demo = False
    dsn = None
    site = None
    lease_seconds = 210
    keep_days = 30
    max_upload = 12 * 1024 * 1024

    def __init__(self):
        if os.getenv("YEZHOU_MODE") != "live" or os.getenv("YEZHOU_DEMO_DSN"):
            raise RuntimeError("请使用独立的生产配置")
        home = Path(os.environ["YEZHOU_HOME"])
        keyfile = Path(os.environ["YEZHOU_KEY_PATH"])
        self.origin = os.environ["YEZHOU_ORIGIN"]
        url = urlsplit(self.origin)
        if url.scheme != "https" or not url.hostname or self.origin != f"https://{url.hostname}":
            raise RuntimeError("须指定 HTTPS 来源")
        self.host = url.hostname
        if (
            not home.is_absolute()
            or home.is_symlink()
            or not home.is_dir()
            or home.stat().st_mode & 0o077
        ):
            raise RuntimeError("生产目录必须是已分配的专用私有目录")
        if (
            (home / "vault.key").exists()
            or keyfile.is_symlink()
            or not keyfile.is_absolute()
            or keyfile.resolve().is_relative_to(home.resolve())
        ):
            raise RuntimeError("生产密钥必须独立保管")
        info = keyfile.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o037 or info.st_size != 32:
            raise RuntimeError("请检查密钥文件权限或长度")
        self.key = keyfile.read_bytes()
        self.home = home.resolve()
        self.db = self.home / "business.sqlite"
        self.objects = self.home / "private"
        for area in ("original", "staging", "final"):
            (self.objects / area).mkdir(parents=True, exist_ok=True, mode=0o700)


def initialize():
    db = Database(LiveSettings())
    db.migrate()
    with db.tx() as t:
        t.execute("""CREATE TABLE IF NOT EXISTS live_credentials (
            account TEXT PRIMARY KEY REFERENCES accounts(id), verifier TEXT NOT NULL,
            last_step BIGINT NOT NULL DEFAULT -1, expires BIGINT, created BIGINT NOT NULL
        )""")
        t.execute("""CREATE TABLE IF NOT EXISTS live_receipts (
            event TEXT PRIMARY KEY REFERENCES case_events(id), version INTEGER NOT NULL,
            digest TEXT UNIQUE NOT NULL, input_digest TEXT NOT NULL, verified_at BIGINT NOT NULL
        )""")
        t.execute("""CREATE TABLE IF NOT EXISTS live_reviews (
            account TEXT NOT NULL, request_id TEXT NOT NULL, blob_id TEXT NOT NULL,
            digest TEXT NOT NULL, at BIGINT NOT NULL, PRIMARY KEY(account, request_id, blob_id)
        )""")
        t.execute("""CREATE TABLE IF NOT EXISTS live_resets (
            right_id TEXT PRIMARY KEY REFERENCES rights(id),
            digest TEXT UNIQUE NOT NULL, expires BIGINT NOT NULL
        )""")
        t.execute("""CREATE TABLE IF NOT EXISTS live_inquiries (
            digest TEXT PRIMARY KEY, service TEXT NOT NULL REFERENCES packages(id),
            channel TEXT NOT NULL, created BIGINT NOT NULL,
            order_id TEXT UNIQUE REFERENCES orders(id)
        )""")
        t.execute("CREATE INDEX IF NOT EXISTS live_inquiries_at ON live_inquiries(created)")
        if t.scalar(
            "SELECT COUNT(*) FROM accounts a LEFT JOIN live_credentials c ON c.account=a.id WHERE c.account IS NULL"
        ):
            raise RuntimeError("生产库存在非正式身份")
        for service in SERVICES:
            p = CATALOG[service]
            if t.one("SELECT id FROM packages WHERE id=?", service):
                continue
            t.insert(
                "packages",
                id=service,
                name=p["name"],
                sku=p["sku"],
                price=0,
                valid_until=now() + 365 * DAY,
                mode="review",
                shop="manual",
                allowlist="[]",
                daily=50,
                issue=1,
                deliver=1,
                dispatch=0,
                template="page-1",
                workflow="flow-1",
                rules="review-1",
                max_cost=0,
                max_steps=60,
                max_seconds=180,
            )
        for category in ("软件", "美术", "小说", "剧本"):
            t.execute(
                """INSERT INTO rules (id,agency,category,version,"authorization",checklist,valid_from,valid_until)
                  VALUES (?,?,?,'review-1',?,?,?,?) ON CONFLICT DO NOTHING""",
                (
                    category + "-review-1",
                    "按委托核对实际受理机构",
                    category,
                    "代办并代领/代办，本人领取",
                    pack(["原件", "权属", "授权", "申请人身份", "办理渠道"]),
                    now(),
                    now() + 365 * DAY,
                ),
            )
    return db


def connect():
    cfg = LiveSettings()
    if not cfg.db.is_file():
        raise RuntimeError("请先初始化独立生产数据库")
    db = Database(cfg)
    db.migrate()
    with db.tx(False) as t:
        if not t.one(
            "SELECT a.id FROM accounts a JOIN live_credentials l ON a.id=l.account WHERE a.role='admin' AND a.enabled=1 AND l.expires IS NULL"
        ):
            raise RuntimeError("尚未配置生产管理员")
    return db
