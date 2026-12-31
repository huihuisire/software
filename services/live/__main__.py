import argparse
import os
import signal
import socket
import time

from services.db import now
from services.live import identity
from services.live.runtime import connect, initialize


def ready(address):
    """Signal the service manager only once the first committed heartbeat can be read."""
    if not address:
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notice:
        notice.settimeout(3)
        notice.connect("\0" + address[1:] if address.startswith("@") else address)
        notice.sendall(b"READY=1")


def work(db):
    from services.live.guides import LIFETIME
    from services.live.recovery import maintain
    from services.workflows.engine import dispatch, maintenance
    from services.workflows.supervisor import Pool

    running = True
    notify = os.environ.pop("NOTIFY_SOCKET", None)

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    pool = Pool(db)
    next_cleanup = next_beat = 0
    next_backup = time.monotonic() + 60
    try:
        while running:
            dispatch(db)
            pool.step()
            if time.monotonic() >= next_cleanup:
                maintenance(db)
                with db.tx() as t:
                    t.execute("DELETE FROM live_resets WHERE expires<=?", (now(),))
                    t.execute("DELETE FROM live_reviews WHERE at<=?", (now() - 86400000,))
                    t.execute("DELETE FROM live_inquiries WHERE created<=?", (now() - LIFETIME,))
                next_cleanup = time.monotonic() + 60
            if time.monotonic() >= next_beat:
                with db.tx() as t:
                    t.execute(
                        """INSERT INTO settings(key,value) VALUES ('worker',?)
                      ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                        (str(now()),),
                    )
                next_beat = time.monotonic() + 10
                if notify:
                    ready(notify)
                    notify = None
            if not pool.active and time.monotonic() >= next_backup:
                maintain(db)
                next_backup = time.monotonic() + 900
            time.sleep(0.6 if pool.active else 1)
    finally:
        pool.close()
        with db.tx() as t:
            t.execute("DELETE FROM settings WHERE key='worker'")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command", choices=["init", "provision", "temporary", "close-temporary", "worker", "execute"]
    )
    command = parser.parse_args().command
    if command == "init":
        initialize()
    elif command in ("provision", "temporary"):
        identity.provision(initialize(), temporary=command == "temporary")
    elif command == "close-temporary":
        identity.revoke_temporary(connect())
    elif command == "worker":
        work(connect())
    elif command == "execute":
        from services.workflows.supervisor import execute

        execute(connect())


if __name__ == "__main__":
    main()
