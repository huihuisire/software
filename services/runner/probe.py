"""Self-contained standard-library checks run inside the isolated Linux namespace."""

import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path


def expect(predicate, reason):
    if not predicate:
        raise RuntimeError(reason)


@contextmanager
def server():
    with subprocess.Popen(
        [sys.executable, "-I", "-S", "-B", "server.py", "--port", "0"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    ) as child:
        try:
            port = int(child.stdout.readline())

            def request(path, key=None, body=None, expected=200):
                connection = HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    headers = {"Authorization": "Bearer " + key} if key else {}
                    connection.request(
                        "GET" if body is None else "POST",
                        path,
                        json.dumps(body).encode() if body is not None else None,
                        headers,
                    )
                    response = connection.getresponse()
                    expect(response.status == expected, "response")
                    raw = response.read()
                    return json.loads(raw) if path != "/" else raw
                finally:
                    connection.close()

            yield request
        finally:
            child.terminate()
            child.wait(timeout=3)


def main():
    expect(Path.cwd() == Path("/work") and not os.listdir("."), "fresh file system")
    expect(not any(Path(k).exists() for k in ("/home", "/mnt", "/etc", "/root", "/run")), "host files")
    expect(set(os.environ) <= {"HOME", "PWD", "LC_CTYPE", "LANG", "TMPDIR"}, "inherited environment")
    interfaces = [name for _, name in socket.if_nameindex()]
    expect(interfaces == ["lo"], "external network interface")
    status = Path("/proc/self/status").read_text()
    caps = next(line.split()[-1] for line in status.splitlines() if line.startswith("CapEff:"))
    expect(int(caps, 16) == 0, "effective capabilities")
    expect(sum(p.name.isdigit() for p in Path("/proc").iterdir()) <= 3, "unexpected process list")
    files = json.load(sys.stdin)
    allowed = {
        "server.py",
        "app.js",
        "style.css",
        "index.html",
        "config.json",
        "README.md",
        "LICENSES.txt",
    }
    expect(set(files) == allowed, "bad manifest")
    digests = {}
    for name, encoded in files.items():
        raw = base64.b64decode(encoded, validate=True)
        Path(name).write_bytes(raw)
        digests[name] = hashlib.sha256(raw).hexdigest()
    compile(Path("server.py").read_bytes(), "server.py", "exec")
    config = json.loads(Path("config.json").read_bytes())
    entry = {
        "title": "演练记录",
        "note": "12" if config["domain"] == "库存管理" else "下一步",
        "status": config["states"][0],
    }
    with server() as request:
        expect(request("/") == Path("index.html").read_bytes(), "static document")
        expect(request("/config") == config, "configuration")
        keys = json.loads(Path("access.json").read_bytes())
        admin = keys["管理员"]
        request("/access.json", expected=404)
        request("/records", expected=401)
        request("/records", body=entry, expected=403)
        reader = keys.get("只读成员")
        if reader:
            request("/records", reader, entry, 403)
        entry.update(id=request("/records", admin, entry)["id"], status=config["states"][1])
        request("/records", admin, entry)
        expect(request("/records", admin)["items"] == [entry], "write/read")
        if reader:
            expect(request("/records", reader)["items"] == [entry], "read-only access")
    with server() as request:
        expect(request("/records", admin)["items"] == [entry], "restart")
    print(
        json.dumps(
            {
                "digests": digests,
                "interfaces": interfaces,
                "capabilities": int(caps, 16),
                "restart": True,
                "roleChecks": True,
                "python": sys.version.split()[0],
            }
        )
    )


if __name__ == "__main__":
    main()
