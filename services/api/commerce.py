"""Receipt query and finance reconciliation. No transport to a real shop."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from services.api.auth import DB, Customer, Finance
from services.db import now
from services.security import Reason, check, require

router = APIRouter()


class Query(Reason):
    status: Literal["unknown", "confirmed", "failed"]
    lookup: bool = False
    receipt: str | None = Field(default=None, pattern=r"^DEMO-[A-Za-z0-9_-]{3,72}$")


@router.post("/ops/dispatches/{right}/verify")
def confirm(right: str, body: Query, actor: Finance, db: DB):
    with db.tx() as t:
        item = t.one(
            """SELECT d.*,r.state AS entitlement FROM dispatches d JOIN rights r ON r.id=d.right_id
                    WHERE d.right_id=?""",
            right,
        )
        require(item)
        if item["state"] == body.status and item["receipt"] == body.receipt:
            return {"duplicate": True}
        require(
            item["entitlement"] == "available" and item["state"] in ("pending", "unknown", "sending"),
            "记录不在待核实状态",
            409,
        )
        require(item["state"] != "unknown" or body.lookup, "未知结果须先查询回执", 409)
        if body.status == "confirmed":
            check(body.receipt, "请核对发码回执")
            require(
                not t.one(
                    "SELECT right_id FROM dispatches WHERE receipt=? AND right_id<>?",
                    body.receipt,
                    right,
                ),
                "回执冲突",
                409,
            )
            t.execute(
                """UPDATE tickets SET state='resolved',resolved=?,resolution='已核对送达回执'
                      WHERE ref=? AND owner='finance' AND kind='发码状态待核对' AND state='open'""",
                (now(), right),
            )
        else:
            check(not body.receipt, "不能填写未确认回执")
            t.ticket(right, "发码状态待核对", "finance")
        t.execute(
            "UPDATE dispatches SET state=?,receipt=?,updated=? WHERE right_id=?",
            (body.status, body.receipt, now(), right),
        )
        if body.status == "failed":
            t.execute("UPDATE dispatches SET ciphertext=NULL WHERE right_id=?", (right,))
            t.execute("UPDATE rights SET state='void',digest=NULL WHERE id=?", (right,))
        t.audit(right, actor.id, "核对发送结果 " + body.status, body.reason)
        return {"ok": True}


@router.get("/me/dispatches")
def mine(db: DB, actor: Customer):
    with db.tx(False) as t:
        return t.all(
            """SELECT d.right_id AS id,o.service,d.created FROM dispatches d JOIN rights r ON d.right_id=r.id
                     JOIN orders o ON o.id=r.order_id WHERE d.recipient=? AND d.state='confirmed' AND r.expires>?
                     AND r.state='available' AND d.ciphertext IS NOT NULL""",
            actor.id,
            now(),
        )


def reconcile(t, actor="daily", reason="每日自动对账"):
    records = t.all("""SELECT o.id,o.child,o.units,o.paid,o.refunded,o.status,COUNT(e.id) AS rights_count,
                    COALESCE(SUM(CASE WHEN e.owner IS NOT NULL THEN 1 ELSE 0 END),0) AS claimed,
                    COALESCE(SUM(CASE WHEN e.state='frozen' THEN 1 ELSE 0 END),0) AS frozen,
                    COALESCE(SUM(CASE WHEN e.state='void' THEN 1 ELSE 0 END),0) AS voided,
                    COALESCE(SUM(CASE WHEN r.active_set IS NOT NULL THEN 1 ELSE 0 END),0) AS released,
                    COALESCE(SUM(CASE WHEN d.state IN ('failed','unknown','blocked') THEN 1 ELSE 0 END),0) AS uncertain,
                    COALESCE(SUM(CASE WHEN EXISTS(SELECT 1 FROM downloads l WHERE l.request_id=r.id)
                    THEN 1 ELSE 0 END),0) AS collected
                    FROM orders o LEFT JOIN rights e ON e.order_id=o.id LEFT JOIN requests r ON r.right_id=e.id
                    LEFT JOIN dispatches d ON d.right_id=e.id GROUP BY o.id ORDER BY o.id""")
    issues = 0
    for row in records:
        reason_code = ""
        if row["refunded"]:
            if row["rights_count"] != row["frozen"] or row["released"]:
                reason_code = "退款后仍有有效权益"
        elif row["paid"] and row["rights_count"] != row["units"]:
            reason_code = "子单件数不一致"
        elif row["uncertain"] or row["voided"]:
            reason_code = "待核对作废或异常发码"
        elif row["collected"] > row["claimed"] or row["released"] > row["claimed"]:
            reason_code = "领取或放行与核销不符"
        if reason_code:
            t.ticket(row["id"], reason_code, "finance")
            issues += 1
        row["issue"] = reason_code
    t.audit("reconcile", actor, "逐单对账", reason)
    return {"orders": len(records), "mismatches": issues, "records": records, "at": now()}


@router.post("/ops/reconcile")
def manual(body: Reason, db: DB, actor: Finance):
    with db.tx() as t:
        return reconcile(t, actor.id, body.reason)
