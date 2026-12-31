"""Inherit the loopback socket so new requests can queue while a release restarts the API."""

import os
import socket

import uvicorn


def listener():
    pid = os.environ.pop("LISTEN_PID", None)
    count = os.environ.pop("LISTEN_FDS", None)
    os.environ.pop("LISTEN_FDNAMES", None)
    if pid != str(os.getpid()) or count != "1":
        raise RuntimeError("需要由 systemd 传入唯一的监听套接字")
    sock = socket.socket(fileno=3)
    sock.set_inheritable(False)
    if (
        sock.family != socket.AF_INET
        or sock.type != socket.SOCK_STREAM
        or sock.getsockname() != ("127.0.0.1", 18421)
        or not sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
    ):
        sock.close()
        raise RuntimeError("生产服务仅接受指定的回环监听地址")
    return sock


def main():
    with listener() as sock:
        config = uvicorn.Config(
            "services.live.application:create_app",
            factory=True,
            proxy_headers=True,
            forwarded_allow_ips="127.0.0.1",
            server_header=False,
            access_log=False,
            timeout_keep_alive=5,
            timeout_graceful_shutdown=24,
            limit_concurrency=32,
            backlog=128,
        )
        service = uvicorn.Server(config)
        service.run(sockets=[sock])
        if not service.started:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
