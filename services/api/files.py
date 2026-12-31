import base64
import json
from typing import Annotated

from fastapi import APIRouter
from fastapi import Body as Payload
from pydantic import Field

from services import storage
from services.api.auth import DB, Customer
from services.catalog import DAY, FILING_COLLATIONS, active, operation_specs
from services.db import now, sha, uid
from services.security import Body, check, protect, require, reveal

router = APIRouter()
CHUNK = 512 * 1024


def owned(t, rid, account):
    request = t.one(
        """SELECT r.*,e.policy,e.state AS entitlement,p.deliver FROM requests r
                     JOIN rights e ON r.right_id=e.id JOIN packages p ON r.service=p.id
                     WHERE r.id=? AND r.owner=? AND e.owner=?""",
        rid,
        account,
        account,
    )
    require(request)
    return request


def fields_for(t, req):
    return json.loads(reveal(t.cfg, req["id"], req["fields"]))


def task_options(t, req, fields):
    service = req["service"]
    # A failed fixture step may be supplemented with that step's screenshot.
    # This does not grant permission to upload it in the self-capture draft.
    if service == "manual" and fields.get("source") == "自有测试站":
        return operation_specs("uploads", {})
    slots = active(service, "uploads", fields)
    if service == "software" and req["version"]:
        original = json.loads(
            t.scalar("SELECT policy FROM inputs WHERE request_id=? AND version=1", req["id"])
        )
        if original.get("collation") not in FILING_COLLATIONS:
            return [slot for slot in slots if slot["key"] in ("program", "document", "rights")]
    return slots


def authorize_slot(t, req, slot, task_id):
    rid = req["id"]
    require(req["entitlement"] == "bound" and req["authority"], "当前订单不能上传", 409)
    if task_id:
        task = t.one(
            """SELECT * FROM tasks WHERE id=? AND request_id=? AND state='pending'
                     AND due>? AND kind IN ('file','correction') AND slot=?""",
            task_id,
            rid,
            now(),
            slot,
        )
        require(task, "请仅补充指定材料", 409)
    else:
        require(req["state"] == "draft", "需求已锁定，不能修改", 409)
    fields = fields_for(t, req)
    options = task_options(t, req, fields) if task_id else active(req["service"], "uploads", fields)
    spec = next((i for i in options if i["key"] == slot), None)
    require(spec, "此项不属于当前套餐或资料方式", 422)
    return spec["types"]


class StartUpload(Body):
    slot: str = Field(pattern=r"^[a-zA-Z0-9_]{1,32}$")
    name: str = Field(min_length=3, max_length=100)
    size: int = Field(gt=0, le=12 * 1024 * 1024)
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    task: str | None = None
    revision: int | None = Field(default=None, ge=0, strict=True)


@router.post("/requests/{rid}/uploads")
def start(rid: str, body: StartUpload, db: DB, actor: Customer):
    with db.tx() as t:
        req = owned(t, rid, actor.id)
        types = authorize_slot(t, req, body.slot, body.task)
        if not t.cfg.demo:
            import shutil

            from services.live.orders import MIN_FREE

            require(
                shutil.disk_usage(t.cfg.home).free > MIN_FREE + body.size * 4,
                "服务存储空间不足，请联系原渠道",
                503,
            )
            occupied = t.scalar(
                "SELECT COALESCE(SUM(length),0) FROM uploads WHERE request_id=? AND state IN ('open','done') AND expires>?",
                rid,
                now(),
            )
            require(
                occupied + body.size <= 160 * 1024 * 1024, "本单当日材料已达容量限制，请稍后再试", 429
            )
        check(storage.extension(body.name) in types, "请按指定格式上传")
        revision = None if body.task else req["revision"]
        require(
            (body.revision is None) == bool(body.task), "缺少当前草稿版本或待办不匹配，请刷新确认", 409
        )
        if body.revision is not None and revision != body.revision:
            # The finish reply can be lost after the database commit. Recover this
            # upload only if it is still the sole change since the user's draft.
            receipt = t.one(
                """SELECT u.id FROM uploads u JOIN attachments a ON a.blob_id=u.blob_id
                   AND a.request_id=u.request_id AND a.slot=u.slot
                   WHERE u.request_id=? AND u.slot=? AND u.digest=? AND u.name=? AND u.length=?
                   AND u.task_id IS NULL AND u.base_revision=? AND u.state='done' AND u.expires>?""",
                rid,
                body.slot,
                body.sha256,
                body.name,
                body.size,
                body.revision,
                now(),
            )
            require(receipt and revision == body.revision + 1, "草稿已更新，请刷新确认", 409)
            return {"id": receipt["id"], "offset": body.size, "chunk": CHUNK}
        item = t.one(
            """SELECT * FROM uploads WHERE request_id=? AND slot=? AND digest=? AND length=?
                      AND name=? AND COALESCE(task_id,'')=? AND state='open' AND expires>?
                      AND COALESCE(base_revision,-1)=?""",
            rid,
            body.slot,
            body.sha256,
            body.size,
            body.name,
            body.task or "",
            now(),
            revision if revision is not None else -1,
        )
        if item:
            return {"id": item["id"], "offset": item["received"], "chunk": CHUNK}
        count = t.scalar("SELECT COUNT(*) FROM uploads WHERE request_id=? AND expires>?", rid, now())
        require(count < 80, "上传次数过多，请稍后再试", 429)
        key = uid("U-")
        t.insert(
            "uploads",
            id=key,
            request_id=rid,
            task_id=body.task,
            base_revision=revision,
            slot=body.slot,
            name=body.name,
            length=body.size,
            digest=body.sha256,
            expires=now() + DAY,
            state="open",
        )
        return {"id": key, "offset": 0, "chunk": CHUNK}


def upload_for(t, key, account):
    u = t.one("SELECT * FROM uploads WHERE id=? AND expires>?", key, now())
    require(u)
    req = owned(t, u["request_id"], account)
    if not u["task_id"] and u["base_revision"] is not None:
        expected = u["base_revision"] + (1 if u["state"] == "done" else 0)
        require(req["revision"] == expected, "草稿已更新，请刷新确认", 409)
    return u, authorize_slot(t, req, u["slot"], u["task_id"])


@router.put("/uploads/{key}")
def chunk(
    key: str,
    offset: int,
    body: Annotated[bytes, Payload(media_type="application/octet-stream")],
    db: DB,
    actor: Customer,
):
    check(0 < len(body) <= CHUNK, "分片大小不正确")
    with db.tx() as t:
        u, _ = upload_for(t, key, actor.id)
        require(
            u["state"] == "open" and offset == u["received"], "分片位置不正确，请重新选择文件续传", 409
        )
        check(offset + len(body) <= u["length"], "超出声明的文件大小")
        t.insert(
            "chunks",
            upload_id=key,
            start_at=offset,
            data=protect(db.cfg, key + str(offset), base64.b64encode(body).decode()),
        )
        t.execute("UPDATE uploads SET received=received+? WHERE id=?", (len(body), key))
    return {"offset": offset + len(body)}


def attach(t, rid, slot, key):
    t.execute(
        """INSERT INTO attachments(request_id,slot,blob_id) VALUES (?,?,?)
               ON CONFLICT(request_id,slot) DO UPDATE SET blob_id=excluded.blob_id""",
        (rid, slot, key),
    )


def receipt(u):
    result = {"file": u["blob_id"], "digest": u["digest"]}
    if u["base_revision"] is not None:
        result["revision"] = u["base_revision"] + 1
    return result


@router.post("/uploads/{key}/finish")
def finish(key: str, db: DB, actor: Customer):
    with db.tx(False) as t:
        u, types = upload_for(t, key, actor.id)
        if u["state"] == "done":
            return receipt(u)
        require(u["state"] == "open" and u["length"] == u["received"], "上传不完整，请继续上传", 409)
        data = b"".join(
            base64.b64decode(reveal(db.cfg, key + str(r["start_at"]), r["data"]))
            for r in t.all("SELECT * FROM chunks WHERE upload_id=? ORDER BY start_at", key)
        )
    try:
        check(len(data) == u["length"] and sha(data) == u["digest"], "文件摘要不一致，请重新上传")
        storage.scan(u["name"], data, types)
    except Exception:
        with db.tx() as t:
            t.execute("UPDATE uploads SET state='rejected' WHERE id=? AND state='open'", (key,))
            t.execute("DELETE FROM chunks WHERE upload_id=?", (key,))
        raise
    with db.tx() as t:
        u, _ = upload_for(t, key, actor.id)
        if u["state"] == "done":
            return receipt(u)
        require(u["state"] == "open", "上传状态已变化", 409)
        rid = u["request_id"]
        blob = storage.put(t, rid, "original", u["slot"], u["name"], data)
        if not u["task_id"]:
            attach(t, rid, u["slot"], blob)
            t.execute("UPDATE requests SET revision=revision+1,updated=? WHERE id=?", (now(), rid))
        t.execute("UPDATE uploads SET state='done',blob_id=? WHERE id=?", (blob, key))
        t.execute("DELETE FROM chunks WHERE upload_id=?", (key,))
        return receipt({**u, "blob_id": blob})
