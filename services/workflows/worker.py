import argparse
import time

from services.config import Settings
from services.db import Database
from services.workflows.engine import acquire, dispatch, maintenance, process
from services.workflows.publications import tick


def loop(kind, once=False, service=None):
    db = Database(Settings.local())
    if kind == "execute":
        from services.workflows.supervisor import execute

        execute(db)
        return
    if kind == "production" and not once and not service:
        from services.workflows.supervisor import Pool

        pool = Pool(db)
        try:
            while not (db.cfg.home / "stop").exists():
                pool.step()
                time.sleep(0.25)
        finally:
            pool.close()
        return
    last = 0
    while once or not (db.cfg.home / "stop").exists():
        if kind == "workflow":
            dispatch(db)
            if time.monotonic() - last > 5:
                tick(db)
                maintenance(db)
                last = time.monotonic()
        else:
            run = acquire(db, service=service)
            if run:
                process(db, run)
        if once:
            return
        time.sleep(0.4)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["workflow", "production", "execute"])
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--service")
    args = parser.parse_args()
    loop(args.kind, args.once, args.service)
