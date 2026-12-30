import json
from zipfile import ZipFile

import pytest

from infra import ops
from services.db import pack, sha


def test_release_contract(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "ROOT", tmp_path)
    for name in [
        *ops.ROOT_FILES,
        "dist/index.html",
        "dist/ops/index.html",
        "docs/说明.md",
        "services/demo.py",
        "infra/migrations/001.sql",
        "work/demo/access.json",
        "dist/access.json",
        "apps/.env.local",
        "services/__pycache__/tmp.py",
        "services/data.sqlite",
        "docs/credentials.json",
    ]:
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"synthetic")
    bundle = ops.release(None, None)
    info = ops.verify_release(bundle)
    assert info["source"] == ops.source_id()
    assert info["schema"] == ["infra/migrations/001.sql"]
    assert not info["external"] and info["mode"] == "local-demo"
    assert (tmp_path / "release/SHA256SUMS").read_text().split()[0] == sha(bundle.read_bytes())
    assert set(info["files"]) == {
        *ops.ROOT_FILES,
        "dist/index.html",
        "dist/ops/index.html",
        "docs/说明.md",
        "services/demo.py",
        "infra/migrations/001.sql",
    }
    (tmp_path / "docs/说明.md").write_bytes(b"changed")
    assert ops.source_id() == info["source"]
    (tmp_path / "services/demo.py").write_bytes(b"changed")
    assert ops.source_id() != info["source"]
    for variant, expected in [
        ("extra", "清单不一致"),
        ("changed", "摘要不一致"),
        ("mode", "未获生产"),
        ("dispatch", "未获生产"),
        ("traversal", "非交付"),
        ("private", "非交付"),
    ]:
        bad = tmp_path / (variant + ".zip")
        with ZipFile(bundle) as z, ZipFile(bad, "w") as out:
            meta = json.loads(z.read("BUILD.json"))
            for name in meta["files"]:
                content = z.read(name)
                if variant == "changed" and name == "manage.py":
                    content = b"other"
                out.writestr(name, content)
            if variant == "extra":
                out.writestr("README2.md", b"x")
            elif variant == "mode":
                meta["external"] = True
            elif variant == "dispatch":
                meta["services"]["manual"]["dispatch"] = True
            elif variant in ("traversal", "private"):
                path = "docs/../extra.json" if variant == "traversal" else "work/demo/access.json"
                out.writestr(path, b"x")
                meta["files"][path] = sha(b"x")
                meta["build"] = sha(pack(meta["files"]).encode())[:16]
                meta["source"] = ops.source_id(meta["files"])
            out.writestr("BUILD.json", pack(meta))
        with pytest.raises(ValueError, match=expected):
            ops.verify_release(bad)
