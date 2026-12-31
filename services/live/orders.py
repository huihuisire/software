"""Issue one entitlement for one externally verified order or an internal commission."""

import re
import shutil
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field, StrictBool

from services.api.auth import DB, Admin
from services.api.trade import check_new, code_pair
from services.catalog import DAY, LIVE_MARKETS
from services.db import now, pack, sha, uid
from services.live.guides import attribute
from services.security import Body, Reason, check, require, sensitive, throttle

router = APIRouter()
MIN_FREE = 1_400_000_000


class Commission(Body):
    service: Literal["manual", "software", "works", "acceptance", "app"]
    source: Literal["external", "internal"]
    shop: str = Field(min_length=2, max_length=40, pattern=r"^[\p{Han}a-zA-Z0-9_.-]+$")
    child: str = Field(pattern=r"^[A-Za-z0-9_-]{3,64}$")
    amount: int = Field(ge=0, le=100_000_000, strict=True)
    verified: StrictBool
    inquiry: str = Field(default="", pattern=r"^(YQ-[0-9A-F]{14})?$")
    markets: list[Literal["小米", "华为"]] = Field(default_factory=list, max_length=2)


@router.post("/ops/orders")
def commission(body: Commission, db: DB, actor: Admin):
    throttle(db, "orders:" + actor.id, 20)
    internal = body.source == "internal"
    check(not internal or not body.inquiry, "内部自用不计入咨询转化")
    check(
        body.verified and (body.amount == 0 if internal else body.amount > 0),
        "请核实来源和实收金额，自用单不记录收入",
    )
    check(
        not sensitive(body.shop) and not re.fullmatch(r"Y[ZR]-[a-zA-Z0-9_-]{32}", body.child),
        "请勿在店铺或单号中填写个人信息或服务码",
    )
    check(
        (body.service == "app") == bool(body.markets) and len(set(body.markets)) == len(body.markets),
        "请按订单确认目标市场",
    )
    require(shutil.disk_usage(db.cfg.home).free > MIN_FREE, "可用空间不足，暂缓发码", 503)
    with db.tx() as t:
        p = t.one("SELECT * FROM packages WHERE id=?", body.service)
        require(p)
        check_new(t, p, 1, None)
        shop = "自用/" + body.shop if internal else body.shop
        require(
            not t.one("SELECT id FROM orders WHERE shop=? AND child=?", shop, body.child),
            "此店铺子单已入账。请查看记录，遗失的未核销码可重发。",
            409,
        )
        ts = now()
        oid, right = uid("O-"), uid("R-")
        t.insert(
            "orders",
            id=oid,
            shop=shop,
            child=body.child,
            service=p["id"],
            amount=body.amount,
            units=1,
            paid=None if internal else ts,
            test=0,
            source=body.source,
            status="internal" if internal else "paid",
        )
        attribute(t, body.inquiry, body.service, oid)
        t.insert(
            "trade_events",
            id=uid("T-"),
            shop=shop,
            child=body.child,
            kind="internal" if internal else "paid",
            fingerprint=sha(pack(body.model_dump()).encode()),
            at=ts,
            actor=actor.id,
        )
        policy = {
            k: p[k]
            for k in ("template", "workflow", "rules", "sku", "max_steps", "max_cost", "max_seconds")
        }
        policy.update(
            markets=body.markets, agency=False, retention=t.cfg.keep_days, price=body.amount, test=False
        )
        code, token = code_pair(db.cfg)
        t.insert(
            "rights",
            id=right,
            order_id=oid,
            unit=1,
            state="available",
            digest=token,
            expires=ts + 30 * DAY,
            policy=pack(policy),
            created=ts,
        )
        t.audit(oid, actor.id, "登记自用委托" if internal else "核对外部付款并发码", trace=right)
        return {"id": oid, "code": code, "expires": ts + 30 * DAY}


@router.get("/ops/orders")
def ledger(db: DB, actor: Admin):
    with db.tx(False) as t:
        return t.all("""SELECT o.id,o.child,o.shop,o.service,o.amount,o.source,o.status,
                 e.id AS right_id,e.state,e.created,e.expires,r.id AS request_id,r.stage,
                 CASE WHEN e.state='bound' AND r.state!='closed' AND r.authority=1 AND e.digest IS NOT NULL
                      THEN 1 ELSE 0 END AS can_reset
                 FROM orders o JOIN rights e ON o.id=e.order_id LEFT JOIN requests r ON r.right_id=e.id
                 ORDER BY e.created DESC,o.id DESC""")


class Switch(Reason):
    issue: StrictBool
    deliver: StrictBool


@router.post("/ops/packages/{key}")
def configure(key: str, body: Switch, db: DB, actor: Admin):
    with db.tx() as t:
        require(
            t.execute(
                "UPDATE packages SET issue=?,deliver=? WHERE id=?",
                (int(body.issue), int(body.deliver), key),
            ).rowcount
        )
        t.audit(
            key,
            actor.id,
            "变更发码与领取开关",
            body.reason,
            pack({"issue": body.issue, "deliver": body.deliver}),
        )
    return {"ok": True}


def health_info(t):
    beat = int(t.scalar("SELECT value FROM settings WHERE key='worker'") or 0)
    space = shutil.disk_usage(t.cfg.home).free
    return {
        "ok": now() - beat < 60000 and space > MIN_FREE,
        "workerAt": beat,
        "freeMiB": space // 1048576,
    }


@router.get("/ops/status")
def status(request: Request, db: DB, actor: Admin):
    with db.tx(False) as t:
        return {
            **health_info(t),
            "version": request.app.state.version,
            "backupAt": int(t.scalar("SELECT value FROM settings WHERE key='snapshotAt'") or 0),
            "pending": t.scalar("SELECT COUNT(*) FROM events WHERE status='pending'"),
            "failed": t.scalar("SELECT COUNT(*) FROM events WHERE status='failed'"),
            "processing": t.scalar(
                "SELECT COUNT(*) FROM runs WHERE state IN ('queued','retry','working')"
            ),
            "issues": t.scalar("SELECT COUNT(*) FROM tickets WHERE state='open'"),
            "packages": t.all("SELECT id,issue,deliver,daily,valid_until FROM packages ORDER BY id"),
            "orders": t.scalar(
                "SELECT COUNT(*) FROM orders WHERE source='external' AND refunded IS NULL"
            ),
            "sales": t.scalar(
                "SELECT COALESCE(SUM(amount),0) FROM orders WHERE source='external' AND refunded IS NULL"
            ),
            "collected": t.scalar("SELECT COUNT(DISTINCT request_id) FROM downloads"),
            "markets": list(LIVE_MARKETS),
        }
