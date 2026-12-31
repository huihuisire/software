import sys
from pathlib import Path

import pytest

import manage
from services.config import Settings


def test_server_keeps_idle_connections_past_client_pool_expiry(tmp_path, monkeypatch):
    import httpx
    import uvicorn

    timeouts = []
    monkeypatch.setattr(
        uvicorn.Server, "run", lambda server: timeouts.append(server.config.timeout_keep_alive)
    )
    manage.serve(Settings(tmp_path / "demo"), 0, workers=False)
    assert len(timeouts) == 1 and timeouts[0] > httpx.Limits().keepalive_expiry


def test_lock_prevents_duplicate_start_and_clean(tmp_path, monkeypatch):
    target = tmp_path / "work/demo"
    cfg = Settings(target)
    monkeypatch.setattr(manage, "ROOT", tmp_path)
    monkeypatch.setenv("YEZHOU_HOME", str(target))
    monkeypatch.setattr(sys, "argv", ["manage.py", "clean", "--yes"])
    with manage.instance_lock(cfg.home):
        with pytest.raises(RuntimeError, match="运行"):
            manage.serve(cfg, 8321)
        with pytest.raises(RuntimeError, match="运行"):
            manage.main()
        assert not (target / "stop").exists()
        assert (target / "vault.key").is_file()
    manage.main()
    assert not target.exists()


def test_postgres_rejects_nonlocal_dsn(tmp_path):
    for dsn in (
        "host=example.invalid dbname=example",
        "host=127.0.0.1 hostaddr=192.0.2.1 dbname=demo",
        "service=outside",
    ):
        with pytest.raises(ValueError, match="本机"):
            Settings(tmp_path, dsn)
    assert "test-only" not in repr(
        Settings(Path(tmp_path), "host=127.0.0.1 dbname=demo password=test-only")
    )


def test_pending_signature_and_upload_survive_upgrade(tmp_path, monkeypatch):
    import shutil

    from conftest import Client, isolated_db
    from fastapi.testclient import TestClient
    from test_registration import SOFT, SOFT_FILES

    from services import db as schema
    from services.api.app import create_app
    from services.config import ROOT
    from services.db import now
    from services.security import reveal

    legacy = tmp_path / "legacy"
    path = legacy / "infra/migrations"
    path.mkdir(parents=True)
    for file in ("001_platform.sql", "002_verticals.sql"):
        shutil.copyfile(ROOT / "infra/migrations" / file, path / file)
    with isolated_db(tmp_path / "data") as cfg:
        with monkeypatch.context() as patch:
            patch.setattr(schema, "ROOT", legacy)
            app = create_app(cfg)
            db = app.state.db
            with TestClient(app) as http:
                api = Client(http, db)
                rid = api.post("/claims", {"code": api.order("software")["code"]})["id"]
                api.post(f"/requests/{rid}/draft", {"fields": SOFT})
                title = SOFT["owner"] + "的授权声明"
                with db.tx() as t:
                    t.insert(
                        "tasks",
                        id="pending",
                        request_id=rid,
                        kind="sign",
                        slot="",
                        label="本人签署",
                        content=title,
                        state="pending",
                        due=now() + 90000,
                        created=now(),
                        resume="review",
                    )
                    t.insert(
                        "uploads",
                        id="partial",
                        request_id=rid,
                        slot=next(iter(SOFT_FILES)),
                        name="资料.txt",
                        length=56,
                        digest="0" * 64,
                        expires=now() + 90000,
                        state="open",
                    )
        db.migrate()
        db.migrate()
        with db.tx(False) as t:
            encrypted = t.scalar("SELECT content FROM tasks WHERE id='pending'")
            assert title not in encrypted and reveal(t.cfg, "task/pending", encrypted) == title
            assert t.scalar("SELECT base_revision FROM uploads WHERE id='partial'") == 1
            assert t.scalar("SELECT COUNT(*) FROM migrations") == len(
                list((ROOT / "infra/migrations").glob("*.sql"))
            )
        with db.tx() as t:
            t.execute("UPDATE migrations SET checksum='invalid' WHERE version='001_platform.sql'")
        with pytest.raises(RuntimeError, match="迁移被改动"):
            db.migrate()
