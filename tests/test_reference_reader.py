"""Portable releases contain only the offline reader's verified public samples."""

import base64
import json

import pytest

from infra import reference_check as check
from infra.reference_reader import SHEET, asset_file, verified_reader
from services.config import ROOT
from services.db import sha
from services.references import BOOK

FOLDER = ROOT / "docs/验收" / BOOK["checked"]


def inputs():
    return (FOLDER / "文档规范与样本.html").read_text("utf8"), json.loads(
        (FOLDER / "reader.json").read_text("utf8")
    )


def test_export_reproduces_the_verified_portable_reader_with_every_sample(tmp_path, monkeypatch):
    def offline(*args):
        pytest.fail("单文件版生成不能联网")

    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check, "observe", offline)
    check.main(["--portable"])
    file = next((tmp_path / "release").glob("*.html"))
    result = file.read_bytes()
    html, record = inputs()
    assert sha(result) == next(c["sha256"] for c in record["checks"] if c["file"] == file.name)
    assets = json.JSONDecoder().raw_decode(result.decode("utf8").split("const blobs = ", 1)[1])[0]
    assert len(assets) == 26 and assets.keys() == record["assets"].keys()
    for name, value in assets.items():
        data = base64.b64decode(value.split(";base64,")[1], validate=True)
        assert data == (FOLDER / name).read_bytes() and sha(data) == record["assets"][name]
    assert assets[SHEET].startswith("data:application/pdf;")
    record["assets"] = dict(reversed(record["assets"].items()))
    verified_reader(FOLDER, html, record, tmp_path / "release")
    assert file.read_bytes() == result


@pytest.mark.parametrize("defect", ["absent", "mismatch", "output", "marker"])
def test_no_new_file_if_reader_or_assets_are_unverified(tmp_path, defect):
    html, record = inputs()
    if defect == "absent":
        del record["assets"]["试排/程序非空行试排.pdf"]
    elif defect == "mismatch":
        record["assets"]["预览/software.jpg"] = "0" * 64
    elif defect == "output":
        record["checks"][-1]["sha256"] = "1" * 64
    else:
        html = html.replace("const blobs = {};", "")
    target = tmp_path / record["checks"][-1]["file"]
    target.write_text("保留上个版本", "utf8")
    with pytest.raises(ValueError, match="离线资料"):
        verified_reader(FOLDER, html, record, tmp_path)
    assert list(tmp_path.iterdir()) == [target] and target.read_text("utf8") == "保留上个版本"


def test_reader_only_uses_regular_files_in_the_public_sample_directories(tmp_path):
    folder = tmp_path / "docs/验收/2026-12-31"
    samples = folder / "样本"
    samples.mkdir(parents=True)
    small = tmp_path / "演练.txt"
    small.write_text("用例", "utf8")
    (samples / "副本.txt").symlink_to(small)
    for name in (
        "样本/副本.txt",
        "样本/../演练.txt",
        "./演练.txt",
        "../../演练样本/../演练.txt",
        "样本/文件.html",
        str(small),
    ):
        with pytest.raises(ValueError, match="离线资料"):
            asset_file(folder, name)
