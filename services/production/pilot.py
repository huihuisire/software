"""Fixed-source pilot factory. Never executes customer programs, scripts or packages."""

import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

from services.catalog import validate_fields
from services.config import ROOT
from services.db import pack, sha
from services.production.market import archive
from services.production.types import Output, Product, Review
from services.security import sensitive

TEMPLATE = ROOT / "services/runner/template"
TRUSTED = ("server.py", "index.html", "app.js", "style.css")
DOMAINS = {
    "库存管理": (["物品名称", "库存数量"], ["在库", "待补货", "停用"]),
    "客户跟进": (["客户名称", "下次跟进行动"], ["新线索", "洽谈中", "已完成"]),
    "任务看板": (["任务名称", "负责人"], ["待处理", "进行中", "已完成"]),
}
LICENSES = "仅使用 Python 3.12 标准库（PSF License）及浏览器原生 API。未捆绑解释器或第三方运行依赖。\n"


def bundle(fields):
    from fastapi import HTTPException

    try:
        validate_fields("pilot", fields, True)
    except HTTPException as exc:
        raise Review("超出定制试点范围，请转售前核价") from exc
    if sensitive(fields["title"]) or any(c in fields["title"] for c in "<>{}#\r\n"):
        raise Review("项目标题需人工核实")
    config = {k: fields[k] for k in ("title", "domain", "direction", "roles", "style", "modules")}
    config["labels"], config["states"] = DOMAINS[config["domain"]]
    files = {k: (TEMPLATE / k).read_bytes() for k in TRUSTED}
    files["config.json"] = pack(config).encode()
    instructions = f"""# {fields["title"]}

本地 {fields["domain"]} 应用，适用于{fields["direction"]}。包含{"、".join(fields["modules"])}。

## 启动

1. 将全部文件解压到单独的可写目录。使用 Python 3.12，无需安装依赖。
2. 在该目录运行 `python -I -S server.py --port 8090`，在浏览器打开 `http://127.0.0.1:8090`。
3. 首次启动会在本机生成 access.json。请妥善保管并按角色分发其中的访问口令。管理员可新增和编辑，配置只读成员时该角色仅可查询。
4. 数据保存在 records.sqlite。使用 Ctrl+C 停止服务，再次启动不会清空记录。备份或换机前先停服，妥善复制数据库和口令文件。

## 边界

仅监听本地回环地址。请勿将数据、口令或服务直接暴露到公网。试点不含托管、支付、登记或第三方集成。
"""
    files["README.md"] = instructions.encode()
    files["LICENSES.txt"] = LICENSES.encode()
    return files


@contextmanager
def running(folder):
    """Run the shipped read-only source from a fresh directory with isolated Python."""
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
    env.update(HOME=str(folder), TEMP=str(folder), TMP=str(folder), USERPROFILE=str(folder))
    cmd = [sys.executable, "-I", "-S", "-B", "server.py", "--port", "0"]
    with (folder / "listen").open("wb") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                lines = (folder / "listen").read_text("ascii").splitlines()
                if lines and lines[0].isdigit():
                    with httpx.Client(
                        base_url="http://127.0.0.1:" + lines[0], timeout=3, trust_env=False
                    ) as http:
                        yield http
                    return
                if proc.poll() is not None:
                    break
                time.sleep(0.04)
            raise Review("自有模板未能启动")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=4)


def check(condition, message):
    if not condition:
        raise Review(message)


def validate_bundle(files):
    check(set(files) == set(TRUSTED) | {"config.json", "README.md", "LICENSES.txt"}, "不接受外来文件")
    for path in TRUSTED:
        check(files[path] == (TEMPLATE / path).read_bytes(), "禁止运行非内置代码")
    config = json.loads(files["config.json"])
    check(isinstance(config, dict) and config.get("domain") in DOMAINS, "试点参数不合法")
    fields = {k: config[k] for k in ("title", "domain", "direction", "roles", "style", "modules")}
    check(
        bundle({**fields, "delivery": "Web 源码与部署包", "rights": "已确认约定", "consent": True})
        == files,
        "模板内容与核准配置不一致",
    )
    check(not any(sensitive(files[name].decode()) for name in ["config.json", "README.md"]), "含敏感值")
    check(not any(f in files for f in ("access.json", "records.sqlite")), "交付包包含运行数据")
    return config


def verify_app(files, inspect_page=None):
    mode = os.environ.get("YEZHOU_ISOLATION", "builtin")
    if mode != "builtin" and inspect_page is None:
        from services.runner.sandbox import run_isolated

        proof = run_isolated(files, mode)
        return {
            **proof,
            "verifiedSource": True,
            "externalCode": False,
            "build": sha(archive(files)),
            "checks": [
                "隔离编译",
                "真实读写",
                "权限",
                "重启持久化",
                "依赖与敏感值",
                "无外网接口",
                "文件摘要",
            ],
            "isolation": mode + " / Bubblewrap 独立命名空间和内存盘",
        }
    config = validate_bundle(files)
    with tempfile.TemporaryDirectory(prefix="yezhou-pilot-") as tmp:
        folder = Path(tmp)
        for name, data in files.items():
            (folder / name).write_bytes(data)
        compile(files["server.py"], "server.py", "exec")
        record = {
            "title": "演练记录",
            "note": "12" if config["domain"] == "库存管理" else "下一步",
            "status": config["states"][0],
        }
        with running(folder) as http:
            check(
                http.get("/").status_code == 200 and http.get("/config").json() == config, "启动校验失败"
            )
            keys = json.loads((folder / "access.json").read_text("utf8"))
            auth = {"Authorization": "Bearer " + keys["管理员"]}
            check(
                http.get("/access.json").status_code == 404 and http.get("/records").status_code == 401,
                "访问隔离异常",
            )
            check(http.post("/records", json=record).status_code == 403, "未登录写入未被阻止")
            if "只读成员" in keys:
                read = {"Authorization": "Bearer " + keys["只读成员"]}
                check(
                    http.post("/records", headers=read, json=record).status_code == 403,
                    "只读角色写入未被阻止",
                )
            create = http.post("/records", headers=auth, json=record)
            check(create.status_code == 200, "写入失败")
            record.update(id=create.json()["id"], status=config["states"][1])
            check(http.post("/records", headers=auth, json=record).status_code == 200, "更新失败")
            check(http.get("/records", headers=auth).json()["items"] == [record], "读取结果不一致")
            if "只读成员" in keys:
                check(http.get("/records", headers=read).json()["items"] == [record], "只读角色查询失败")
            if inspect_page:
                inspect_page(str(http.base_url), keys)
        with running(folder) as http:
            check(http.get("/records", headers=auth).json()["items"] == [record], "重启持久化失败")
    return {
        "restart": True,
        "roleChecks": True,
        "verifiedSource": True,
        "externalCode": False,
        "checks": ["启动", "真实读写", "角色权限", "重启读取", "依赖许可", "敏感值与交付清单"],
        "build": sha(archive(files)),
        "isolation": "内置源码白名单、独立临时目录、清空进程环境、仅回环监听",
    }


def produce(job):
    files = bundle(job.fields)
    for attempt in range(1, 4):
        try:
            proof = verify_app(files)
            proof["attempts"] = attempt
            return Product(
                [Output(job.fields["domain"] + "部署包.zip", "zip", archive(files))], proof, steps=7
            )
        except (OSError, httpx.TransportError, subprocess.SubprocessError) as exc:
            if attempt >= 3:
                raise Review("临时环境重建两次仍未就绪，请检查受控执行条件") from exc
            files = bundle(job.fields)
    raise Review("未完成运行验收")
