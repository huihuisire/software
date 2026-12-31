"""One local entry point shared by CI and development."""

import argparse
import os
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

from services.catalog import seed
from services.config import ROOT, Settings
from services.db import Database

PYTHON = sys.executable
NPM = "npm.cmd" if os.name == "nt" else "npm"


def prepare(cfg):
    db = Database(cfg)
    db.migrate()
    seed(db)
    return db


def worker_env(cfg):
    safe = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "HOME",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "PATHEXT",
        "TEMP",
        "TMP",
        "LANG",
        "LC_ALL",
        "PLAYWRIGHT_BROWSERS_PATH",
        "YEZHOU_CHROME",
        "YEZHOU_ISOLATION",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in safe}
    env.update(YEZHOU_HOME=str(cfg.home), PYTHONUTF8="1", YEZHOU_MODE="demo")
    if cfg.dsn:
        env["YEZHOU_DEMO_DSN"] = cfg.dsn
    return env


def spawn_worker(cfg, kind):
    return subprocess.Popen(
        [PYTHON, "-m", "services.workflows.worker", kind],
        cwd=ROOT,
        env=worker_env(cfg),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


@contextmanager
def instance_lock(home):
    """The OS releases the lock on crash. Keep it outside the cleanup target."""
    lock = home.parent / ("." + home.name + ".lock")
    with lock.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("此演练目录已有服务运行，请先停止并等待退出") from exc
        yield


def serve(cfg, port, workers=True):
    with instance_lock(cfg.home):
        _serve(cfg, port, workers)


def _serve(cfg, port, workers):
    import uvicorn

    from services.api.app import create_app

    app = create_app(cfg)
    stop = cfg.home / "stop"
    stop.unlink(missing_ok=True)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            access_log=False,
            log_level="warning",
            # Let HTTPX discard idle connections at 5 s before the server closes them.
            timeout_keep_alive=10,
        )
    )
    children = {}
    done = threading.Event()

    def supervise():
        while not done.wait(0.5):
            if stop.exists():
                server.should_exit = True
                return
            if workers and server.started:
                for name in ("workflow", "production"):
                    if name not in children or children[name].poll() is not None:
                        children[name] = spawn_worker(cfg, name)

    guard = threading.Thread(target=supervise, daemon=True)
    guard.start()
    print(f"页舟演练 http://127.0.0.1:{port}/  运营 http://127.0.0.1:{port}/ops/", flush=True)
    try:
        server.run()
    finally:
        done.set()
        stop.touch()
        guard.join(3)
        for child in children.values():
            if child.poll() is None:
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    from services.workflows.supervisor import terminate

                    terminate(child)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=(
            "init",
            "start",
            "stop",
            "clean",
            "test",
            "verify",
            "load",
            "benchmark",
            "rehearse",
            "backup",
            "restore",
            "release",
            "reconcile",
            "cleanup",
            "drain",
        ),
    )
    parser.add_argument("--port", type=int, default=8321)
    parser.add_argument("--no-workers", action="store_true")
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    cmd = args.command
    if cmd == "clean":
        path = (ROOT / "work" / "demo").resolve()
        if (
            not args.yes
            or path.parent != ROOT / "work"
            or path.name != "demo"
            or path != Path(os.getenv("YEZHOU_HOME", path)).resolve()
            or os.getenv("YEZHOU_DEMO_DSN")
        ):
            parser.error("仅允许清理默认本地演练目录，先 stop 并加 --yes")
        if path.is_dir():
            with instance_lock(path):
                shutil.rmtree(path)
        return
    if cmd == "test":
        subprocess.run([PYTHON, "-m", "pytest"], check=True, cwd=ROOT)
        return
    if cmd == "restore":
        from infra.ops import restore

        restore(args.source, args.target)
        return
    if cmd in ("verify", "load", "benchmark", "rehearse"):
        from infra import verify

        getattr(verify, cmd)(args)
        return
    if cmd == "release":
        from infra.ops import release

        release(None, args)
        return
    cfg = Settings.local()
    if cmd == "start":
        if not (ROOT / "dist" / "index.html").is_file():
            subprocess.run([NPM, "run", "build"], cwd=ROOT, check=True)
        serve(cfg, args.port, not args.no_workers)
    elif cmd == "stop":
        (cfg.home / "stop").touch()
    elif cmd == "init":
        prepare(cfg)
        print("本地数据库、账号和套餐已初始化")
    elif cmd == "drain":
        from services.workflows.engine import drain

        print(drain(prepare(cfg)))
    else:
        from infra import ops

        getattr(ops, cmd)(prepare(cfg), args)


if __name__ == "__main__":
    main()
