from fastapi import HTTPException

from services.catalog import DAY
from services.db import now
from services.production.content import check_copy
from services.workflows.topics import refresh

# The display and attribution paths must agree even between scheduler ticks.
PUBLICATION_TABLES = """
    FROM publications p JOIN materials m ON m.id=p.material
    JOIN packages g ON g.id=m.service JOIN channels c ON c.id=p.channel
"""
LIVE = """
    p.state='published' AND p.confirmed IS NOT NULL AND m.status='approved'
    AND m.approved_by IS NOT NULL AND m.expires>? AND g.mode!='paused'
    AND g.valid_until>? AND c.enabled=1 AND c.expires>?
"""


def source(t, campaign, service, account=None):
    if campaign in ("guide", "direct", "store", "search"):
        return campaign
    if not campaign.startswith("P-"):
        return "unknown"
    ts = now()
    row = t.one(
        "SELECT p.channel,p.target "
        + PUBLICATION_TABLES
        + " WHERE "
        + LIVE
        + " AND p.id=? AND m.service=?",
        ts,
        ts,
        ts,
        campaign,
        service,
    )
    if not row:
        return "unknown"
    if row["channel"] == "站内营销":
        # A private placement would identify the recipient. Retain only the channel.
        return "inbox" if account and row["target"] == account and subscribed(t, account) else "unknown"
    return campaign if not row["target"] else "unknown"


def subscribed(t, account):
    return (
        t.scalar(
            """SELECT c.allowed FROM consents c JOIN accounts a ON a.id=c.account
                     WHERE c.account=? AND c.purpose='marketing' AND a.enabled=1""",
            account,
        )
        == 1
    )


def tick(db):
    """The publisher only writes this site's feed and opt-in inbox."""
    ts = now()
    with db.tx() as t:
        t.execute(
            """UPDATE materials SET status='expired' WHERE expires<=? OR service IN
                  (SELECT id FROM packages WHERE mode='paused' OR valid_until<=?)""",
            (ts, ts),
        )
        t.execute("""UPDATE publications SET state='expired',error='依据已到期或套餐已暂停'
                  WHERE state NOT IN ('withdrawn','cancelled','expired') AND material IN
                  (SELECT id FROM materials WHERE status='expired')""")
        refresh(t, ts)
        rows = t.all(
            """SELECT p.*,m.status,m.title,m.body,c.enabled,c.expires AS permission_until
                    FROM publications p JOIN materials m ON m.id=p.material JOIN channels c ON c.id=p.channel
                    WHERE p.state='scheduled' AND p.due<=? ORDER BY p.due""",
            ts,
        )
        for p in rows:
            if p["status"] != "approved":
                continue
            try:
                check_copy(p["title"] + p["body"])
            except HTTPException:
                t.execute(
                    "UPDATE publications SET state='failed',error='未通过发布前内容检查' WHERE id=?",
                    (p["id"],),
                )
                t.ticket(p["id"], "内容需重新审核", "marketing")
                t.audit(p["id"], "scheduler", "阻止不合格内容发布")
                continue
            if (
                not p["enabled"]
                or p["permission_until"] <= ts
                or p["channel"] not in ("本站", "站内营销")
            ):
                t.execute(
                    "UPDATE publications SET state='export',error='无有效外发权限' WHERE id=?",
                    (p["id"],),
                )
                continue
            if p["channel"] == "站内营销" and (
                not subscribed(t, p["target"])
                or t.one(
                    """SELECT id FROM publications WHERE target=? AND channel='站内营销'
                     AND sent>? AND id<>?""",
                    p["target"],
                    ts - DAY,
                    p["id"],
                )
            ):
                t.execute(
                    "UPDATE publications SET state='cancelled',error='许可撤回或触达频率已达上限' WHERE id=?",
                    (p["id"],),
                )
                continue
            t.execute(
                """UPDATE publications SET state='published',sent=?,confirmed=?,receipt=?
                      WHERE id=? AND state='scheduled'""",
                (ts, ts, "local-" + p["id"], p["id"]),
            )
            t.audit(p["id"], "scheduler", "站内发布已确认")
