"""演练进程仅接受本地数据目录。外部服务需单独实现并授权。"""

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass
class Settings:
    home: Path = field(default_factory=lambda: ROOT / "work" / "demo")
    dsn: str | None = field(default=None, repr=False)
    lease_seconds: int = 90
    demo: bool = True
    site: Path = ROOT / "services" / "runner" / "site.html"
    max_upload: int = 12 * 1024 * 1024
    keep_days: int = 30
    key: bytes = field(init=False, repr=False)

    def __post_init__(self):
        if not self.demo:
            raise RuntimeError("尚未授权生产环境")
        if self.dsn:
            from psycopg.conninfo import conninfo_to_dict, make_conninfo

            options = conninfo_to_dict(self.dsn)
            local = {"127.0.0.1", "::1"}
            host = options.get("host")
            if (
                host not in (*local, "localhost")
                or "service" in options
                or options.get("hostaddr", "127.0.0.1") not in local
            ):
                raise ValueError("演练数据库仅允许本机地址，请显式指定 127.0.0.1 或 ::1")
            options.setdefault("hostaddr", "::1" if host == "::1" else "127.0.0.1")
            self.dsn = make_conninfo(**options)
        self.home = self.home.resolve()
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = self.home / "business.sqlite"
        path = self.home / "vault.key"
        if not path.exists():
            if self.db.exists():
                raise RuntimeError("密钥缺失，请从备份恢复")
            try:
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                    f.write(secrets.token_bytes(32))
            except FileExistsError:
                pass
        self.key = path.read_bytes()
        if len(self.key) != 32:
            raise RuntimeError("请检查演练密钥")
        self.objects = self.home / "private"
        for area in ("original", "staging", "final", "pilot"):
            (self.objects / area).mkdir(parents=True, exist_ok=True, mode=0o700)

    @classmethod
    def local(cls):
        if os.getenv("YEZHOU_MODE", "demo") != "demo":
            raise RuntimeError("生产授权与渠道未配置，拒绝加载演练账号")
        return cls(Path(os.getenv("YEZHOU_HOME", ROOT / "work" / "demo")), os.getenv("YEZHOU_DEMO_DSN"))
