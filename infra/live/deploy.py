"""Build, upgrade and verify a provisioned single-host installation. No password arguments."""

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from infra.live.bundle import ROOT, bundle
from services.live.runtime import SERVICES


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def check_origin(origin):
    url = urlsplit(origin)
    if not (
        url.hostname
        and re.fullmatch(r"[a-z0-9][a-z0-9.-]+", url.hostname)
        and origin == "https://" + url.hostname
    ):
        raise ValueError("请填写 HTTPS 来源，不含路径、端口和尾部斜杠")
    return url.hostname


def verify(origin, revision):
    check_origin(origin)
    with httpx.Client(base_url=origin + "/yezhou/", timeout=20, follow_redirects=False) as client:
        status = client.get("api/health").raise_for_status().json()
        if status != {"ok": True, "mode": "live", "version": revision}:
            raise ValueError("生产版本或工作进程状态不符")
        assets = set()
        for path in ("", "ops/"):
            page = client.get(path).raise_for_status()
            if "no-store" not in page.headers.get("Cache-Control", "") or "页舟" not in page.text:
                raise ValueError("入口标识或缓存设置异常")
            links = re.findall(r'(?:src|href)="/yezhou/(assets/[\w.-]+)"', page.text)
            if not any(link.endswith(".js") for link in links) or not any(
                link.endswith(".css") for link in links
            ):
                raise ValueError("缺少生产脚本或样式")
            assets.update(links)
        for asset in sorted(assets):
            response = client.get(asset).raise_for_status()
            expected = (ROOT / "dist-live" / asset).read_bytes()
            if response.content != expected:
                raise ValueError("在线资源与本次构建不一致")
        for key in SERVICES:
            path = "guide/" + key + "/"
            page = client.get(path).raise_for_status()
            canonical = f'<link rel="canonical" href="{origin}/yezhou/{path}">'
            if canonical not in page.text or 'property="og:title"' not in page.text:
                raise ValueError("售前清单地址或页面标识有误")
            data = client.get("api/public/guides/" + key).raise_for_status().json()
            if data["service"] != key or set(data) != {"service", "enabled", "shop"}:
                raise ValueError("公开清单与服务不匹配")
        if client.get("api/me/requests").status_code != 401:
            raise ValueError("本人订单入口未要求登录")
        print(
            json.dumps(
                {
                    **status,
                    "pages": 2,
                    "guides": len(SERVICES),
                    "assets": len(assets),
                    "anonymousOrders": 401,
                }
            )
        )


def deploy(args):
    host = check_origin(args.origin)
    revision = git("rev-parse", "--short=12", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{12}", revision):
        raise ValueError("请确认 Git 版本")
    if args.verify_only:
        verify(args.origin, revision)
        return
    if not args.target or not re.fullmatch(r"[\w.][\w.@-]+", args.target):
        raise ValueError("需要已核对指纹的 SSH 主机别名或 user@host")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("请先检查并提交工作区变更")
    subprocess.run(["npm", "run", "build:live"], cwd=ROOT, check=True)
    argv = [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=10",
    ]
    if args.identity_file:
        argv.extend(["-i", str(args.identity_file), "-o", "IdentitiesOnly=yes"])
    with tempfile.TemporaryDirectory() as temp:
        package = Path(temp) / "release.tar.gz"
        bundle(revision, package, tracked=True)
        if git("rev-parse", "--short=12", "HEAD") != revision or git("status", "--porcelain"):
            raise RuntimeError("构建期间源码已变更")
        with package.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            stream.seek(0)
            script = Path(__file__).with_name("activate.sh").read_text()
            remote = shlex.join(["sudo", "-n", "bash", "-c", script, "--", host, revision, digest])
            subprocess.run([*argv, args.target, remote], stdin=stream, check=True)
    verify(args.origin, revision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True)
    parser.add_argument("--target")
    parser.add_argument("--identity-file", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    deploy(parser.parse_args())
