"""Public marketing data only. This module never opens input snapshots or objects."""

import re
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from services.api.auth import DB, Customer, Marketing
from services.catalog import CATALOG
from services.db import now, uid
from services.production.content import SOURCES
from services.security import Body, check, require, sensitive, throttle
from services.workflows.publications import LIVE, PUBLICATION_TABLES, source
from services.workflows.topics import record_choice

router = APIRouter()
ACTIONS = ("visit", "check", "consult", "shop", "paid", "claimed", "collected", "repeat")


def active(t, service):
    p = t.one("SELECT id,price,valid_until,issue,mode FROM packages WHERE id=?", service)
    require(
        p and p["mode"] != "paused" and p["valid_until"] > now(),
        "该套餐暂未提供有效报价，请转人工咨询",
        409,
    )
    return p


def track(t, visitor, service, action):
    campaign = t.scalar(
        "SELECT campaign FROM funnel WHERE visitor=? AND action='visit' AND service=?", visitor, service
    )
    require(campaign, "来源记录无效，请重新打开自查页", 422)
    # Keep historical visits and shop clicks. A new action in an already open
    # page cannot create a new conversion for a withdrawn public placement.
    if campaign.startswith("P-"):
        campaign = source(t, campaign, service)
    t.execute(
        """INSERT INTO funnel(id,visitor,campaign,service,action,at) VALUES (?,?,?,?,?,?)
               ON CONFLICT DO NOTHING""",
        (uid(), visitor, campaign, service, action, now()),
    )


class Visit(Body):
    service: str = Field(max_length=20)
    campaign: str = Field(default="direct", max_length=70)
    visitor: str | None = Field(default=None, pattern=r"^v-[a-f0-9]{20}$")


@router.post("/public/visit")
def visit(body: Visit, request: Request, db: DB):
    return record_visit(body, request, db)


@router.post("/me/visit")
def customer_visit(body: Visit, request: Request, db: DB, actor: Customer):
    return record_visit(body, request, db, actor.id)


def record_visit(body, request, db, account=None):
    throttle(db, "visit:" + request.client.host, 200)
    check(body.service in CATALOG and body.service != "pilot", "未知服务")
    with db.tx() as t:
        vid = uid("v-")
        campaign = source(t, body.campaign, body.service, account)
        if body.visitor and t.one(
            """SELECT id FROM funnel WHERE visitor=? AND action='visit'
               AND campaign=? AND service=?""",
            body.visitor,
            campaign,
            body.service,
        ):
            return {"visitor": body.visitor}
        t.insert(
            "funnel",
            id=uid(),
            visitor=vid,
            campaign=campaign,
            service=body.service,
            action="visit",
            at=now(),
        )
        return {"visitor": vid}


class Hit(Body):
    visitor: str = Field(pattern=r"^v-[a-f0-9]{20}$")
    service: str
    action: Literal["check", "shop"]


@router.post("/public/track")
def hit(body: Hit, db: DB):
    with db.tx() as t:
        if body.action == "shop":
            p = active(t, body.service)
            require(body.service == "manual" and p["issue"], "该服务尚未开放购买", 409)
        track(t, body.visitor, body.service, body.action)
        return {"ok": True}


@router.get("/ops/funnel")
def funnel(db: DB, actor: Marketing):
    with db.tx(False) as t:
        grouped = {}
        ts = now()
        placements = {}
        private = set()
        for item in t.all(
            "SELECT p.id,p.channel,m.kind,m.title,p.state,CASE WHEN "
            + LIVE
            + " THEN 1 ELSE 0 END AS live "
            + PUBLICATION_TABLES
            + " WHERE EXISTS (SELECT 1 FROM funnel f WHERE f.campaign=p.id)",
            ts,
            ts,
            ts,
        ):
            key = item.pop("id")
            if item["channel"] == "站内营销":
                private.add(key)
            else:
                item["live"] = bool(item["live"])
                placements[key] = item

        def add(campaign, action, n=1):
            if campaign in private:
                campaign = "inbox"
            entry = grouped.setdefault(campaign, {"campaign": campaign, **dict.fromkeys(ACTIONS, 0)})
            if campaign in placements:
                entry["publication"] = placements[campaign]
            entry[action] += n

        for e in t.all(
            "SELECT campaign,action,COUNT(*) AS n FROM funnel WHERE action IN ('visit','check','shop','consult') GROUP BY campaign,action"
        ):
            add(e["campaign"], e["action"], e["n"])
        rows = t.all("""SELECT e.id,e.owner,o.buyer,o.id AS order_id,o.paid,COALESCE(f.campaign,'unknown') AS campaign,
                     CASE WHEN EXISTS (SELECT 1 FROM downloads d WHERE d.request_id=r.id) THEN 1 ELSE 0 END AS collected
                     FROM rights e JOIN orders o ON e.order_id=o.id LEFT JOIN requests r ON r.right_id=e.id
                     LEFT JOIN funnel f ON f.visitor=o.attribution AND f.service=o.service AND f.action='shop'
                     WHERE o.paid IS NOT NULL ORDER BY o.paid,o.id""")
        seen = {}
        for r in rows:
            channel = r["campaign"]
            add(channel, "paid")
            if r["owner"]:
                add(channel, "claimed")
            if r["collected"]:
                add(channel, "collected")
            account = r["buyer"] or r["owner"]
            if account and seen.setdefault(account, r["order_id"]) != r["order_id"]:
                add(channel, "repeat")
        return sorted(grouped.values(), key=lambda r: r["campaign"])


class Consultation(Body):
    visitor: str | None = Field(default=None, pattern=r"^v-[a-f0-9]{20}$")
    service: str = Field(max_length=20)
    deadline: Literal["三天内", "两周内", "一个月内", "未确定"]
    readiness: Literal["齐全", "部分缺失", "不确定"]
    topic: Literal["prepare", "scope", "process"] | None = None
    question: str = Field(default="", max_length=180)
    human: bool = False


@router.post("/public/consult")
def consult(body: Consultation, request: Request, db: DB):
    throttle(db, "consult:" + request.client.host, 60)
    if body.topic:
        check(body.visitor and body.question == SOURCES[body.topic], "请重新选择对应的常见问题")
    check(
        not sensitive(body.question)
        and not re.search(
            "包过|保证|承诺|发证|他人|别人|订单|客户|电话|联系|外呼|致电|签章|原件|服务码|私密|绕过|百分百|100%",
            body.question,
        ),
        "仅提供套餐、价格和所需资料说明，不查询订单或作结果承诺。",
    )
    with db.tx() as t:
        p = active(t, body.service)
        service = CATALOG[body.service]
        handoff = (
            body.human
            or body.deadline == "三天内"
            or body.readiness != "齐全"
            or body.service == "pilot"
        )
        if (
            not body.topic
            and body.question
            and not re.search("价格|钱|费用|资料|清单|范围|结果|套餐|准备|需要|交付|购买", body.question)
        ):
            handoff = True
        if body.visitor:
            track(t, body.visitor, body.service, "consult")
            if body.topic and not body.human:
                record_choice(t, body.service, body.topic, body.visitor, now())
        # A retry or an escalation of the same quote keeps its reference. A
        # completed consultation or a new purchase starts a separate record.
        previous = (
            t.one(
                """SELECT l.id,l.handoff FROM leads l
               WHERE l.visitor=? AND l.service=? AND l.deadline=? AND l.readiness=?
               AND l.state IN ('answered','pending') AND l.created>=?
               AND NOT EXISTS(SELECT 1 FROM lead_conversions c WHERE c.lead_id=l.id)
               ORDER BY l.created DESC,l.id DESC LIMIT 1""",
                body.visitor,
                body.service,
                body.deadline,
                body.readiness,
                now() - 3600000,
            )
            if body.visitor
            else None
        )
        if previous:
            key = previous["id"]
            handoff = handoff or bool(previous["handoff"])
            if handoff and not previous["handoff"]:
                t.execute("UPDATE leads SET handoff=1,state='pending' WHERE id=?", (key,))
        else:
            key = uid("Q-")
            t.insert(
                "leads",
                id=key,
                service=body.service,
                visitor=body.visitor,
                account=None,
                deadline=body.deadline,
                readiness=body.readiness,
                handoff=int(handoff),
                created=now(),
                state="pending" if handoff else "answered",
                basis="同一匿名访问与套餐" if body.visitor else "未匹配",
            )
        if handoff:
            t.ticket(key, "售前范围核对", "marketing")
        return {
            "id": key,
            "name": service["name"],
            "price": p["price"],
            "expires": p["valid_until"],
            "materials": service["materials"],
            "outcome": service["outcome"],
            "limit": service["limitation"],
            "handoff": handoff,
            "shop": not handoff and body.service == "manual" and bool(p["issue"]),
        }


@router.get("/ops/leads")
def leads(db: DB, actor: Marketing):
    with db.tx(False) as t:
        return t.all(
            """SELECT l.id,l.service,l.deadline,l.readiness,l.created,l.state,l.basis,
               (SELECT COUNT(*) FROM lead_conversions c WHERE c.lead_id=l.id) AS conversions,
               (SELECT k.id FROM tickets k WHERE k.ref=l.id AND k.owner='marketing'
                AND k.kind='售前范围核对' AND k.state='open' LIMIT 1) AS ticket
               FROM leads l ORDER BY l.created DESC,l.id DESC LIMIT 200"""
        )


class Consent(Body):
    purpose: Literal["consult", "transaction", "marketing"]
    allowed: bool


@router.get("/me/consents")
def preferences(db: DB, actor: Customer):
    with db.tx(False) as t:
        saved = t.all("SELECT purpose,allowed FROM consents WHERE account=?", actor.id)
        return {
            "consult": False,
            "transaction": True,
            "marketing": False,
            **{r["purpose"]: bool(r["allowed"]) for r in saved},
        }


@router.post("/me/consents")
def consent(body: Consent, db: DB, actor: Customer):
    with db.tx() as t:
        t.execute(
            """INSERT INTO consents(account,purpose,allowed,changed) VALUES (?,?,?,?)
                    ON CONFLICT(account,purpose) DO UPDATE SET allowed=excluded.allowed,changed=excluded.changed""",
            (actor.id, body.purpose, int(body.allowed), now()),
        )
        if body.purpose == "marketing" and not body.allowed:
            t.execute(
                "UPDATE publications SET state='cancelled',error='已退订' WHERE target=? AND state='scheduled'",
                (actor.id,),
            )
        t.audit(actor.id, actor.id, ("同意" if body.allowed else "撤回") + body.purpose)
        return {"ok": True}
