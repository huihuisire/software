"""Build and exercise only the in-tree native sample on a disposable, headless emulator."""

import io
import os
import platform
import re
import secrets
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from defusedxml.ElementTree import fromstring
from PIL import Image

from services.config import ROOT
from services.db import sha

SOURCE = ROOT / "infra/android_sample"
ICON = SOURCE / "res/drawable-nodpi/qingzhu.png"
PACKAGE = "cn.example.qingzhu"
VERSION = "V1.0"
PATHS = (
    ("项目概览", "春季展览"),
    ("我的任务", "整理参展清单"),
    ("团队统计", "林荫组"),
    ("近期日程", "布展协调会"),
)
RESOLUTION = (1080, 2160)


def require(value, reason):
    if not value:
        raise ValueError(reason)


def metadata(badging):
    package = re.search(r"^package: name='([^']+)' .*?versionName='([^']+)'", badging, re.M)
    require(package and package.groups() == (PACKAGE, VERSION), "本地样例包名或版本不符")
    # No permission or external library is needed for a sample built solely against android.jar.
    require(
        not re.search(r"^\s*uses-[\w-]*(?:permission|library)", badging, re.M),
        "样例声明了额外权限或库",
    )
    return {"package": PACKAGE, "version": VERSION, "permissions": [], "sdks": []}


def tab_target(data, title, record=None):
    nodes = list(fromstring(data).iter("node"))
    require(nodes and all(n.get("package") == PACKAGE for n in nodes), "当前界面包含非样例应用")
    targets = [n for n in nodes if n.get("text") == title and n.get("clickable") == "true"]
    require(len(targets) == 1, "未定位自有应用的唯一标签")
    if record:
        require(
            targets[0].get("selected") == "true" and any(n.get("text") == record for n in nodes),
            "页面记录与当前标签不符",
        )
    match = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", targets[0].get("bounds", ""))
    require(match, "标签范围无效")
    x1, y1, x2, y2 = map(int, match.groups())
    require(0 <= x1 < x2 <= RESOLUTION[0] and 0 <= y1 < y2 <= RESOLUTION[1], "标签超出屏幕")
    return str((x1 + x2) // 2), str((y1 + y2) // 2)


def ports():
    # Reserve a fresh ADB server port and an even emulator pair, never reuse the default server.
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        for port in range(5584, 5553, -2):
            with socket.socket() as console, socket.socket() as transport:
                try:
                    console.bind(("127.0.0.1", port))
                    transport.bind(("127.0.0.1", port + 1))
                except OSError:
                    continue
                return port, str(server.getsockname()[1])
    raise RuntimeError("没有可用的模拟器端口")


class NativeSample:
    def __init__(self, sdk, folder):
        self.sdk = sdk.resolve()
        self.folder = folder
        self.name = "Yezhou_" + secrets.token_hex(6)
        self.port, self.server = ports()
        self.serial = "emulator-" + str(self.port)
        self.tools = self.sdk / "build-tools/36.0.0"
        self.jar = self.sdk / "platforms/android-36/android.jar"
        self.emulator = self.sdk / "emulator/emulator"
        self.adb = self.sdk / "platform-tools/adb"
        self.avd = self.sdk / "cmdline-tools/latest/bin/avdmanager"
        self.user = folder / ".android"
        self.avds = self.user / "avd"
        self.avds.mkdir(parents=True)
        self.abi = "arm64-v8a" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
        self.image = "system-images;android-36.1;google_apis_playstore;" + self.abi
        self.env = {k: os.environ[k] for k in ("PATH", "JAVA_HOME", "LANG") if k in os.environ}
        self.env.update(
            HOME=str(folder),
            TMPDIR=str(folder),
            ANDROID_HOME=str(self.sdk),
            ANDROID_SDK_ROOT=str(self.sdk),
            ANDROID_USER_HOME=str(self.user),
            ANDROID_AVD_HOME=str(self.avds),
            ANDROID_EMULATOR_HOME=str(self.user),
            ANDROID_ADB_SERVER_PORT=self.server,
            ADB_LOCAL_TRANSPORT_MAX_PORT="1",
            JAVA_TOOL_OPTIONS="-Djava.awt.headless=true",
        )
        self.bridge = [self.adb, "-P", self.server]
        self.avd_process = None

    def run(self, *args, timeout=45, stdin=None, check=True, extra=None):
        if self.avd_process is not None and self.avd_process.poll() is not None:
            raise RuntimeError("临时模拟器已退出，请检查本机镜像与硬件加速")
        result = subprocess.run(
            args,
            cwd=self.folder,
            env=self.env | (extra or {}),
            input=stdin,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
        if check and result.returncode:
            name = Path(args[0]).name
            raise RuntimeError(f"本机工具 {name} 返回 {result.returncode}，请检查 SDK 或隔离环境")
        return result.stdout

    def build(self):
        require(
            all(
                p.is_file()
                for p in (
                    self.jar,
                    self.avd,
                    self.emulator,
                    self.adb,
                    self.tools / "aapt2",
                    self.tools / "d8",
                    self.tools / "apksigner",
                    self.tools / "zipalign",
                    self.sdk / self.image.replace(";", "/") / "system.img",
                )
            ),
            "本机缺少 Android 工具或镜像",
        )
        classes = self.folder / "classes"
        classes.mkdir()
        self.run(
            "javac",
            "-encoding",
            "UTF-8",
            "-source",
            "8",
            "-target",
            "8",
            "-proc:none",
            "-bootclasspath",
            self.jar,
            "-d",
            classes,
            SOURCE / "MainActivity.java",
        )
        self.run(
            self.tools / "d8",
            "--min-api",
            "30",
            "--lib",
            self.jar,
            "--output",
            self.folder,
            *sorted(classes.rglob("*.class")),
        )
        self.run(self.tools / "aapt2", "compile", ICON, "-o", "resources.zip")
        self.run(
            self.tools / "aapt2",
            "link",
            "-I",
            self.jar,
            "--manifest",
            SOURCE / "AndroidManifest.xml",
            "-o",
            "sample.zip",
            "resources.zip",
        )
        with ZipFile(self.folder / "sample.zip", "a", ZIP_DEFLATED) as z:
            z.write(self.folder / "classes.dex", "classes.dex")
        self.run(self.tools / "zipalign", "4", "sample.zip", "aligned.apk")
        # The temporary key, password and APK never leave this directory.
        private = {"SAMPLE_KEY": secrets.token_hex(24)}
        self.run(
            "keytool",
            "-genkeypair",
            "-alias",
            "sample",
            "-keystore",
            "sample.p12",
            "-storepass:env",
            "SAMPLE_KEY",
            "-keyalg",
            "RSA",
            "-validity",
            "1",
            "-dname",
            "CN=Yezhou Local Fixture",
            extra=private,
        )
        self.run(
            self.tools / "apksigner",
            "sign",
            "--ks",
            "sample.p12",
            "--ks-pass",
            "env:SAMPLE_KEY",
            "--out",
            "fixture.apk",
            "aligned.apk",
            extra=private,
        )
        self.run(self.tools / "apksigner", "verify", "fixture.apk")
        return metadata(self.run(self.tools / "aapt2", "dump", "badging", "fixture.apk").decode())

    def provision(self):
        self.run(
            self.avd,
            "create",
            "avd",
            "-n",
            self.name,
            "-k",
            self.image,
            "-p",
            self.avds / (self.name + ".avd"),
            stdin=b"no\n",
            timeout=90,
        )
        config = self.avds / (self.name + ".avd") / "config.ini"
        values = dict(line.split("=", 1) for line in config.read_text().splitlines() if "=" in line)
        values.update(
            {
                "hw.lcd.width": "1080",
                "hw.lcd.height": "2160",
                "hw.lcd.density": "420",
                "hw.ramSize": "2048",
                "hw.cpu.ncore": "2",
                "disk.dataPartition.size": "4G",
                "hw.audioInput": "no",
                "hw.audioOutput": "no",
                "hw.gps": "no",
                "hw.camera.front": "none",
                "hw.camera.back": "none",
                "hw.sdCard": "no",
            }
        )
        config.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf8")

    def device(self, *args, **kwargs):
        return self.run(*self.bridge, "-s", self.serial, *args, **kwargs)

    @contextmanager
    def boot(self):
        self.provision()
        try:
            self.run(*self.bridge, "--one-device", self.name, "start-server")
            with (self.folder / "emulator.log").open("wb") as log:
                self.avd_process = subprocess.Popen(
                    [
                        self.emulator,
                        "-avd",
                        self.name,
                        "-port",
                        str(self.port),
                        "-no-window",
                        "-no-audio",
                        "-no-boot-anim",
                        "-no-snapshot",
                        "-no-metrics",
                        "-no-sim",
                        "-no-passive-gps",
                        "-camera-front",
                        "none",
                        "-camera-back",
                        "none",
                        "-gpu",
                        "software",
                        "-feature",
                        "-Wifi",
                        "-feature",
                        "-VirtioWifi",
                        "-feature",
                        "-BluetoothEmulation",
                    ],
                    env=self.env,
                    cwd=self.folder,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                deadline = time.monotonic() + 160
                while time.monotonic() < deadline:
                    ready = self.device("shell", "getprop", "sys.boot_completed", check=False, timeout=8)
                    if ready.strip() == b"1":
                        break
                    time.sleep(1)
                else:
                    raise TimeoutError("临时 Android 模拟器未能完成启动")
                name = self.device("shell", "getprop", "ro.boot.qemu.avd_name").decode().strip()
                require(name == self.name, "当前设备并非本次临时模拟器")
                self.device("shell", "svc", "wifi", "disable")
                self.device("shell", "svc", "data", "disable")
                self.device("shell", "cmd", "connectivity", "airplane-mode", "enable")
                require(
                    self.device("shell", "settings", "get", "global", "airplane_mode_on").strip()
                    == b"1",
                    "请检查临时模拟器的飞行模式",
                )
                yield
        finally:
            proc, self.avd_process = self.avd_process, None
            try:
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
            finally:
                self.run(*self.bridge, "kill-server", check=False)

    def tree(self):
        path = "/data/local/tmp/yezhou-" + secrets.token_hex(6) + ".xml"
        self.device("shell", "uiautomator", "dump", path)
        return self.device("exec-out", "cat", path)

    def capture(self):
        self.device("shell", "am", "start", "-S", "-W", "-n", PACKAGE + "/.MainActivity")
        images = []
        for label, record in PATHS:
            x, y = tab_target(self.tree(), label)
            self.device("shell", "input", "tap", x, y)
            tab_target(self.tree(), label, record)
            data = self.device("exec-out", "screencap", "-p")
            with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                require(image.size == RESOLUTION, "采集画幅不符")
                image.verify()
            images.append(data)
        require(len(set(map(sha, images))) == len(PATHS), "输出截图重复")
        return images


def capture(sdk):
    with tempfile.TemporaryDirectory(prefix="yezhou-android-") as td:
        sample = NativeSample(sdk, Path(td).resolve())
        manifest = sample.build()
        with sample.boot():
            sample.device("install", "fixture.apk", timeout=60)
            images = sample.capture()
            repeated = sample.capture()
            require(images == repeated, "冷启动后截图未逐字节复现")
            api = sample.device("shell", "getprop", "ro.build.version.sdk").decode().strip()
            require(api.isdigit(), "无法核实系统版本")
        return manifest, images, {"api": int(api), "abi": sample.abi, "image": sample.image}
