"""Disposable local PostgreSQL check using a caller-supplied bin directory."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

from services.config import ROOT


def check(directory, pytest_args):
    exe = ".exe" if os.name == "nt" else ""

    def run(name, *args):
        subprocess.run(
            [directory / (name + exe), *args],
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="yezhou-pg-") as temp:
        folder = Path(temp)
        pw = folder / "password"
        password = secrets.token_urlsafe(32)
        pw.write_text(password + "\n", "ascii")
        data = folder / "cluster"
        run(
            "initdb",
            "-D",
            data,
            "-U",
            "yezhou_qa",
            "--pwfile=" + str(pw),
            "-A",
            "scram-sha-256",
            "--no-locale",
            "--encoding=UTF8",
            "--no-instructions",
        )
        pw.unlink()
        run(
            "pg_ctl",
            "-D",
            data,
            "-l",
            folder / "postgres.log",
            "-o",
            f"-p {port} -h 127.0.0.1",
            "-w",
            "start",
        )
        try:
            dsn = make_conninfo(
                host="127.0.0.1", port=port, user="yezhou_qa", password=password, dbname="postgres"
            )
            with psycopg.connect(dsn, autocommit=True) as conn:
                conn.execute("CREATE DATABASE yezhou_test")
                print(conn.execute("SHOW server_version").fetchone()[0], flush=True)
            env = dict(os.environ, YEZHOU_TEST_DSN=make_conninfo(dsn, dbname="yezhou_test"))
            return subprocess.run(
                [sys.executable, "-m", "pytest", "--ignore=tests/test_backup.py", *pytest_args],
                env=env,
                cwd=ROOT,
                check=False,
            ).returncode
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("传入本机 PostgreSQL 工具目录及可选 pytest 参数")
    sys.exit(check(Path(sys.argv[1]).resolve(), sys.argv[2:]))
