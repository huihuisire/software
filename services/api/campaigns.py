from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from services.api.auth import DB, Customer, Marketing
from services.api.growth import active
from services.api.requests import attachment
from services.catalog import DAY
from services.db import now, pack, uid
from services.production.content import check_copy
from services.security import Reason, check, require
from services.workflows.publications import subscribed
from services.workflows.topics import DAYS, THRESHOLD, draft, overview

router = APIRouter()


PublicService = Literal["manual", "software", "works", "acceptance", "app"]
Question = Literal["prepare", "scope", "process"]


class Topic(Reason):
    service: PublicService
    source: Question


class Drafting(Reason):
    enabled: bool = Field(strict=True)


@router.get("/ops/topics")
def topics(db: DB, actor: Marketing):
    with db.tx(False) as t:
        return {"days": DAYS, "threshold": THRESHOLD, "services": list(overview(t, now()))}


@router.post("/ops/topics/{service}")
def set_drafting(service: PublicService, body: Drafting, db: DB, actor: Marketing):
    with db.tx() as t:
        t.execute("UPDATE packages SET auto_topics=? WHERE id=?", (int(body.enabled), service))
        t.audit(service, actor.id, "恢复自动拟稿" if body.enabled else "暂停自动拟稿", body.reason)
        return {"enabled": body.enabled}


@router.post("/ops/materials")
def materials(body: Topic, db: DB, actor: Marketing):
    with db.tx() as t:
        p = active(t, body.service)
        return draft(t, body.service, body.source, p["valid_until"], now(), actor.id, body.reason)


@router.get("/ops/materials")
def library(
    db: DB, actor: Marketing, service: PublicService | None = None, topic: Question | None = None
):
    with db.tx(False) as t:
        if service or topic:
            check(service and topic, "请同时选择套餐和问题")
            return t.all(
                """SELECT * FROM materials WHERE service=? AND topic=? AND status IN ('generated','approved')
                   AND expires>? ORDER BY created DESC LIMIT 200""",
                service,
                topic,
                now(),
            )
        return t.all("SELECT * FROM materials ORDER BY created DESC LIMIT 200")


def material_for(t, key, approved=False):
    row = t.one("SELECT * FROM materials WHERE id=?", key)
    require(row)
    active(t, row["service"])
    require(row["expires"] > now() and row["status"] not in ("withdrawn", "expired"), "素材已失效", 409)
    if approved:
        require(row["status"] == "approved" and row["approved_by"], "请先进行内容预审", 409)
    check_copy(row["title"] + row["body"])
    return row


@router.post("/ops/materials/{key}/approve")
def approve(key: str, body: Reason, actor: Marketing, db: DB):
    with db.tx() as t:
        row = material_for(t, key)
        if row["status"] != "approved":
            t.execute(
                "UPDATE materials SET status='approved',approved_by=?,approved=? WHERE id=?",
                (actor.id, now(), key),
            )
            t.audit(key, actor.id, "内容预审通过", body.reason)
        return {"ok": True}


@router.get("/ops/materials/{key}/export")
def export(key: str, actor: Marketing, db: DB):
    with db.tx() as t:
        row = material_for(t, key, True)
        # Audience counts and topic identifiers belong only in the operations console.
        row.pop("interest_count", None)
        row.pop("topic", None)
        t.audit(key, actor.id, "导出待人工发布包")
        return attachment(
            pack(
                {"material": row, "action": "核对目标账号、识别标识和发布权限，未经授权不外发。"}
            ).encode(),
            key + ".json",
        )


class Schedule(Reason):
    material: str
    channel: Literal["本站", "站内营销", "图文平台", "短视频平台"]
    target: Literal["", "甲", "乙"] = ""
    due: int = Field(gt=0)


@router.post("/ops/publications")
def schedule(body: Schedule, actor: Marketing, db: DB):
    with db.tx() as t:
        row = material_for(t, body.material, True)
        ch = t.one("SELECT * FROM channels WHERE id=?", body.channel)
        old = t.one(
            "SELECT * FROM publications WHERE material=? AND channel=? AND target=?",
            body.material,
            body.channel,
            body.target,
        )
        if old:
            return old
        check(now() - 60000 <= body.due < row["expires"], "排期不在素材有效期内")
        if body.channel == "站内营销":
            require(body.target and subscribed(t, body.target), "缺少独立营销许可", 403)
            require(
                not t.one(
                    """SELECT id FROM publications WHERE target=? AND state IN ('scheduled','published','sent','unknown')
                              AND due>? AND due<?""",
                    body.target,
                    body.due - DAY,
                    body.due + DAY,
                ),
                "24 小时触达频次已达上限",
                409,
            )
        else:
            check(not body.target, "公开发布不接受个人收件人")
        allowed = (
            ch and ch["enabled"] and ch["expires"] > body.due and body.channel in ("本站", "站内营销")
        )
        pub = t.insert(
            "publications",
            id=uid("P-"),
            channel=body.channel,
            target=body.target,
            material=body.material,
            due=body.due,
            state="scheduled" if allowed else "export",
            error=None if allowed else "未获外部平台授权，仅可导出",
        )
        t.audit(pub["id"], actor.id, "排期" if allowed else "生成待发布清单", body.reason)
        return pub


@router.get("/ops/channels")
def channels(actor: Marketing, db: DB):
    with db.tx(False) as t:
        return t.all("SELECT * FROM channels ORDER BY id")


@router.get("/ops/publications")
def publications(actor: Marketing, db: DB):
    with db.tx(False) as t:
        return t.all("""SELECT p.*,m.title,m.kind,m.expires,m.approved_by,c.zone
                      FROM publications p JOIN materials m ON p.material=m.id JOIN channels c ON c.id=p.channel
                      ORDER BY p.due DESC""")


@router.post("/ops/publications/{key}/withdraw")
def withdraw(key: str, body: Reason, actor: Marketing, db: DB):
    with db.tx() as t:
        item = t.one("SELECT * FROM publications WHERE id=?", key)
        require(item)
        require(item["state"] not in ("sent", "unknown"), "先查外部回执，不能假定已撤回", 409)
        require(
            item["channel"] in ("本站", "站内营销")
            or item["state"] in ("export", "scheduled", "withdrawn"),
            "请到原渠道核实发布与下架结果",
            409,
        )
        t.execute("UPDATE publications SET state='withdrawn' WHERE id=?", (key,))
        t.audit(key, actor.id, "撤回站内内容或排期", body.reason)
        return {"ok": True}


class Receipt(Reason):
    state: Literal["sent", "published", "unknown", "failed"]
    receipt: str | None = Field(default=None, pattern=r"^DEMO-[a-zA-Z0-9_-]{3,64}$")
    lookup: bool = False


@router.post("/ops/publications/{key}/receipt")
def reply(key: str, body: Receipt, db: DB, actor: Marketing):
    """Contract exercise only, cannot grant permission to an external channel."""
    with db.tx() as t:
        p = t.one(
            """SELECT p.*,c.enabled,c.expires FROM publications p JOIN channels c ON c.id=p.channel
                 WHERE p.id=?""",
            key,
        )
        require(
            p and p["enabled"] and p["expires"] > now() and p["channel"] not in ("本站", "站内营销"),
            "没有有效的外部接收授权",
            403,
        )
        material_for(t, p["material"], True)
        if p["state"] == body.state and p["receipt"] == body.receipt:
            return {"duplicate": True}
        require(
            p["state"] in ("scheduled", "sent", "unknown") and (p["state"] != "unknown" or body.lookup),
            "请先查询上次回执",
            409,
        )
        if body.state == "published":
            check(body.receipt, "缺少确认回执")
        if body.receipt:
            require(
                not t.one("SELECT id FROM publications WHERE receipt=? AND id<>?", body.receipt, key),
                "回执编号冲突",
                409,
            )
        t.execute(
            """UPDATE publications SET state=?,receipt=?,sent=COALESCE(sent,?),confirmed=?,error=? WHERE id=?""",
            (
                body.state,
                body.receipt,
                now(),
                now() if body.state == "published" else None,
                body.reason if body.state in ("unknown", "failed") else None,
                key,
            ),
        )
        if body.state in ("unknown", "failed"):
            t.ticket(key, "渠道回执待核实", "marketing")
        elif body.state == "published":
            t.execute(
                """UPDATE tickets SET state='resolved',resolved=?,resolution='已核对发布回执'
                      WHERE ref=? AND owner='marketing' AND kind='渠道回执待核实' AND state='open'""",
                (now(), key),
            )
        t.audit(key, actor.id, "演练渠道回执", body.reason)
        return {"ok": True}


def feed(t, channel, target):
    return t.all(
        """SELECT p.id,m.service,m.kind,m.title,m.body,p.confirmed FROM publications p
                  JOIN materials m ON p.material=m.id JOIN packages g ON g.id=m.service JOIN channels c ON c.id=p.channel
                  WHERE p.state='published' AND p.channel=? AND p.target=? AND m.status='approved'
                  AND m.expires>? AND g.mode!='paused' AND g.valid_until>? AND c.enabled=1 AND c.expires>?
                  ORDER BY p.confirmed DESC LIMIT 100""",
        channel,
        target,
        now(),
        now(),
        now(),
    )


@router.get("/public/guides")
def guides(db: DB):
    with db.tx(False) as t:
        return feed(t, "本站", "")


@router.get("/me/promotions")
def promotions(actor: Customer, db: DB):
    with db.tx(False) as t:
        return feed(t, "站内营销", actor.id) if subscribed(t, actor.id) else []
