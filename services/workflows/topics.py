"""Aggregate anonymous quick questions. Only approved catalog facts enter the copy generator."""

from fastapi import HTTPException

from services.catalog import CATALOG, DAY
from services.db import uid
from services.production.content import SOURCES, generate
from services.security import check, digest

DAYS = 7
THRESHOLD = 3
SERVICES = ("manual", "software", "works", "acceptance", "app")


def record_choice(t, service, topic, visitor, ts):
    # Use a different purpose for every service and question. No raw visitor or question text.
    key = digest(t.cfg, f"topic/{service}/{topic}", visitor)
    t.execute(
        """INSERT INTO topic_choices(service,topic,fingerprint,chosen) VALUES (?,?,?,?)
           ON CONFLICT(service,topic,fingerprint) DO UPDATE SET chosen=excluded.chosen""",
        (service, topic, key, ts),
    )


def overview(t, ts):
    counts = {
        (r["service"], r["topic"]): r["n"]
        for r in t.all(
            """SELECT service,topic,COUNT(*) AS n FROM topic_choices
            WHERE chosen>? GROUP BY service,topic""",
            ts - DAYS * DAY,
        )
    }
    current = {
        (r["service"], r["topic"]): r["n"]
        for r in t.all(
            """SELECT service,topic,COUNT(*) AS n FROM materials
            WHERE status IN ('generated','approved') AND expires>? AND topic IS NOT NULL
            GROUP BY service,topic""",
            ts,
        )
    }
    blocked = {
        row["ref"]
        for row in t.all(
            "SELECT ref FROM tickets WHERE owner='marketing' AND kind='自动拟稿未通过内容检查' AND state='open'"
        )
    }
    packages = {p["id"]: p for p in t.all("SELECT id,issue,mode,valid_until,auto_topics FROM packages")}
    for service in SERVICES:
        p = packages[service]
        yield {
            "service": service,
            "enabled": bool(p["auto_topics"]),
            "active": bool(p["issue"] and p["mode"] != "paused" and p["valid_until"] > ts),
            "until": p["valid_until"],
            "items": [
                {
                    "topic": topic,
                    "blocked": f"topic/{service}/{topic}" in blocked,
                    "count": counts.get((service, topic), 0),
                    "available": current.get((service, topic), 0),
                }
                for topic in SOURCES
            ],
        }


def draft(t, service, topic, until, ts, actor, reason, count=None):
    # Validate all three variants before inserting any one of them.
    try:
        copies = list(generate(service, topic))
        check(
            len(copies) == 3 and {m["kind"] for m in copies} == {"指南", "图文文案", "短视频脚本"},
            "三类素材未齐备",
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, "素材依据或模板需核实") from exc
    output = []
    for material in copies:
        key = uid("M-")
        output.append(
            t.insert(
                "materials",
                id=key,
                service=service,
                topic=topic,
                interest_count=count,
                **material,
                status="generated",
                expires=min(until, ts + 30 * DAY),
                created=ts,
            )
        )
        t.audit(key, actor, "匿名咨询自动拟稿" if count is not None else "生成待审核文案", reason)
    return output


def refresh(t, ts):
    # The workflow worker already holds the same write lock as manual draft creation.
    t.execute("DELETE FROM topic_choices WHERE chosen<=?", (ts - DAYS * DAY,))
    if not t.one("SELECT 1 FROM topic_choices LIMIT 1"):
        return
    for group in overview(t, ts):
        if not group["enabled"] or not group["active"]:
            continue
        service = group["service"]
        for item in group["items"]:
            if item["count"] < THRESHOLD or item["available"] or item["blocked"]:
                continue
            topic = item["topic"]
            ref = f"topic/{service}/{topic}"
            try:
                draft(
                    t,
                    service,
                    topic,
                    group["until"],
                    ts,
                    "scheduler",
                    f"近 {DAYS} 天 {item['count']} 次独立匿名选择，仅生成待审核素材",
                    item["count"],
                )
            except HTTPException:
                t.ticket(ref, "自动拟稿未通过内容检查", "marketing")
                t.audit(
                    ref, "scheduler", "自动拟稿转人工", CATALOG[service]["name"] + " · " + SOURCES[topic]
                )
