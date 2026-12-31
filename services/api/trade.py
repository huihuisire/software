"""Verified order imports, durable refund tombstones and exclusive claims."""

import hmac
import json
import secrets
from typing import Literal

from fastapi import APIRouter, Header
from pydantic import Field, model_validator

from services.api.auth import DB, Admin, Customer, Finance
from services.catalog import DAY, MARKETS
from services.db import now, pack, sha, uid
from services.security import Body, Reason, check, digest, protect, protect_json, require, throttle
from services.workflows import quotes

router = APIRouter()
Token = str


class Trade(Body):
    event: str = Field(pattern=r"^[A-Za-z0-9_-]{2,90}$")
    shop: str = Field(pattern=r"^[A-Za-z0-9_-]{2,40}$")
    child: str = Field(pattern=r"^[A-Za-z0-9_-]{2,64}$")
    sku: str = Field(pattern=r"^[A-Za-z0-9_-]{2,40}$")
    units: int = Field(default=1, ge=1, le=20)
    amount: int = Field(ge=1, le=100_000_000)
    kind: Literal["paid", "refund", "confirmed"] = "paid"
    buyer: Literal["甲", "乙"] | None = None
    attribution: str | None = Field(default=None, pattern=r"^v-[a-f0-9]{20}$")
    markets: list[Literal["小米演练", "华为演练"]] | None = None
    agency: bool = False
    test: Literal[True] = True

    @model_validator(mode="after")
    def validate_scope(self):
        if self.markets is not None and (
            not self.markets or len(set(self.markets)) != len(self.markets)
        ):
            raise ValueError("请检查市场")
        return self


class Import(Reason):
    orders: list[Trade] = Field(min_length=1, max_length=100)


def stage(t, rid, key, notice=None):
    current = t.scalar("SELECT stage FROM requests WHERE id=?", rid)
    if current != key:
        seq = t.scalar("SELECT COALESCE(MAX(seq),0)+1 FROM progress WHERE request_id=?", rid)
        ts = now()
        t.insert("progress", id=uid(), request_id=rid, stage=key, at=ts, seq=seq)
        t.execute("UPDATE requests SET stage=?,updated=?,notice=? WHERE id=?", (key, ts, notice, rid))
        t.event("notice", rid, seq, key)


def stop(t, rid, status, explanation):
    quotes.cancel(t, rid)
    t.execute("UPDATE tasks SET state='cancelled' WHERE request_id=? AND state='pending'", (rid,))
    t.cancel_runs(rid)
    t.execute("UPDATE events SET status='cancelled' WHERE ref=? AND status='pending'", (rid,))
    t.execute(
        "UPDATE results SET status='revoked' WHERE request_id=? AND status IN ('active','candidate')",
        (rid,),
    )
    t.execute(
        "UPDATE requests SET state='closed',active_set=NULL,closed=?,authority=0 WHERE id=?",
        (now(), rid),
    )
    stage(t, rid, status, explanation)


def refund(t, order, actor, reason):
    if order["refunded"]:
        return
    t.execute(
        "UPDATE orders SET refunded=?,refund_amount=amount,status='refunded' WHERE id=?",
        (now(), order["id"]),
    )
    t.execute("UPDATE rights SET state='frozen' WHERE order_id=?", (order["id"],))
    t.execute(
        """UPDATE dispatches SET state='cancelled',ciphertext=NULL,updated=?
                 WHERE right_id IN (SELECT id FROM rights WHERE order_id=?) AND state!='confirmed'""",
        (now(), order["id"]),
    )
    t.execute(
        "UPDATE dispatches SET ciphertext=NULL WHERE right_id IN (SELECT id FROM rights WHERE order_id=?)",
        (order["id"],),
    )
    for req in t.all(
        "SELECT r.id FROM requests r JOIN rights e ON r.right_id=e.id WHERE e.order_id=?", order["id"]
    ):
        rid = req["id"]
        stop(t, rid, "refunded", "原渠道已退款，已停止办理与领取。如有疑问请联系原店铺。")
        if t.one("SELECT id FROM downloads WHERE request_id=?", rid) or t.one(
            "SELECT id FROM case_events WHERE request_id=?", rid
        ):
            t.ticket(rid, "已领取或已送办，核对外部售后", "finance")
        t.audit(rid, actor, "退款冻结", reason)
    t.audit(order["id"], actor, "退款", reason)


def code_pair(cfg):
    value = "YZ-" + secrets.token_urlsafe(24)
    return value, digest(cfg, "claim", value)


def issuing(package):
    return package["issue"] and package["mode"] != "paused" and package["valid_until"] > now()


def eligible(t, package, account):
    allowed = json.loads(package["allowlist"])
    if allowed and account not in allowed:
        return False
    return not account or bool(
        t.one("SELECT id FROM accounts WHERE id=? AND role='customer' AND enabled=1", account)
    )


def check_new(t, package, qty, account):
    require(issuing(package), "套餐暂不接收新订单", 409)
    require(eligible(t, package, account), "不在当前试单名单或交易账号已停用", 403)
    start = ((now() + 8 * 3600000) // DAY) * DAY - 8 * 3600000
    used = t.scalar(
        """SELECT COUNT(*) FROM rights r JOIN orders o ON o.id=r.order_id
                     WHERE o.service=? AND r.created>=?""",
        package["id"],
        start,
    )
    require(used + qty <= package["daily"], "今日名额已用完", 409)


def record(t, item, actor, reason, *, automatic=False):
    check(item.agency == (item.sku == "APP-AGENCY"), "需核对代上架 SKU")
    package = t.one("SELECT * FROM packages WHERE sku=?", "APP-02" if item.agency else item.sku)
    require(package and package["shop"] == item.shop, "请核对授权店铺和 SKU", 403)
    if item.agency:
        package.update(price=49900, sku=item.sku)
    fingerprint = sha(pack(item.model_dump()).encode())
    previous = t.one("SELECT fingerprint FROM trade_events WHERE id=?", item.event)
    order = t.one("SELECT * FROM orders WHERE shop=? AND child=?", item.shop, item.child)
    if previous:
        require(hmac.compare_digest(previous["fingerprint"], fingerprint), "事件编号内容冲突", 409)
        return {"order": order["id"], "duplicate": True, "items": []}
    if order:
        check(
            order["service"] == package["id"]
            and order["amount"] == item.amount
            and order["units"] == item.units,
            "子单与原台账不符",
        )
        if item.buyer and order["buyer"]:
            check(item.buyer == order["buyer"], "交易对象不一致")
    else:
        check(item.amount == package["price"] * item.units, "实收金额与商品不一致")
        check(item.kind != "confirmed", "尚无可确认的交易")
        check(package["id"] == "app" or (not item.agency and not item.markets), "非上架套餐不得指定市场")
        if item.agency:
            check(item.sku == "APP-AGENCY", "需另购代上架套餐")
        attr = None
        if item.attribution:
            attr = t.scalar(
                """SELECT visitor FROM funnel WHERE visitor=? AND service=? AND action='shop'""",
                item.attribution,
                package["id"],
            )
        order = t.insert(
            "orders",
            id=uid("O-"),
            shop=item.shop,
            child=item.child,
            service=package["id"],
            amount=item.amount,
            units=item.units,
            paid=None,
            refunded=None,
            buyer=item.buyer,
            attribution=attr,
            test=1,
            source="callback" if automatic else "import",
            status="pending",
        )
    t.insert(
        "trade_events",
        id=item.event,
        shop=item.shop,
        child=item.child,
        kind=item.kind,
        fingerprint=fingerprint,
        at=now(),
        actor=actor,
    )
    result = {"order": order["id"], "items": [], "duplicate": False}
    if item.kind == "refund":
        refund(t, order, actor, reason)
    elif item.kind == "confirmed":
        if not order["refunded"]:
            t.execute("UPDATE orders SET status='confirmed' WHERE id=?", (order["id"],))
            t.audit(order["id"], actor, "外部确认收货", reason)
    elif not order["paid"]:
        t.execute("UPDATE orders SET paid=? WHERE id=?", (now(), order["id"]))
        if order["refunded"]:
            t.audit(order["id"], actor, "退款后迟到付款，未发码", reason)
            return result
        check_new(t, package, item.units, item.buyer)
        if automatic:
            require(item.buyer and package["dispatch"], "未授权自动发码或缺少交易对象", 403)
        t.execute("UPDATE orders SET status='paid' WHERE id=?", (order["id"],))
        if order["attribution"]:
            # Only a tracked shop visit can match a paid child order. Persist the
            # link at payment so later consultations cannot claim the conversion.
            lead = t.scalar(
                """SELECT id FROM leads WHERE visitor=? AND service=?
                   ORDER BY created DESC,id DESC LIMIT 1""",
                order["attribution"],
                order["service"],
            )
            if lead:
                t.insert("lead_conversions", order_id=order["id"], lead_id=lead, linked_at=now())
        policy = {
            k: package[k]
            for k in (
                "template",
                "workflow",
                "rules",
                "price",
                "sku",
                "max_cost",
                "max_steps",
                "max_seconds",
            )
        }
        policy.update(
            {
                "markets": (item.markets or list(MARKETS)) if package["id"] == "app" else [],
                "agency": item.agency,
                "retention": t.cfg.keep_days,
                "test": True,
            }
        )
        for unit in range(1, item.units + 1):
            right = uid("R-")
            code, token = code_pair(t.cfg)
            t.insert(
                "rights",
                id=right,
                order_id=order["id"],
                unit=unit,
                state="available",
                digest=token,
                expires=now() + 30 * DAY,
                policy=pack(policy),
                created=now(),
            )
            data = {"right": right, "unit": unit, "order": order["id"]}
            if automatic:
                t.insert(
                    "dispatches",
                    right_id=right,
                    recipient=item.buyer,
                    state="pending",
                    ciphertext=protect(t.cfg, right, code),
                    created=now(),
                    updated=now(),
                )
                t.event("dispatch", right)
            else:
                data["code"] = code
                t.insert(
                    "costs",
                    id=uid(),
                    right_id=right,
                    kind="touch",
                    cents=0,
                    seconds=0,
                    actor=actor,
                    at=now(),
                )
            result["items"].append(data)
        t.audit(order["id"], actor, "核实付款并生成权益", reason)
    else:
        result["duplicate"] = True
    return result


@router.post("/ops/orders/import")
def import_orders(body: Import, actor: Finance, db: DB):
    with db.tx() as t:
        return [record(t, item, actor.id, body.reason) for item in body.orders]


@router.get("/ops/orders")
def orders(db: DB, actor: Finance):
    with db.tx(False) as t:
        return t.all("""SELECT o.*,r.id AS entitlement,r.state,r.unit,r.owner,r.expires,q.id AS request_id,
                     d.state AS dispatch,d.receipt FROM orders o LEFT JOIN rights r ON r.order_id=o.id
                     LEFT JOIN requests q ON q.right_id=r.id
                     LEFT JOIN dispatches d ON d.right_id=r.id ORDER BY COALESCE(o.paid,o.refunded) DESC,r.unit""")


@router.post("/ops/orders/{oid}/refund")
def cancel(oid: str, body: Reason, actor: Finance, db: DB):
    with db.tx() as t:
        order = t.one("SELECT * FROM orders WHERE id=?", oid)
        require(order)
        require(t.cfg.demo or order["source"] == "external", "内部自用委托没有外部付款", 409)
        refund(t, order, actor.id, body.reason)
        t.execute(
            """INSERT INTO trade_events(id,shop,child,kind,fingerprint,at,actor)
                     VALUES (?,?,?,'refund',?,?,?) ON CONFLICT DO NOTHING""",
            ("refund-" + oid, order["shop"], order["child"], sha(oid.encode()), now(), actor.id),
        )
        return {"ok": True}


@router.post("/ops/rights/{right}/void")
def void_code(right: str, body: Reason, actor: Finance, db: DB):
    return change_code(right, "void", body, actor, db)


@router.post("/ops/rights/{right}/reissue")
def reissue(right: str, body: Reason, actor: Finance, db: DB):
    return change_code(right, "reissue", body, actor, db)


def change_code(right: str, action: Literal["void", "reissue"], body: Reason, actor: Finance, db: DB):
    with db.tx() as t:
        item = t.one(
            """SELECT r.*,p.issue,p.mode,p.valid_until,p.allowlist,o.buyer FROM rights r JOIN orders o ON o.id=r.order_id
                      JOIN packages p ON p.id=o.service WHERE r.id=?""",
            right,
        )
        require(item)
        require(
            item["state"] in ("available", "void") and not item["owner"], "已绑定或冻结，无法操作", 409
        )
        require(
            not t.one(
                "SELECT right_id FROM dispatches WHERE right_id=? AND state IN ('unknown','sending')",
                right,
            ),
            "先核实发码回执",
            409,
        )
        t.execute("UPDATE dispatches SET state='cancelled',ciphertext=NULL WHERE right_id=?", (right,))
        t.audit(right, actor.id, "重发服务码" if action == "reissue" else "作废服务码", body.reason)
        if action == "void":
            t.execute("UPDATE rights SET state='void',digest=NULL WHERE id=?", (right,))
            return {"ok": True}
        require(issuing(item), "已暂停发码或套餐已失效", 409)
        require(eligible(t, item, item["buyer"]), "不在当前试单名单或交易账号已停用", 403)
        code, token = code_pair(db.cfg)
        t.execute(
            "UPDATE rights SET state='available',digest=?,expires=? WHERE id=?",
            (token, now() + 30 * DAY, right),
        )
        return {"code": code}


class Code(Body):
    code: str = Field(min_length=1, max_length=80)


def lookup(t, code, actor):
    row = t.one(
        """SELECT r.*,o.buyer,o.service,p.name,o.status AS trade
                FROM rights r JOIN orders o ON o.id=r.order_id JOIN packages p ON p.id=o.service
                WHERE r.digest=?""",
        digest(t.cfg, "claim", code),
    )
    require(
        row and row["state"] not in ("void", "frozen") and row["trade"] != "refunded",
        "服务码无效或已失效",
        404,
    )
    require(not row["owner"] or row["owner"] == actor.id, "服务码已绑定，请使用原账号登录", 409)
    require(not row["buyer"] or row["buyer"] == actor.id, "服务码与当前账号不匹配", 403)
    require(row["owner"] or row["expires"] > now(), "服务码已过期，请联系原店铺", 410)
    return row


@router.post("/claims/check")
def check_code(body: Code, actor: Customer, db: DB):
    throttle(db, "check:" + actor.id, 60)
    with db.tx(False) as t:
        row = lookup(t, body.code, actor)
        return {k: row[k] for k in ("service", "name", "expires")}


@router.post("/claims")
def claim(body: Code, actor: Customer, db: DB):
    throttle(db, "claim:" + actor.id, 100)
    with db.tx() as t:
        row = lookup(t, body.code, actor)
        if row["owner"]:
            rid = t.scalar("SELECT id FROM requests WHERE right_id=?", row["id"])
        else:
            rid = uid("SR-")
            require(
                t.execute(
                    "UPDATE rights SET owner=?,state='bound' WHERE id=? AND state='available' AND owner IS NULL",
                    (actor.id, row["id"]),
                ).rowcount,
                "服务码已被使用",
                409,
            )
            ts = now()
            t.insert(
                "requests",
                id=rid,
                right_id=row["id"],
                owner=actor.id,
                service=row["service"],
                stage="draft",
                state="draft",
                fields=protect_json(db.cfg, rid, {}),
                created=ts,
                updated=ts,
                due=ts + 7 * DAY,
            )
            t.audit(rid, actor.id, "核销服务码")
            t.event("claimed", rid)
        return {"id": rid, "service": row["service"], "name": row["name"]}


@router.post("/integrations/demo-shop")
def callback(
    body: Trade, db: DB, x_signature: str = Header(default=""), x_timestamp: int = Header(default=0)
):
    require(abs(now() - x_timestamp) <= 300000, "回调已过期", 403)
    signature = digest(db.cfg, "demo-shop", f"{x_timestamp}.{pack(body.model_dump())}")
    require(hmac.compare_digest(signature, x_signature), "签名无效", 403)
    with db.tx() as t:
        return record(t, body, "demo-shop", "演练签名回调", automatic=True)


@router.get("/ops/packages")
def packages(actor: Admin, db: DB):
    with db.tx(False) as t:
        return t.all("SELECT * FROM packages ORDER BY id")


class Switch(Reason):
    mode: Literal["internal", "paused", "limited", "automatic"]
    daily: int = Field(ge=0, le=10000)
    issue: bool
    deliver: bool
    dispatch: bool
    allowlist: list[Literal["甲", "乙"]]
    max_cost: int = Field(default=1000, ge=0, le=100000)
    max_steps: int = Field(default=30, ge=0, le=500)
    max_seconds: int = Field(default=120, ge=0, le=3600)
    template: Literal["page-1", "page-2"] = "page-1"
    workflow: Literal["flow-1", "flow-2"] = "flow-1"


@router.post("/ops/packages/{key}")
def switch(key: str, body: Switch, actor: Admin, db: DB):
    with db.tx() as t:
        require(t.one("SELECT id FROM packages WHERE id=?", key))
        require(body.mode != "automatic", "真实样本与放量授权不足，禁止自动放行", 409)
        require(body.mode != "limited" or body.allowlist, "限量请指定账号", 422)
        before = t.one("SELECT * FROM packages WHERE id=?", key)
        t.execute(
            """UPDATE packages SET mode=?,daily=?,issue=?,deliver=?,dispatch=?,allowlist=?,
                  max_cost=?,max_steps=?,max_seconds=?,template=?,workflow=? WHERE id=?""",
            (
                body.mode,
                body.daily,
                int(body.issue),
                int(body.deliver),
                int(body.dispatch),
                pack(body.allowlist),
                body.max_cost,
                body.max_steps,
                body.max_seconds,
                body.template,
                body.workflow,
                key,
            ),
        )
        t.audit(
            key,
            actor.id,
            "套餐开关",
            body.reason,
            pack({"before": before, "after": body.model_dump(exclude={"reason"})}),
        )
        return {"ok": True}
