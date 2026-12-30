"""Start clean per-run services and keep synthetic, non-sensitive evidence."""

import asyncio
import json
import platform
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx

from infra.browser_case import Portal
from manage import worker_env
from services.api.reporting import percentile
from services.config import ROOT, Settings

OUT = ROOT / "output"


def save(name, content):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2), "utf8")
    return path


@contextmanager
def isolated(*, workers=True, config=None):
    with tempfile.TemporaryDirectory(prefix="yezhou-qa-") as td:
        cfg = config or Settings(Path(td) / "data")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        cmd = [sys.executable, "manage.py", "start", "--port", str(port)]
        if not workers:
            cmd.append("--no-workers")
        child = subprocess.Popen(
            cmd, env=worker_env(cfg), cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        try:
            for _ in range(150):
                if child.poll() is not None:
                    raise RuntimeError("演练服务启动失败")
                try:
                    with httpx.Client(timeout=2, trust_env=False) as http:
                        if http.get(url + "/api/health").json()["ok"]:
                            break
                except httpx.HTTPError:
                    time.sleep(0.2)
            else:
                raise RuntimeError("演练环境未就绪")
            yield url, cfg
        finally:
            (cfg.home / "stop").touch()
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=10)


async def workload(url, seconds, sessions):
    # Synchronized bursts. Each user makes one call per second for the entire window.
    errors = 0
    values = []
    failures = []
    minutes = []
    start = time.monotonic()
    async with httpx.AsyncClient(trust_env=False, base_url=url, timeout=5) as http:

        async def request(token, rid, round_no):
            path = "/api/me/requests" + ("/" + rid if round_no % 2 else "")
            before = time.monotonic()
            ok = False
            try:
                resp = await http.get(path, headers={"Authorization": "Bearer " + token})
                body = resp.json()
                ok = resp.status_code == 200 and (
                    (body.get("id") == rid) if round_no % 2 else any(r["id"] == rid for r in body)
                )
                if not ok:
                    failures.append(
                        {"round": round_no, "status": resp.status_code, "type": "unexpected response"}
                    )
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
                failures.append({"round": round_no, "type": type(exc).__name__})
            return (time.monotonic() - before) * 1000, ok

        n = 0
        while n < seconds and time.monotonic() - start < seconds:
            measurements = await asyncio.gather(*(request(key, rid, n) for key, rid in sessions))
            values.extend(row[0] for row in measurements)
            errors += sum(not row[1] for row in measurements)
            n += 1
            if n % 60 == 0:
                minutes.append(
                    {
                        "seconds": n,
                        "requests": len(values),
                        "p95ms": percentile(values, 0.95),
                        "errors": errors,
                    }
                )
                print(minutes[-1], flush=True)
            await asyncio.sleep(max(0, start + n - time.monotonic()))
    return {
        "duration": round(time.monotonic() - start, 3),
        "concurrency": len(sessions),
        "requests": len(values),
        "errors": errors,
        "errorRate": errors / len(values),
        "p50ms": percentile(values, 0.5),
        "p95ms": percentile(values, 0.95),
        "p99ms": percentile(values, 0.99),
        "maxMs": round(max(values), 2),
        "observations": minutes,
        "failures": failures,
    }


def load(args):
    if args.seconds < 1:
        raise ValueError("时长须为正")
    with isolated() as (url, _cfg):
        p = Portal(url)
        sessions = []
        for i in range(20):
            who = "甲" if i % 2 == 0 else "乙"
            p.auth(who)
            item = p.order()
            rid = p.call("claims", {"code": item["code"]}, who)["id"]
            sessions.append((p.tokens[who], rid))
        report = asyncio.run(workload(url, args.seconds, sessions))
        report.update(
            {
                "time": datetime.now(UTC).isoformat(),
                "platform": platform.system() + " " + platform.machine(),
                "python": platform.python_version(),
                "db": "SQLite WAL",
                "cohort": "20 个独立会话，甲乙各 10 单，列表和详情交替，每秒同步并发 20 请求",
                "gate": args.seconds >= 600 and report["p95ms"] <= 500 and report["errorRate"] < 0.01,
            }
        )
        print(save("load.json" if args.seconds >= 600 else "load-smoke.json", report))
        print(report["p95ms"], report["errorRate"])
        if report["p95ms"] > 500 or report["errorRate"] >= 0.01:
            raise RuntimeError("未达到查询指标")


def benchmark(args):
    from infra.benchmark import run

    run(OUT / "benchmark")


def rehearse(args):
    from infra.rehearsal import run

    run()


def verify(args):
    from infra.browser_case import first
    from infra.scenarios import suite
    from infra.visual import baseline

    with isolated() as (url, cfg):
        baseline(url)
        first(url)
        suite(url, cfg)
