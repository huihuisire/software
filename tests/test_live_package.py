"""A release must contain the live assets and never embed a provisioned host."""

import tarfile

import pytest

from infra.live import bundle
from infra.live.deploy import check_origin


def test_release_file_list_and_revision(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "ROOT", tmp_path)
    keep = {
        "services/live/application.py",
        "packages/contracts/catalog.json",
        "infra/live/nginx.conf",
        "infra/live/yezhou-api.service",
        "infra/live/yezhou-api.socket",
        "dist-live/brand.svg",
        "dist-live/index.html",
        "dist-live/ops/index.html",
        "dist-live/assets/app.js",
    }
    excluded = {
        "work/orders.json",
        "private/data.key",
        "dist/index.html",
        ".env",
        "infra/live/runtime.env",
        "services/api/demo.py",
        "services/api/app.py",
        "services/workflows/worker.py",
        "services/runner/template/server.py",
    }
    for name in keep | excluded:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(name)
    output = tmp_path / "release.tar.gz"
    revision = "012abc456def"
    bundle.bundle(revision, output)
    with tarfile.open(output) as archive:
        assert set(archive.getnames()) == keep | {"REVISION"}
        assert archive.extractfile("REVISION").read() == revision.encode()
    (tmp_path / "dist-live" / "unexpected.txt").write_text("unwanted")
    with pytest.raises(ValueError, match="意外构建"):
        bundle.bundle(revision, output)


def test_deploy_origin_matches_exact_https_host():
    assert check_origin("https://orders.example.org") == "orders.example.org"
    for domain in ("http://example.org", "https://example.org/path", "https://example.org:80"):
        with pytest.raises(ValueError):
            check_origin(domain)
