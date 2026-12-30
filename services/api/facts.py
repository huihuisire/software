from fastapi import APIRouter

from services.api.auth import DB, Reviewer
from services.api.operations import accessible, touch
from services.security import Reason, require

router = APIRouter()


def scope(t, rid, actor):
    item = accessible(t, rid, actor)
    require(
        item["service"] == "acceptance" and item["authority"] and item["state"] != "closed",
        "用途或授权已失效",
        409,
    )
    return item


@router.get("/ops/requests/{rid}/facts")
def facts(rid: str, actor: Reviewer, db: DB):
    with db.tx(False) as t:
        req = scope(t, rid, actor)
        rows = t.all(
            """SELECT id,key,kind,origin,valid,version FROM facts WHERE request_id=? AND version=?
                     AND purpose='acceptance' ORDER BY key""",
            rid,
            req["version"],
        )
        for row in rows:
            row["chapters"] = [
                x["chapter"]
                for x in t.all(
                    "SELECT chapter FROM citations WHERE request_id=? AND fact_id=?", rid, row["id"]
                )
            ]
        return rows


@router.post("/ops/requests/{rid}/facts/{key}/invalidate")
def invalidate(rid: str, key: str, body: Reason, actor: Reviewer, db: DB):
    with db.tx() as t:
        req = scope(t, rid, actor)
        require(req["state"] == "review", "仅可在内部复核时标记证据变更", 409)
        require(
            t.execute(
                """UPDATE facts SET valid=0 WHERE id=? AND request_id=? AND version=?
                          AND purpose='acceptance'""",
                (key, rid, req["version"]),
            ).rowcount
        )
        chapters = [
            r["chapter"]
            for r in t.all("SELECT chapter FROM citations WHERE request_id=? AND fact_id=?", rid, key)
        ]
        t.execute("UPDATE citations SET valid=0 WHERE request_id=? AND fact_id=?", (rid, key))
        t.ticket(rid, "证据失效，请核对关联章节并指定补件")
        touch(t, req, actor, "标记证据变更 " + key, body.reason)
        return {"chapters": chapters}
