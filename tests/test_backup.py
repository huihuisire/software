from zipfile import ZipFile

import pytest
from conftest import Client
from fastapi.testclient import TestClient

from infra.ops import restore, take
from services.api.app import create_app
from services.config import Settings
from services.db import now
from services.workflows.engine import drain


def test_consistent_restore_and_template_rollback(api, tmp_path):
    path = tmp_path / "safe.zip"
    target = tmp_path / "restore"
    first = api.submit(api.order()["code"])
    api.run()
    api.release(first)
    key = api.get("/me/requests/" + first)["results"][0]["id"]
    data = api.get("/me/results/" + key + "/download", binary=True)
    config = {
        "mode": "internal",
        "issue": True,
        "deliver": True,
        "dispatch": False,
        "daily": 50,
        "allowlist": [],
        "reason": "回滚预演",
    }
    api.post("/ops/packages/manual", {**config, "template": "page-2", "workflow": "flow-2"}, "管理员")
    rid = api.submit(api.order()["code"])
    api.post("/ops/packages/manual", config, "管理员")
    snapshot = take(api.db, path)
    assert "vault.key" not in ZipFile(path).namelist()
    assert snapshot["objects"] >= 4
    start = now()
    report = restore(path, target, api.db.cfg.home / "vault.key")
    assert report["durationMs"] < 7200000
    assert start - report["snapshotAt"] < 900000
    with pytest.raises(FileExistsError):
        restore(path, target, api.db.cfg.home / "vault.key")
    app = create_app(Settings(target))
    with TestClient(app) as http:
        c = Client(http, app.state.db)
        c.tokens["甲"] = api.tokens["甲"]
        c.get("/me/requests/" + first, "甲", 401)
        c.login("甲")
        assert c.get("/me/results/" + key + "/download", binary=True) == data
        c.get("/me/results/" + key + "/download", "乙", 404)
        assert drain(c.db) == 1
        assert drain(c.db) == 0
        detail = c.get("/ops/requests/" + rid, "复核")
        assert detail["runs"][0]["versions"]["template"] == "page-2"
        assert detail["runs"][0]["versions"]["workflow"] == "flow-2"
        assert detail["state"] == "review"


def test_key_mismatch_and_missing_object(api, tmp_path):
    other = Settings(tmp_path / "other")
    path = tmp_path / "key.zip"
    take(api.db, path)
    with pytest.raises(ValueError):
        restore(path, tmp_path / "new", other.home / "vault.key")


def test_omitted_or_modified_object_rejected(api, tmp_path):
    from services import storage

    rid = api.submit(api.order()["code"])
    with api.db.tx() as t:
        blob = storage.put(t, rid, "staging", "fixture", "样本.txt", b"isolated samples")
    origin = tmp_path / "origin.zip"
    take(api.db, origin)
    name = "private/staging/" + blob
    for variant in ("missing", "damaged"):
        path = tmp_path / (variant + ".zip")
        with ZipFile(origin) as z, ZipFile(path, "w") as out:
            for item in z.namelist():
                if item != name:
                    out.writestr(item, z.read(item))
                elif variant == "damaged":
                    out.writestr(item, b"broken")
        target = tmp_path / ("restored-" + variant)
        with pytest.raises(ValueError, match="缺失|摘要"):
            restore(path, target, api.db.cfg.home / "vault.key")
        assert not target.exists()
