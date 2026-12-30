"""Cohort metrics. Amounts are integer cents, observations include open/refunded units."""

from collections import Counter, defaultdict
from math import ceil
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from services.api.auth import DB, Admin, Finance
from services.db import now
from services.security import Reason, check, require

router = APIRouter()
COSTS = {"model", "compute", "channel", "marketing", "labor"}


class Charge(Reason):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{3,100}$")
    kind: Literal["model", "compute", "channel", "marketing", "labor"]
    cents: int = Field(ge=0, le=100000000)
    seconds: int = Field(default=0, ge=0, le=864000)


@router.post("/ops/rights/{key}/costs")
def charge(key: str, body: Charge, db: DB, actor: Finance):
    check(not body.seconds or body.kind == "labor", "仅人工费用可填写处理时长")
    with db.tx() as t:
        require(t.one("SELECT id FROM rights WHERE id=?", key))
        existing = t.one("SELECT * FROM costs WHERE id=?", body.id)
        row = {"right_id": key, "kind": body.kind, "cents": body.cents, "seconds": body.seconds}
        if existing:
            require(all(existing[k] == v for k, v in row.items()), "计费编号冲突", 409)
            return {"duplicate": True}
        t.insert("costs", id=body.id, actor=actor.id, at=now(), **row)
        t.audit(key, actor.id, "核算费用 " + body.kind, body.reason)
        return {"ok": True}


def percentile(values, q):
    return round(sorted(values)[max(0, ceil(len(values) * q) - 1)], 2) if values else None


def business(t, since, until, cutoff, test):
    # A refund tombstone with a subsequent paid receipt still contributes its paid units.
    orders = t.all(
        """SELECT o.*,e.id AS entitlement,r.id AS request_id,r.closed,r.submitted,
                  (SELECT COUNT(*) FROM markets m WHERE m.request_id=r.id) AS market_count,
                  (SELECT MIN(f.released) FROM results f WHERE f.request_id=r.id) AS released
                  FROM orders o LEFT JOIN rights e ON o.id=e.order_id LEFT JOIN requests r ON e.id=r.right_id
                  WHERE o.test=? AND o.paid>=? AND o.paid<=? AND o.paid<=?""",
        int(test),
        since,
        until,
        cutoff,
    )
    group = defaultdict(list)
    for order in orders:
        group[order["service"]].extend([order] * (1 if order["entitlement"] else order["units"]))
    charges = defaultdict(list)
    for row in t.all("SELECT * FROM costs WHERE at<=?", cutoff):
        charges[row["right_id"]].append(row)
    waiting = defaultdict(list)
    for row in t.all("SELECT request_id,created,done,kind FROM tasks WHERE created<=?", cutoff):
        waiting[row["request_id"]].append(row)
    timings = defaultdict(list)
    for row in t.all(
        """SELECT x.request_id,x.generation,a.attempt,a.started,a.finished,a.status FROM attempts a
                      JOIN runs x ON a.run_id=x.id WHERE a.started<=?""",
        cutoff,
    ):
        timings[row["request_id"]].append(row)
    stats = []
    for service, items in sorted(group.items()):
        count = len(items)
        amount = refund = refunded = unattended = minutes = missing = unfinished = corrections = (
            passed
        ) = started = delivered = 0
        totals = Counter()
        waits = []
        durations = []
        alerts = []
        for order in items:
            refunded_in_time = order["refunded"] and order["refunded"] <= cutoff
            released = order["released"] and order["released"] <= cutoff
            ended = order["closed"] and order["closed"] <= cutoff
            amount += order["amount"] // order["units"]
            if refunded_in_time:
                refund += order["refund_amount"] // order["units"]
                refunded += 1
            if not (refunded_in_time or released or ended):
                unfinished += 1
            entries = charges[order["entitlement"]]
            known = {e["kind"] for e in entries}
            if COSTS - known:
                missing += 1
            for fee in entries:
                totals[fee["kind"]] += fee["cents"]
                minutes += fee["seconds"] / 60
            if released:
                delivered += 1
                if "touch" not in known and not any(
                    e["kind"] == "labor" and (e["seconds"] or e["cents"]) for e in entries
                ):
                    unattended += 1
            rid = order["request_id"]
            tasks = waiting[rid]
            revisions = sum(row["kind"] in ("correction", "file") for row in tasks)
            corrections += revisions
            if rid:
                stop = min([v for v in (cutoff, order["closed"], order["released"]) if v is not None])
                waits.append(
                    sum(max(0, min(i["done"] or stop, stop) - i["created"]) for i in tasks) / 60000
                )
            runs = timings[rid]
            completed = [i for i in runs if i["finished"] and i["finished"] <= cutoff]
            if completed:
                durations.append(sum(max(i["finished"] - i["started"], 0) for i in completed) / 1000)
            if runs:
                started += 1
                if (
                    len(runs) == len(completed) == max(1, order["market_count"])
                    and all(
                        i["status"] == "succeeded" and i["generation"] == 1 and i["attempt"] == 1
                        for i in runs
                    )
                    and not revisions
                ):
                    passed += 1
                if any(i["status"] in ("interrupted", "failed") for i in completed):
                    alerts.append(rid)
        stats.append(
            {
                "service": service,
                "count": count,
                "paid": amount,
                "refund": refund,
                "refunded": refunded,
                "unfinished": unfinished,
                "delivered": delivered,
                "unattended": unattended,
                "unattendedRate": unattended / count,
                "firstPassRate": passed / started if started else None,
                "costs": {k: totals[k] for k in sorted(COSTS)},
                "unknownCosts": missing,
                "manualMinutes": round(minutes / count, 2) if missing == 0 else None,
                "netPerOrder": round((amount - refund - sum(totals.values())) / count, 2)
                if not missing
                else None,
                "p50": percentile(durations, 0.5),
                "p95": percentile(durations, 0.95),
                "customerWait": round(sum(waits) / count, 2),
                "supplements": corrections,
                "alerts": alerts,
            }
        )
    return {"since": since, "until": until, "cutoff": cutoff, "test": test, "rows": stats}


@router.get("/ops/business")
def report(
    db: DB,
    actor: Finance,
    test: bool = False,
    since: int = 0,
    until: int | None = None,
    cutoff: int | None = None,
):
    cutoff = cutoff if cutoff is not None else now()
    until = until if until is not None else cutoff
    check(0 <= since <= until <= cutoff <= now() + 60000, "请核对付款批次与观察截止时间")
    with db.tx(False) as t:
        return business(t, since, until, cutoff, test)


@router.get("/ops/health")
def health(db: DB, actor: Admin):
    with db.tx(False) as t:
        return {
            "pending": t.scalar("SELECT COUNT(*) FROM events WHERE status='pending'"),
            "oldest": t.scalar("SELECT MIN(created) FROM events WHERE status='pending'"),
            "failed": t.scalar("SELECT COUNT(*) FROM events WHERE status='failed'"),
            "leases": t.scalar("SELECT COUNT(*) FROM runs WHERE state='working' AND lease<?", now()),
            "tickets": t.scalar("SELECT COUNT(*) FROM tickets WHERE state='open'"),
            "cost": t.scalar("SELECT COALESCE(SUM(cost),0) FROM runs"),
            "audit": t.all("SELECT actor,ref,action,reason,at FROM audit ORDER BY at DESC LIMIT 100"),
            "external": False,
        }
