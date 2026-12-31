"""No tooling or devices are needed for the optional Android command's guard checks."""

import io
from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from PIL import Image

from infra import android_device as android
from infra.android_check import check_pixels
from infra.ops import distributable

BADGING = "package: name='cn.example.qingzhu' versionCode='1' versionName='V1.0'\n"
TARGET = (
    '<node package="cn.example.qingzhu" clickable="true" selected="true" '
    'text="我的任务" bounds="[120,320][480,394]" />'
)
RECORD = '<node package="cn.example.qingzhu" text="整理参展清单" />'


def test_private_fixture_is_allowlisted_by_exact_path():
    for name in ("AndroidManifest.xml", "MainActivity.java", "res/drawable-nodpi/qingzhu.png"):
        assert (android.SOURCE / name).is_file() and distributable("infra/android_sample/" + name)
    for name in ("other.java", "other.xml", "sample.p12", "fixture.apk", "tools/MainActivity.java"):
        assert not distributable("infra/android_sample/" + name)
    assert not distributable("infra/AndroidManifest.xml")


def test_only_allow_the_compiled_fixture():
    assert android.metadata(BADGING) == {
        "package": "cn.example.qingzhu",
        "version": "V1.0",
        "sdks": [],
        "permissions": [],
    }
    for bad in (
        BADGING.replace("V1.0", "V1.1"),
        BADGING.replace("qingzhu", "other"),
        BADGING + "uses-permission: name='android.permission.INTERNET'",
        BADGING + "uses-permission-sdk-23: name='android.permission.CAMERA'",
        BADGING + "uses-library:'Example'",
        BADGING + "uses-native-library:'Example'",
    ):
        with pytest.raises(ValueError):
            android.metadata(bad)


def test_accessibility_selection_requires_expected_visible_page():
    def point(parts):
        return android.tab_target(f"<hierarchy>{parts}</hierarchy>", "我的任务", "整理参展清单")

    assert point(TARGET + RECORD) == ("300", "357")
    for bad in (
        TARGET,
        RECORD,
        TARGET + TARGET + RECORD,
        TARGET + RECORD.replace("qingzhu", "other"),
        TARGET.replace("480", "1081") + RECORD,
        TARGET.replace("394", "310") + RECORD,
        TARGET.replace('selected="true"', 'selected="false"') + RECORD,
    ):
        with pytest.raises(ValueError):
            point(bad)


def test_missing_sdk_never_launches_anything(tmp_path, monkeypatch):
    launch = Mock(side_effect=AssertionError("unexpected subprocess"))
    monkeypatch.setattr(android.subprocess, "run", launch)
    monkeypatch.setattr(android.subprocess, "Popen", launch)
    with pytest.raises(ValueError, match="缺少"):
        android.capture(tmp_path)
    launch.assert_not_called()


@pytest.mark.parametrize("scenario", ["wrong-avd", "server-failed", "ok"])
def test_adb_scope_and_cleanup(tmp_path, monkeypatch, scenario):
    sample = android.NativeSample(tmp_path / "sdk", tmp_path)
    assert sample.server != "5037" and sample.env["ANDROID_AVD_HOME"].startswith(str(tmp_path))
    assert "ADB_SERVER_SOCKET" not in sample.env
    monkeypatch.setattr(sample, "provision", lambda: None)
    process = Mock()
    process.poll.return_value = None
    launch = Mock(return_value=process)
    monkeypatch.setattr(android.subprocess, "Popen", launch)
    commands = []

    def command(*args, **kwargs):
        commands.append(args)
        assert list(args[:3]) == [sample.adb, "-P", sample.server]
        if args[-1] == "start-server":
            assert args[3:] == ("--one-device", sample.name, "start-server")
            if scenario == "server-failed":
                raise RuntimeError("start failed")
        elif args[-1] != "kill-server":
            assert args[3:5] == ("-s", sample.serial)
            if args[-1] == "ro.boot.qemu.avd_name":
                return b"other" if scenario == "wrong-avd" else sample.name.encode()
        return b"1"

    monkeypatch.setattr(sample, "run", command)
    expect = {
        "wrong-avd": pytest.raises(ValueError, match="临时模拟器"),
        "server-failed": pytest.raises(RuntimeError, match="start failed"),
        "ok": nullcontext(),
    }
    with expect[scenario], sample.boot():
        assert scenario == "ok"
    assert commands[-1][-1] == "kill-server"
    if scenario != "server-failed":
        process.terminate.assert_called_once()
        assert "-no-window" in launch.call_args.args[0]
    if scenario == "wrong-avd":
        assert [a[-1] for a in commands[1:-1]] == ["sys.boot_completed", "ro.boot.qemu.avd_name"]


def test_pixels_match_original_with_whole_picture_padding():
    def png(img):
        b = io.BytesIO()
        img.save(b, format="PNG")
        return b.getvalue()

    source = Image.new("RGB", (8, 16), "green")
    pic = Image.new("RGB", (10, 16), "#f6f7fb")
    pic.paste(source, (1, 0))
    check_pixels(png(pic), png(source), pic.size, 8)
    pic.putpixel((8, 15), (255, 0, 0))
    with pytest.raises(ValueError, match="内容或顺序"):
        check_pixels(png(pic), png(source), pic.size, 8)
