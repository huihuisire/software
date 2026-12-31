"""Isolated processing slots. One supervised child per active service, never one per idle queue."""

import json
import subprocess
import sys
import time
from dataclasses import dataclass

import psutil

from services.config import ROOT
from services.db import now, pack
from services.workflows import engine


def launch(cfg, ref):
    if cfg.demo:
        from manage import worker_env

        env = worker_env(cfg)
        module = "services.workflows.worker"
    else:
        env = None  # The hardened service has its own environment and data path.
        module = "services.live"

    child = subprocess.Popen(
        [sys.executable, "-m", module, "execute"],
        stdin=subprocess.PIPE,
        env=env,
        cwd=ROOT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    # Handles are never put on the command line, in process logs or in a task body.
    try:
        child.stdin.write(pack({"id": ref["id"], "token": ref["token"]}).encode())
        child.stdin.close()
    except OSError:
        terminate(child)
        raise
    return child


def execute(db):
    ref = json.loads(sys.stdin.buffer.read(512))
    with db.tx(False) as t:
        row = t.one(
            """SELECT x.*,r.service,a.started AS attempt_started FROM runs x
                JOIN requests r ON r.id=x.request_id JOIN attempts a ON a.run_id=x.id AND a.attempt=x.attempts
                WHERE x.id=? AND x.token=? AND x.state='working' AND x.lease>?""",
            ref["id"],
            ref["token"],
            now(),
        )
    if row:
        row["started"] = row["attempt_started"]
        engine.process(db, row)


def terminate(child):
    if child.poll() is not None:
        return
    try:
        parent = psutil.Process(child.pid)
        children = parent.children(recursive=True)
    except psutil.NoSuchProcess:
        children = []
    child.terminate()
    for proc in reversed(children):
        try:
            proc.terminate()
        except psutil.NoSuchProcess:
            continue
    _, alive = psutil.wait_procs(children, timeout=2)
    for proc in alive:
        try:
            proc.kill()
        except psutil.NoSuchProcess:
            continue
    try:
        child.wait(timeout=3)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=3)


@dataclass
class Slot:
    ref: dict
    process: subprocess.Popen
    deadline: float
    heartbeat: float


class Pool:
    def __init__(self, db):
        self.db = db
        self.active: dict[str, Slot] = {}

    def fail(self, ref, reason):
        with self.db.tx() as t:
            if engine.current(t, ref):
                engine.failure(t, ref, reason)

    def check(self, service, slot):
        ref = slot.ref
        elapsed = time.monotonic()
        if slot.process.poll() is not None:
            with self.db.tx() as t:
                if engine.current(t, ref):
                    engine.interrupt(t, ref, "生产子进程中断")
        elif elapsed >= slot.deadline:
            self.fail(ref, "执行时长超过本单上限")
            terminate(slot.process)
        else:
            if elapsed < slot.heartbeat:
                return
            with self.db.tx() as t:
                alive = engine.current(t, ref)
                if alive:
                    t.execute(
                        "UPDATE runs SET lease=? WHERE id=? AND token=?",
                        (now() + 1000 * self.db.cfg.lease_seconds, ref["id"], ref["token"]),
                    )
            if alive:
                slot.heartbeat = elapsed + min(2, self.db.cfg.lease_seconds / 3)
                return
            terminate(slot.process)
        del self.active[service]

    def step(self):
        for service, slot in list(self.active.items()):
            self.check(service, slot)
        with self.db.tx(False) as t:
            queued = t.all(
                """SELECT DISTINCT r.service FROM runs x JOIN requests r ON r.id=x.request_id
                WHERE ((x.state IN ('queued','retry') AND x.available<=?) OR (x.state='working' AND x.lease<=?))
                AND r.authority=1 AND r.version=x.version AND r.state IN ('processing','exception')""",
                now(),
                now(),
            )
        for row in queued:
            if not self.db.cfg.demo and self.active:
                break
            service = row["service"]
            if service in self.active:
                continue
            ref = engine.acquire(self.db, service=service)
            if not ref:
                continue
            with self.db.tx(False) as t:
                policy = json.loads(
                    t.scalar(
                        "SELECT policy FROM inputs WHERE request_id=? AND version=?",
                        ref["request_id"],
                        ref["version"],
                    )
                )
                consumed = engine.consumed(t, ref["request_id"])
            remaining = policy["max_seconds"] - consumed["elapsed"] / 1000
            if remaining <= 0:
                self.fail(ref, "执行时长超过本单上限")
                continue
            start = time.monotonic()
            try:
                proc = launch(self.db.cfg, ref)
            except (OSError, subprocess.SubprocessError):
                self.fail(ref, "无法启动受控执行环境")
                continue
            self.active[service] = Slot(
                ref, proc, start + remaining, start + min(2, self.db.cfg.lease_seconds / 3)
            )

    def close(self):
        for slot in list(self.active.values()):
            terminate(slot.process)
            with self.db.tx() as t:
                if engine.current(t, slot.ref):
                    engine.interrupt(t, slot.ref, "本机服务停止")
        self.active.clear()
