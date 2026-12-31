"""Customer projections and the immutable input boundary."""

import json
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Response
from pydantic import Field

from services import storage
from services.api.auth import DB, Customer
from services.api.files import attach, fields_for, owned, task_options
from services.api.trade import stage
from services.catalog import (
    CATALOG,
    DAY,
    LIVE_COLLATION,
    LIVE_MARKETS,
    MARKETS,
    REGISTRATION,
    SOFTWARE_COLLATION,
    active,
    pilot_exceptions,
    validate_fields,
)
from services.db import now, pack, sha, uid
from services.references import snapshot as reference_snapshot
from services.security import Body, check, protect, protect_json, require, reveal
from services.workflows import quotes

router = APIRouter()


def projection(t, req, *, detail=True):
    rid, service = req["id"], req["service"]
    item = {k: req[k] for k in ("id", "service", "stage", "updated", "notice")}
    item.update(name=CATALOG[service]["name"], test=t.cfg.demo)
    if req["active_set"] and not req["deliver"]:
        item.update(stage="paused", notice="领取已临时暂停，恢复后可在此查看。")
    if req["active_set"] and req.get("expired"):
        item.update(stage="expired", notice="已过领取期限，请联系原店铺。")
    if not detail:
        return item
    item["timeline"] = t.all("SELECT stage,at FROM progress WHERE request_id=? ORDER BY seq", rid)
    if req["stage"] in ("rejected", "refunded", "withdrawn", "expired", "draft_expired"):
        return item
    if req["stage"] == "draft":
        item["draft"] = {
            "fields": fields_for(t, req),
            "revision": req["revision"],
            "files": t.all(
                """SELECT a.slot,b.name,b.size FROM attachments a JOIN blobs b ON a.blob_id=b.id
                           WHERE a.request_id=? AND b.deleted IS NULL AND b.expires>?""",
                rid,
                now(),
            ),
            "markets": json.loads(req["policy"])["markets"],
            "agency": json.loads(req["policy"])["agency"],
        }
        if service == "pilot" and (entry := quotes.current(t, rid)):
            item["draft"]["quote"] = entry
        return item
    if service == "app":
        public_states = {
            "prepared": "材料已整理",
            "failed": "待处理",
            "approved": "审核通过",
            "listed": "已上线",
            "rejected": "审核未通过",
        }
        item["markets"] = [
            {"channel": m["channel"], "state": public_states.get(m["state"], "办理中")}
            for m in t.all("SELECT channel,state FROM markets WHERE request_id=? ORDER BY channel", rid)
        ]
    task = t.one(
        """SELECT id,kind,slot,label,content,due FROM tasks WHERE request_id=?
                  AND state='pending' AND due>?""",
        rid,
        now(),
    )
    if task:
        if task["content"]:
            task["content"] = reveal(t.cfg, "task/" + task["id"], task["content"])
        item["task"] = task
    if req["active_set"] and req["authority"] and req["deliver"] and req["entitlement"] == "bound":
        entries = t.all(
            """SELECT r.id,r.name,r.kind,r.link,b.expires,b.deleted FROM results r
                         LEFT JOIN blobs b ON r.blob_id=b.id WHERE r.request_id=? AND r.set_id=? AND r.status='active'
                         ORDER BY r.name""",
            rid,
            req["active_set"],
        )
        if entries and all(
            (e["link"] and req["released"] + t.cfg.keep_days * DAY > now())
            or (e["expires"] and not e["deleted"] and e["expires"] > now())
            for e in entries
        ):
            item["results"] = [
                {k: e[k] for k in ("id", "name", "kind", "link", "expires")} for e in entries
            ]
        else:
            item.update(stage="expired", notice="已过领取期限，请联系原店铺。")
    return item


@router.get("/me/requests")
def mine(actor: Customer, db: DB):
    with db.tx(False) as t:
        return [
            projection(t, r, detail=False)
            for r in t.all(
                """SELECT r.*,p.deliver,EXISTS(SELECT s.id FROM results s LEFT JOIN blobs b ON s.blob_id=b.id
                         WHERE s.request_id=r.id AND s.set_id=r.active_set AND s.status='active' AND
                         (b.deleted IS NOT NULL OR b.expires<=? OR (s.kind='guide' AND s.released<=?))) AS expired
                         FROM requests r JOIN packages p ON r.service=p.id
                         WHERE r.owner=? ORDER BY r.updated DESC""",
                now(),
                now() - t.cfg.keep_days * DAY,
                actor.id,
            )
        ]


@router.get("/me/requests/{rid}")
def detail(rid: str, actor: Customer, db: DB):
    with db.tx(False) as t:
        return projection(t, owned(t, rid, actor.id))


class Draft(Body):
    fields: dict
    revision: int = Field(default=0, ge=0, strict=True)


@router.post("/requests/{rid}/draft")
def save(rid: str, body: Draft, actor: Customer, db: DB):
    with db.tx() as t:
        req = owned(t, rid, actor.id)
        require(req["stage"] == "draft" and req["entitlement"] == "bound", "需求已锁定", 409)
        require(body.revision == req["revision"], "其他设备已更新，请刷新后继续", 409)
        if not t.cfg.demo and req["service"] == "manual":
            check(body.fields.get("source") == "上传截图", "请使用本单的实际操作截图")
        validate_fields(req["service"], body.fields)
        slots = {i["key"] for i in active(req["service"], "uploads", body.fields)}
        for item in t.all("SELECT slot FROM attachments WHERE request_id=?", rid):
            if item["slot"] not in slots:
                t.execute("DELETE FROM attachments WHERE request_id=? AND slot=?", (rid, item["slot"]))
        t.execute(
            "UPDATE requests SET fields=?,updated=?,revision=revision+1 WHERE id=?",
            (protect_json(db.cfg, rid, body.fields), now(), rid),
        )
        return {"revision": req["revision"] + 1}


class Quote(Body):
    revision: int = Field(ge=0, strict=True)
    action: Literal["request", "cancel"]
    previous: str | None = Field(default=None, pattern=r"^Q-[0-9a-f]{20}$")


@router.post("/requests/{rid}/quote")
def quote_request(rid: str, body: Quote, actor: Customer, db: DB):
    with db.tx() as t:
        req = owned(t, rid, actor.id)
        require(req["service"] == "pilot", "此套餐未开放范围核价", 409)
        require(
            req["stage"] == req["state"] == "draft"
            and req["entitlement"] == "bound"
            and req["authority"],
            "该草稿已锁定或关闭",
            409,
        )
        require(req["revision"] == body.revision, "草稿已更新，请刷新确认", 409)
        if body.action == "cancel":
            entry = quotes.current(t, rid)
            require(entry and entry["id"] == body.previous, "核价记录已更新，请刷新确认", 409)
            require(entry["state"] != "resolved", "本次核价已结束", 409)
            if entry["state"] == "pending":
                t.audit(rid, actor.id, "撤回试点售前核价")
            return quotes.cancel(t, rid)
        reasons = pilot_exceptions(fields_for(t, req))
        check(reasons, "当前选项无需另行核价")
        return quotes.request(t, rid, actor.id, body.previous, reasons)


def snapshot(t, req):
    rid, svc = req["id"], req["service"]
    fields = fields_for(t, req)
    if not t.cfg.demo and svc == "manual":
        check(fields.get("source") == "上传截图", "请使用本单的实际操作截图")
    validate_fields(svc, fields, True)
    files = t.all(
        """SELECT b.id,b.slot,b.digest,b.name,b.scan,b.expires,b.deleted FROM blobs b
                   JOIN attachments a ON b.id=a.blob_id AND b.request_id=a.request_id
                   WHERE a.request_id=? AND b.area='original'""",
        rid,
    )
    manifest = {b["slot"]: b for b in files}
    slots = task_options(t, req, fields) if svc == "software" else active(svc, "uploads", fields)
    for slot in slots:
        if not slot["optional"]:
            check(slot["key"] in manifest, "请上传" + slot["label"])
    check(
        all(b["scan"] == "clean" and b["expires"] > now() and not b["deleted"] for b in files),
        "请移除未完成检查或已过期的文件，重新上传",
    )
    if svc == "manual" and fields["source"] == "上传截图":
        check(manifest, "请至少上传一张截图")
    version = req["version"] + 1
    if version == 1:
        policy = json.loads(req["policy"])
        reference = reference_snapshot(svc, policy["markets"])
        if reference:
            policy["reference"] = reference
        if svc in REGISTRATION:
            category = fields.get("category", "软件")
            rule = t.one(
                """SELECT * FROM rules WHERE category=? AND valid_from<=?
                            ORDER BY valid_from DESC,id DESC LIMIT 1""",
                category,
                now(),
            )
            require(
                rule
                and rule["valid_until"] > now()
                and fields["authorization"] in rule["authorization"].split("/"),
                "受理规则或授权已失效，请联系原店铺",
                409,
            )
            policy["rule"] = rule
            if svc == "software":
                policy["collation"] = SOFTWARE_COLLATION if t.cfg.demo else LIVE_COLLATION
        if svc == "app":
            from services.production.market import submission_rules

            rules = submission_rules(
                fields, manifest, policy["markets"], MARKETS if t.cfg.demo else LIVE_MARKETS
            )
            for channel, rule in rules.items():
                t.insert(
                    "markets",
                    request_id=rid,
                    channel=channel,
                    rule=pack(rule),
                    state="queued",
                )
        policy["due"] = now() + 7 * DAY
        policy["outputs"] = CATALOG[svc]["outputs"]
        policy["consentAt"] = now()
    else:
        policy = json.loads(t.scalar("SELECT policy FROM inputs WHERE request_id=? AND version=1", rid))
    fingerprint = sha(pack([fields, manifest, policy]).encode())
    t.insert(
        "inputs",
        request_id=rid,
        version=version,
        fields=req["fields"],
        manifest=pack(manifest),
        digest=fingerprint,
        policy=pack(policy),
        at=now(),
    )
    t.execute(
        """UPDATE requests SET submitted=COALESCE(submitted,?),version=?,state='queued',due=?,updated=?
                 WHERE id=?""",
        (now(), version, policy["due"], now(), rid),
    )
    t.cancel_runs(rid)
    t.execute("UPDATE results SET status='superseded' WHERE request_id=? AND status='candidate'", (rid,))
    t.event("produce", rid, version)
    return version


class Submit(Body):
    revision: int | None = Field(default=None, ge=0, strict=True)


@router.post("/requests/{rid}/submit")
def submit(rid: str, body: Submit, actor: Customer, db: DB):
    with db.tx() as t:
        req = owned(t, rid, actor.id)
        require(req["entitlement"] == "bound" and req["authority"], "该订单已关闭", 409)
        if req["stage"] == "draft":
            require(body.revision == req["revision"], "草稿已更新，请刷新确认", 409)
            snapshot(t, req)
            if req["service"] == "pilot":
                quotes.cancel(t, rid)
            stage(t, rid, "received")
            t.audit(rid, actor.id, "锁定需求")
        return {"id": rid, "submitted": True}


TASKS = {
    "sign": (
        "本人签署",
        "我已阅读本单名称、版本、权利人和申请信息，确认材料真实并同意按约定范围办理。演练确认不代替官方签署。",
    ),
    "identity": (
        "本人实名核验",
        "请在受理方指定入口完成实名手续，完成后确认。本次为演练，请勿填写证件信息。",
    ),
    "authorize": (
        "确认办理授权",
        "仅授权本单约定的材料整理和办理。签章、付款和扩展授权需本人另行办理。",
    ),
}


def open_task(t, req, kind, slot, hours, actor, reason, *, resume=None, due=None):
    rid = req["id"]
    require(
        req["state"] not in ("draft", "waiting", "closed", "released") and not req["active_set"],
        "当前状态不能新增待办",
        409,
    )
    if kind in ("file", "correction"):
        spec = next((s for s in task_options(t, req, fields_for(t, req)) if s["key"] == slot), None)
        check(spec, "仅允许指定原套餐材料")
        label, content = ("请补充" if kind == "file" else "请补正") + spec["label"], None
        if kind == "correction":
            content = (
                "截止时间按已核对的演练通知填写。"
                if due
                else "此为演练待办时限，机构期限以正式通知为准。"
            )
    else:
        check(req["service"] in REGISTRATION and kind in TASKS and not slot, "此订单不适用本人手续")
        label, content = TASKS[kind]
        if not t.cfg.demo:
            content = {
                "identity": "请在受理机构的官方入口完成实名核验。请勿在这里填写证件、密码或验证码。",
                "sign": "请在受理机构指定渠道完成本人签署。此处仅记录办理进度，不能代替签署。",
                "authorize": "请核实本单授权范围并在约定渠道完成授权手续。此处仅记录进度。",
            }[kind]
        if kind == "sign":
            fields = fields_for(t, req)
            content = (
                "　".join([fields["title"], fields["version"], fields["owner"], fields["authorization"]])
                + "。"
                + content
            )
    if not t.cfg.demo and kind == "correction":
        content = "请按受理机构的正式补正通知提交指定材料。"
    key = uid("K-")
    t.insert(
        "tasks",
        id=key,
        request_id=rid,
        kind=kind,
        slot=slot,
        label=label,
        content=protect(t.cfg, "task/" + key, content) if content else None,
        state="pending",
        due=due if due is not None else now() + hours * 3600000,
        created=now(),
        resume=resume or req["state"],
    )
    t.execute("UPDATE requests SET state='waiting',notice=NULL,updated=? WHERE id=?", (now(), rid))
    t.cancel_runs(rid)
    t.event("notice", rid, req["version"], "task", suffix=key)
    t.audit(rid, actor, "指定本人待办", reason)
    return key


class Complete(Body):
    file: str | None = None
    confirmed: bool = False


@router.post("/me/tasks/{key}/complete")
def complete(key: str, body: Complete, actor: Customer, db: DB):
    with db.tx() as t:
        task = t.one("SELECT * FROM tasks WHERE id=?", key)
        require(task)
        rid = task["request_id"]
        req = owned(t, rid, actor.id)
        require(req["authority"] and req["entitlement"] == "bound", "已停止办理", 409)
        if task["state"] == "done":
            return {"ok": True}
        require(
            req["state"] == "waiting" and task["state"] == "pending" and task["due"] > now(),
            "待办已失效，请联系原店铺",
            409,
        )
        if task["kind"] in ("file", "correction"):
            check(body.file and not body.confirmed, "请上传指定文件")
            require(
                t.one(
                    """SELECT id FROM uploads WHERE task_id=? AND request_id=? AND slot=?
                           AND blob_id=? AND state='done'""",
                    key,
                    rid,
                    task["slot"],
                    body.file,
                ),
                "补件与本次待办不符",
                422,
            )
            attach(t, rid, task["slot"], body.file)
            snapshot(t, req)
        else:
            check(not body.file and body.confirmed, "请确认已完成本人手续")
            if task["resume"] in ("queued", "processing", "exception"):
                snapshot(t, req)
            else:
                t.execute(
                    "UPDATE requests SET state=?,updated=? WHERE id=?", (task["resume"], now(), rid)
                )
        evidence = body.file or sha(reveal(t.cfg, "task/" + key, task["content"]).encode())
        t.execute("UPDATE tasks SET done=?,state='done',evidence=? WHERE id=?", (now(), evidence, key))
        t.audit(rid, actor.id, "完成指定手续", trace=key)
        return {"ok": True}


def attachment(data, name):
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/me/results/{key}/download")
def download(key: str, db: DB, actor: Customer):
    with db.tx() as t:
        item = t.one(
            """SELECT s.*,r.service FROM results s
                     JOIN requests r ON r.id=s.request_id AND r.active_set=s.set_id
                     JOIN rights e ON e.id=r.right_id JOIN packages p ON r.service=p.id
                     JOIN orders o ON o.id=e.order_id
                     WHERE s.id=? AND r.owner=? AND e.owner=? AND e.state='bound' AND p.deliver=1
                     AND r.authority=1 AND o.refunded IS NULL AND s.status='active' AND r.state!='closed'
                     AND NOT EXISTS(SELECT 1 FROM results f JOIN blobs b ON b.id=f.blob_id
                                    WHERE f.request_id=r.id AND f.set_id=r.active_set AND f.status='active'
                                    AND (b.deleted IS NOT NULL OR b.expires<=? OR b.scan!='clean'))""",
            key,
            actor.id,
            actor.id,
            now(),
        )
        require(item and item["blob_id"])
        rid = item["request_id"]
        data = storage.get(t, rid, item["blob_id"], "pilot" if item["service"] == "pilot" else "final")
        t.insert("downloads", id=uid(), result_id=key, request_id=rid, account=actor.id, at=now())
        t.audit(rid, actor.id, "本人领取", trace=key)
        t.event("collected", rid)
        return attachment(data, item["name"])
