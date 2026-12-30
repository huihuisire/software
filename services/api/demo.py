"""Local storefront used only by the explicitly synthetic identity provider."""

from fastapi import APIRouter
from pydantic import Field

from services.api.auth import DB, Customer
from services.api.trade import Trade, record
from services.catalog import CATALOG
from services.db import now
from services.security import Body, require, reveal, throttle

router = APIRouter()


@router.get("/catalog")
def public_catalog(db: DB):
    with db.tx(False) as t:
        rows = t.all("SELECT id,price,mode,valid_until,issue FROM packages ORDER BY id")
        return [
            {
                "id": p["id"],
                "price": p["price"] if p["valid_until"] > now() and p["mode"] != "paused" else None,
                "shop": p["id"] == "manual"
                and p["mode"] != "paused"
                and bool(p["issue"])
                and p["valid_until"] > now(),
                "test": True,
            }
            for p in rows
            if p["id"] != "pilot"
        ]


class DemoOrder(Body):
    visitor: str | None = Field(default=None, pattern=r"^v-[a-f0-9]{20}$")
    nonce: str = Field(pattern=r"^[a-f0-9-]{20,48}$")


@router.post("/demo/orders")
def demo_order(body: DemoOrder, actor: Customer, db: DB):
    require(db.cfg.demo)
    throttle(db, "demo:" + actor.id, 12)
    with db.tx() as t:
        p = CATALOG["manual"]
        item = Trade(
            event="synthetic-" + body.nonce,
            shop="demo-shop",
            child="T-" + body.nonce,
            sku=p["sku"],
            amount=p["price"],
            buyer=actor.id,
            attribution=body.visitor,
        )
        result = record(t, item, "demo-shop", "模拟店铺已核实付款")
        require(result["items"], "演练订单已生成，如遗失服务码可在运营台核对后重发", 409)
        return {"child": item.child, "code": result["items"][0]["code"]}


@router.get("/me/inbox")
def inbox(actor: Customer, db: DB):
    with db.tx(False) as t:
        return t.all(
            """SELECT m.id,m.ref,m.kind,m.created FROM messages m JOIN requests r ON r.id=m.ref
                      WHERE r.owner=? AND m.status='confirmed' ORDER BY m.created DESC,m.id DESC LIMIT 100""",
            actor.id,
        )


@router.post("/me/dispatches/{key}/open")
def read_dispatch(key: str, actor: Customer, db: DB):
    with db.tx() as t:
        d = t.one(
            """SELECT d.* FROM dispatches d JOIN rights r ON r.id=d.right_id
                WHERE d.right_id=? AND d.state='confirmed' AND d.recipient=? AND r.state='available'
                AND r.expires>?""",
            key,
            actor.id,
            now(),
        )
        require(d and d["ciphertext"])
        code = reveal(db.cfg, key, d["ciphertext"])
        t.execute("UPDATE dispatches SET ciphertext=NULL WHERE right_id=?", (key,))
        t.audit(key, actor.id, "读取演练发码消息")
        return {"code": code}
