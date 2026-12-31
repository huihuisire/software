"""An explicit, unpriced hand-off. Only controlled categories reach the lead queue."""

from services.db import now, uid
from services.security import require


def current(t, rid):
    return t.one(
        """SELECT l.id,l.state,l.readiness AS scope FROM pilot_quotes q JOIN leads l ON q.lead_id=l.id
           WHERE q.request_id=? AND l.service='pilot'""",
        rid,
    )


def cancel(t, rid):
    entry = current(t, rid)
    if not entry or entry["state"] != "pending":
        return entry
    key = entry["id"]
    t.execute("UPDATE leads SET state='cancelled' WHERE id=? AND state='pending'", (key,))
    t.execute(
        """UPDATE tickets SET state='cancelled',resolved=?,resolution='本次核价已停止'
           WHERE ref=? AND owner='marketing' AND kind='售前范围核对' AND state='open'""",
        (now(), key),
    )
    t.audit(key, "workflow", "停止售前核价")
    return {**entry, "state": "cancelled"}


def request(t, rid, actor, previous, reasons):
    entry = current(t, rid)
    scope = "、".join(reasons)
    if entry and entry["state"] == "pending":
        require(entry["scope"] == scope, "当前类别已变化，请撤回原核价后重新申请", 409)
        return entry
    if entry and entry["state"] == "resolved" and entry["scope"] == scope:
        return entry
    # A late retry after a withdrawal must never reopen the cancelled lead.
    require(previous == (entry and entry["id"]), "核价记录已更新，请刷新确认", 409)
    key = uid("Q-")
    t.insert(
        "leads",
        id=key,
        service="pilot",
        visitor=None,
        account=None,
        deadline="范围核价",
        readiness=scope,
        handoff=1,
        created=now(),
        state="pending",
        basis="客户主动申请",
    )
    if entry:
        t.execute("UPDATE pilot_quotes SET lead_id=? WHERE request_id=?", (key, rid))
    else:
        t.insert("pilot_quotes", request_id=rid, lead_id=key)
    t.ticket(key, "售前范围核对", "marketing")
    t.audit(rid, actor, "申请试点售前核价")
    return {"id": key, "state": "pending", "scope": scope}
