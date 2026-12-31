import json
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field

from services import storage
from services.api.auth import DB, Admin, Principal, permit
from services.api.files import fields_for, task_options
from services.api.requests import attachment, open_task
from services.api.trade import stage, stop
from services.catalog import REGISTRATION
from services.db import now, pack, sha, uid
from services.references import require_proof, review_topics
from services.security import Reason, check, require, reveal
from services.workflows.engine import schedule

router = APIRouter()
QueueUser = Annotated[Principal, permit("admin", "support", "reviewer", "pilot")]
ReviewUser = Annotated[Principal, permit("admin", "reviewer", "pilot")]


def accessible(t, rid, actor):
    req = t.one("SELECT * FROM requests WHERE id=?", rid)
    require(req)
    if actor.role != "admin":
        require((actor.role == "pilot") == (req["service"] == "pilot"), "业务空间隔离", 403)
    return req


def touch(t, req, actor, action, reason):
    t.audit(req["id"], actor.id, action, reason)
    t.insert(
        "costs",
        id=uid(),
        right_id=req["right_id"],
        kind="touch",
        cents=0,
        seconds=0,
        actor=actor.id,
        at=now(),
    )


def ensure_resumable(t, req):
    if req["service"] in REGISTRATION:
        require(
            not t.one(
                """SELECT id FROM case_events WHERE request_id=? AND
             (status='unknown' OR (kind='issued' AND status='confirmed'))""",
                req["id"],
            ),
            "请先核实已有回执或完成核发记录复核",
            409,
        )
    if req["service"] == "app":
        require(
            not t.one(
                "SELECT channel FROM markets WHERE request_id=? AND receipt IS NOT NULL", req["id"]
            ),
            "已有市场回执，禁止变更整单资料",
            409,
        )


@router.get("/ops/requests")
def queue(db: DB, actor: QueueUser):
    with db.tx(False) as t:
        return t.all(
            """SELECT r.id,r.service,r.stage,r.state,r.handler,r.updated,r.due,r.created,
                     k.due AS task_due, (SELECT COUNT(*) FROM tickets a WHERE a.ref=r.id AND a.state='open') AS incidents
                     FROM requests r LEFT JOIN tasks k ON k.request_id=r.id AND k.state='pending'
                     WHERE (?='admin' OR (?='pilot' AND r.service='pilot') OR (? IN ('support','reviewer') AND r.service!='pilot'))
                     ORDER BY CASE WHEN r.state='exception' OR EXISTS(SELECT 1 FROM tickets z WHERE z.ref=r.id AND z.state='open') THEN 0
                     WHEN r.state IN ('closed','released','draft') THEN 4
                     WHEN COALESCE(k.due,r.due) <= ? THEN 1
                     WHEN r.state IN ('review','case') THEN 2 ELSE 3 END, COALESCE(k.due,r.due),r.id""",
            actor.role,
            actor.role,
            actor.role,
            now() + 86400000,
        )


def decode_run(t, row):
    return {
        **row,
        "versions": json.loads(row["versions"]),
        "evidence": json.loads(reveal(t.cfg, row["id"], row["evidence"])) if row["evidence"] else None,
        "history": t.all("SELECT * FROM attempts WHERE run_id=? ORDER BY attempt", row["id"]),
    }


def current_collation(t, req):
    return current_artifacts(t, req) if req["service"] in REGISTRATION else set()


def current_artifacts(t, req):
    """Never fall back to an old packet while a corrected input or retry is in flight."""
    if not req["authority"] or req["state"] == "closed":
        return set()
    run = t.one(
        """SELECT id,state,evidence FROM runs WHERE request_id=? AND version=? AND channel=''
           ORDER BY generation DESC LIMIT 1""",
        req["id"],
        req["version"],
    )
    if not run or run["state"] != "succeeded" or not run["evidence"]:
        return set()
    evidence = json.loads(reveal(t.cfg, run["id"], run["evidence"]))
    return {a["file"] for a in evidence.get("artifacts", [])}


def live_staging(t, req):
    """Use the same file list for the desk and individual downloads."""
    if t.cfg.demo or not req["authority"] or req["state"] == "closed":
        return set()
    if req["service"] == "app":
        return current_market_files(t, req)
    visible = current_artifacts(t, req)
    visible.update(
        row["blob_id"]
        for row in t.all(
            "SELECT blob_id FROM results WHERE request_id=? AND status='candidate'", req["id"]
        )
    )
    if req["service"] in REGISTRATION:
        visible.update(
            row["evidence"]
            for row in t.all(
                "SELECT evidence FROM case_events WHERE request_id=? AND status='confirmed'", req["id"]
            )
        )
    return visible


def current_market_files(t, req):
    if req["service"] != "app" or not req["authority"] or req["state"] == "closed":
        return set()
    return {
        item["blob_id"]
        for item in t.all(
            """SELECT s.blob_id FROM results s JOIN runs r ON s.run_id=r.id
               JOIN markets m ON s.request_id=m.request_id AND m.channel=s.channel
               WHERE s.request_id=? AND r.version=? AND r.generation=m.generation
               AND r.state='succeeded' AND s.kind='market' AND s.status='candidate'""",
            req["id"],
            req["version"],
        )
    }


def review_token(rows):
    # The approval must refer to the specific files displayed to the reviewer.
    return sha(pack(sorted((r["id"], r["blob_id"], r["kind"], r["name"]) for r in rows)).encode())


@router.get("/ops/requests/{rid}")
def detail(rid: str, db: DB, actor: QueueUser):
    with db.tx(False) as t:
        req = accessible(t, rid, actor)
        fields = fields_for(t, req)
        result = {
            k: req[k]
            for k in (
                "id",
                "right_id",
                "service",
                "stage",
                "state",
                "handler",
                "due",
                "submitted",
                "updated",
                "version",
                "authority",
            )
        }
        result.update(
            replacing=bool(req["active_set"] and req["state"] != "released"),
            timeline=t.all("SELECT stage,at FROM progress WHERE request_id=? ORDER BY seq", rid),
            tasks=t.all(
                "SELECT id,kind,slot,label,due,state,done FROM tasks WHERE request_id=? ORDER BY created",
                rid,
            ),
            options=task_options(t, req, fields),
            taskBlocked=bool(
                t.one(
                    """SELECT id FROM case_events WHERE request_id=? AND
                (status='unknown' OR (kind='issued' AND status='confirmed'))""",
                    rid,
                )
                or t.one("SELECT channel FROM markets WHERE request_id=? AND receipt IS NOT NULL", rid)
            ),
            tickets=t.all("SELECT * FROM tickets WHERE ref=? ORDER BY created DESC", rid),
        )
        if actor.role == "support":
            return result
        snapshot = t.one(
            "SELECT policy,digest,manifest FROM inputs WHERE request_id=? AND version=?",
            rid,
            req["version"],
        )
        originals = set()
        if snapshot:
            result.update(policy=json.loads(snapshot["policy"]), digest=snapshot["digest"])
            topics = review_topics(req["service"], result["policy"])
            if topics:
                result["referenceTopics"] = topics
            originals = {item["id"] for item in json.loads(snapshot["manifest"]).values()}
        packets = current_collation(t, req)
        market_files = current_market_files(t, req)
        permitted = live_staging(t, req)
        result.update(
            fields=fields if req["submitted"] else {},
            runs=[
                decode_run(t, row)
                for row in t.all(
                    """SELECT id,state,attempts,version,channel,generation,started,
                  finished,error,cost,steps,versions,evidence FROM runs WHERE request_id=? ORDER BY created DESC""",
                    rid,
                )
            ],
            candidates=t.all(
                """SELECT s.id,s.name,s.kind,s.channel,s.blob_id,b.digest,b.size FROM results s LEFT JOIN blobs b
                              ON b.id=s.blob_id WHERE s.request_id=? AND s.status='candidate' ORDER BY s.name""",
                rid,
            ),
            files=[
                b
                for b in t.all(
                    """SELECT id,name,size,digest,slot,area,expires FROM blobs WHERE request_id=? AND deleted IS NULL
                             AND area!='final' ORDER BY created DESC""",
                    rid,
                )
                if (b["area"] != "original" or b["id"] in originals)
                and (t.cfg.demo or b["area"] != "staging" or b["id"] in permitted)
                and (b["slot"] != "collation" or b["id"] in packets)
                and (req["service"] != "app" or b["area"] != "staging" or b["id"] in market_files)
            ]
            if req["submitted"]
            else [],
            audit=t.all(
                "SELECT at,actor,action,reason,trace FROM audit WHERE ref=? ORDER BY at DESC", rid
            ),
            markets=t.all("SELECT * FROM markets WHERE request_id=?", rid),
            receipts=t.all("SELECT * FROM case_events WHERE request_id=? ORDER BY recorded DESC", rid),
            events=t.all(
                "SELECT id,kind,status,tries,error,created FROM events WHERE ref=? ORDER BY created", rid
            ),
        )
        if result["candidates"]:
            result["reviewToken"] = review_token(result["candidates"])
        if not t.cfg.demo:
            from services.live.receipts import downloads_for_review

            downloaded = downloads_for_review(t, actor.id, rid)
            required = (
                packets if req["state"] == "case" else {row["blob_id"] for row in result["candidates"]}
            )
            result["reviewDownloads"] = {key: downloaded.get(key) for key in required if key}
        return result


class Task(Reason):
    kind: Literal["file", "sign", "authorize", "identity"]
    slot: str = ""
    hours: int = Field(default=72, ge=1, le=168)


@router.post("/ops/requests/{rid}/tasks")
def task(rid: str, body: Task, db: DB, actor: QueueUser):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        ensure_resumable(t, req)
        require(
            req["stage"] not in ("submitted", "accepted")
            or body.kind in ("sign", "authorize", "identity"),
            "已送办，材料补正请在登记办件核对通知原件",
            409,
        )
        key = open_task(t, req, body.kind, body.slot, body.hours, actor.id, body.reason)
        touch(t, req, actor, "请求补充", body.reason)
        return {"id": key}


@router.post("/ops/requests/{rid}/takeover")
def takeover(rid: str, body: Reason, db: DB, actor: ReviewUser):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        require(
            req["state"] in ("review", "processing", "queued", "case", "exception", "market_review"),
            "当前状态不能接管",
            409,
        )
        if req["service"] in REGISTRATION:
            ensure_resumable(t, req)
        if req["service"] == "app":
            require(
                t.one("SELECT channel FROM markets WHERE request_id=? AND receipt IS NULL", rid),
                "各市场结论已核实，不能重新接管",
                409,
            )
        t.execute("UPDATE requests SET handler=?,state='hold' WHERE id=?", (actor.id, rid))
        t.cancel_runs(rid)
        touch(t, req, actor, "暂停并接管", body.reason)
        return {"ok": True}


class Retry(Reason):
    channel: str = ""


@router.post("/ops/requests/{rid}/retry")
def retry(rid: str, body: Retry, db: DB, actor: ReviewUser):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        require(
            req["state"] in ("exception", "hold", "review", "case") and req["authority"],
            "当前状态不可重跑",
            409,
        )
        if req["service"] in REGISTRATION:
            ensure_resumable(t, req)
        if req["service"] == "app":
            market = t.one("SELECT * FROM markets WHERE request_id=? AND channel=?", rid, body.channel)
            check(market and market["state"] in ("failed", "queued", "prepared"), "请选择需重跑的市场")
        else:
            check(not body.channel, "该套餐不支持市场重跑")
        key = schedule(t, req, body.channel, retry=True)
        # A takeover cancelled every pending run. Resume unfinished siblings
        # without invalidating any already prepared files or agency receipts.
        if req["service"] == "app" and req["state"] == "hold":
            for row in t.all(
                "SELECT channel FROM markets WHERE request_id=? AND state='queued' AND channel!=?",
                rid,
                body.channel,
            ):
                schedule(t, req, row["channel"], retry=True)
        touch(t, req, actor, "重跑内部处理", body.reason)
        return {"run": key}


@router.post("/ops/requests/{rid}/rebuild")
def rebuild(rid: str, body: Reason, db: DB, actor: ReviewUser):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        require(
            req["service"] == "manual"
            and req["state"] == "released"
            and req["active_set"]
            and req["authority"],
            "仅允许重新排版已放行的有效说明书",
            409,
        )
        key = schedule(t, req, retry=True)
        touch(t, req, actor, "重新生成说明书，保留现行版本", body.reason)
        return {"run": key}


@router.post("/ops/requests/{rid}/revoke")
def withdraw(rid: str, body: Reason, db: DB, actor: ReviewUser):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        require(req["authority"] and req["state"] != "closed", "已关闭", 409)
        stop(t, rid, "withdrawn", "已撤回本单授权，相关办理和领取已停止。")
        if req["stage"] in ("submitted", "accepted", "issued"):
            t.ticket(rid, "向机构核对撤回结果")
        touch(t, req, actor, "授权撤回", body.reason)
        return {"ok": True}


@router.post("/ops/requests/{rid}/files/{key}")
def inspect_file(rid: str, key: str, body: Reason, db: DB, actor: ReviewUser):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        require(req["submitted"] and req["authority"] and req["state"] != "closed")
        blob = t.one("SELECT * FROM blobs WHERE id=? AND request_id=?", key, rid)
        require(blob)
        if not t.cfg.demo and blob["area"] == "staging":
            require(key in live_staging(t, req))
        if blob["area"] == "original":
            manifest = t.scalar(
                "SELECT manifest FROM inputs WHERE request_id=? AND version=?", rid, req["version"]
            )
            require(manifest and json.loads(manifest).get(blob["slot"], {}).get("id") == key)
        elif req["service"] == "app":
            require(key in current_market_files(t, req))
        elif blob["slot"] == "collation":
            require(key in current_collation(t, req))
        data = storage.get(t, rid, key, "original", "staging", "pilot")
        if not t.cfg.demo:
            t.execute(
                """INSERT INTO live_reviews(account,request_id,blob_id,digest,at) VALUES (?,?,?,?,?)
                  ON CONFLICT(account,request_id,blob_id) DO UPDATE SET digest=excluded.digest,at=excluded.at""",
                (actor.id, rid, key, sha(data), now()),
            )
        touch(t, req, actor, "复核文件 " + key, body.reason)
        return attachment(data, blob["name"])


def publish(t, req, actor, reason, expected=None):
    rid = req["id"]
    if req["state"] == "released":
        return {"ok": True}
    require(req["state"] == "review" and req["authority"], "尚未完成生产与校核", 409)
    require(
        t.one("SELECT id FROM rights WHERE id=? AND state='bound'", req["right_id"]), "权益已冻结", 409
    )
    require(
        not t.one("SELECT id FROM tasks WHERE request_id=? AND state='pending'", rid),
        "待办尚未完成",
        409,
    )
    rows = t.all("SELECT * FROM results WHERE request_id=? AND status='candidate'", rid)
    svc = req["service"]
    require(rows and len({i["set_id"] for i in rows}) == 1, "待放行结果不完整", 409)
    require(review_token(rows) == expected, "待放行版本已变化，请重新核对文件", 409)
    policy = json.loads(
        t.scalar("SELECT policy FROM inputs WHERE request_id=? AND version=?", rid, req["version"])
    )
    if not t.cfg.demo:
        from services.live.receipts import require_read

        for row in rows:
            require_read(t, actor.id, rid, row["blob_id"])
    if svc != "app":
        require_proof(t, req, candidates=None if svc in REGISTRATION else rows)
    if svc in REGISTRATION:
        if t.cfg.demo:
            from services.api.registration import verify_release
        else:
            from services.live.receipts import verify_release

        verify_release(t, req, rows, policy)
    elif svc == "app":
        channels = t.all("SELECT channel,state FROM markets WHERE request_id=?", rid)
        terminal = ("listed", "approved", "rejected") if policy["agency"] else ("prepared",)
        require(
            sorted(r["channel"] for r in rows) == sorted(policy["markets"])
            and sorted(c["channel"] for c in channels) == sorted(policy["markets"])
            and all(r["kind"] == "market" and r["blob_id"] for r in rows)
            and all(c["state"] in terminal for c in channels),
            "市场材料或审核结果尚未齐全",
            409,
        )
    else:
        require(sorted(r["kind"] for r in rows) == sorted(policy["outputs"]), "套餐交付清单不一致", 409)
        if svc == "acceptance":
            require(
                not t.one(
                    """SELECT id FROM facts WHERE request_id=? AND version=? AND valid=0""",
                    rid,
                    req["version"],
                ),
                "证据已变更，请重新生成",
                409,
            )
    set_id = uid("SET-")
    t.execute("UPDATE results SET status='superseded' WHERE request_id=? AND status='active'", (rid,))
    for row in rows:
        key = None
        if row["blob_id"]:
            data = storage.get(t, rid, row["blob_id"], "staging", "pilot")
            if svc == "app":
                from services.api.markets import checked_material

                checked_material(t, req, row, data)
            key = storage.put(
                t, rid, "pilot" if svc == "pilot" else "final", row["kind"], row["name"], data
            )
        t.execute(
            "UPDATE results SET set_id=?,blob_id=?,released=?,status='active' WHERE id=?",
            (set_id, key, now(), row["id"]),
        )
    t.execute(
        "UPDATE requests SET state='released',released=?,updated=?,active_set=? WHERE id=?",
        (now(), now(), set_id, rid),
    )
    stage(t, rid, "issued" if svc in REGISTRATION else "ready")
    touch(t, req, actor, "核对并放行", reason)
    t.event("released", rid, req["version"], suffix=set_id)
    if req["active_set"]:
        t.event("notice", rid, req["version"], "replaced", suffix=set_id)
    return {"ok": True}


class Release(Reason):
    expected: str | None = Field(default=None, max_length=64)


@router.post("/ops/requests/{rid}/release")
def release(rid: str, body: Release, db: DB, actor: ReviewUser):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        return publish(t, req, actor, body.reason, body.expected)


@router.get("/ops/events")
def outbox(db: DB, actor: Admin):
    with db.tx(False) as t:
        return t.all("SELECT * FROM events ORDER BY created DESC LIMIT 200")


@router.post("/ops/events/{key}/redeliver")
def redeliver(key: str, body: Reason, actor: Admin, db: DB):
    with db.tx() as t:
        require(
            t.execute(
                "UPDATE events SET status='pending',available=?,tries=0 WHERE id=? AND status='failed'",
                (now(), key),
            ).rowcount,
            "仅可重新投递失败事件",
            409,
        )
        t.audit(key, actor.id, "重新投递", body.reason)
        return {"ok": True}


@router.get("/ops/tickets")
def tickets(
    db: DB,
    actor: Annotated[Principal, permit("admin", "reviewer", "support", "finance", "pilot", "marketing")],
):
    with db.tx(False) as t:
        return t.all(
            "SELECT * FROM tickets WHERE owner=? OR ?='admin' ORDER BY created DESC LIMIT 200",
            actor.role,
            actor.role,
        )


@router.post("/ops/tickets/{key}/resolve")
def resolve(
    key: str,
    body: Reason,
    db: DB,
    actor: Annotated[Principal, permit("admin", "reviewer", "support", "finance", "pilot", "marketing")],
):
    with db.tx() as t:
        require(
            t.execute(
                "UPDATE tickets SET state='resolved',resolution=?,resolved=? WHERE id=? AND (owner=? OR ?='admin') AND state='open'",
                (body.reason, now(), key, actor.role, actor.role),
            ).rowcount
        )
        t.audit(key, actor.id, "结案", body.reason)
        t.execute(
            """UPDATE leads SET state='resolved' WHERE state='pending' AND id IN
               (SELECT ref FROM tickets WHERE id=? AND owner='marketing' AND kind='售前范围核对')""",
            (key,),
        )
        return {"ok": True}
