import json
import re
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from services import storage
from services.api.auth import DB, Reviewer
from services.api.operations import accessible, touch
from services.db import pack
from services.production.market import STATES, archive, decision, verify_package
from services.production.types import Review
from services.references import require_proof
from services.security import Reason, check, require, reveal

router = APIRouter()


def checked_material(t, req, row, data):
    """Verify the exact order, channel and generation before accepting a receipt or releasing."""
    rid, channel = req["id"], row["channel"]
    require_proof(t, req, channel=channel, candidates=[row])
    record = t.one(
        """SELECT m.rule,m.state,m.receipt,m.link,r.evidence,r.versions,i.fields,i.manifest
           FROM markets m JOIN runs r ON m.request_id=r.request_id AND r.channel=m.channel
                AND m.generation=r.generation
           JOIN inputs i ON i.request_id=r.request_id AND i.version=r.version
           WHERE m.request_id=? AND m.channel=? AND r.version=? AND r.id=? AND r.state='succeeded'""",
        rid,
        channel,
        req["version"],
        row["run_id"],
    )
    require(record and record["evidence"], "请核对当前市场执行记录", 409)
    report = None
    if record["state"] in STATES:
        require(record["receipt"], "请核对市场回执", 409)
        report = decision(channel, record["state"], record["receipt"], record["link"])
    else:
        require(
            record["state"] == "prepared" and not record["receipt"] and not record["link"],
            "请核对市场办理进度",
            409,
        )
    suffix = "上架材料与审核记录.zip" if report else "上架材料.zip"
    require(row["name"] == channel + suffix, "请核对市场文件名", 409)
    fields = json.loads(reveal(t.cfg, rid, record["fields"]))
    proof = json.loads(reveal(t.cfg, row["run_id"], record["evidence"]))
    versions = json.loads(record["versions"])
    rule = json.loads(record["rule"])
    original_icon = None
    if versions.get("tool") == "local-1" and "minCount" not in rule and "reference" not in versions:
        # A legacy queued run may already have been processed by the upgraded worker.
        if "checklist" not in proof:
            icon = json.loads(record["manifest"]).get("icon")
            require(icon, "请核对历史图标原件", 409)
            original_icon = storage.get(t, rid, icon["id"], "original")
    else:
        require(
            versions.get("rule") == rule["version"]
            and versions.get("tool") == ("app-pack-2" if "minCount" in rule else "app-pack-1"),
            "请核对当前市场规则和工具版本",
            409,
        )
    try:
        return verify_package(data, fields, channel, rule, proof, report, original_icon=original_icon)
    except Review as exc:
        raise HTTPException(409, f"{channel}核对未通过，{exc}") from exc


class Evidence(Reason):
    channel: Literal["小米演练", "华为演练"]
    status: Literal["listed", "approved", "rejected"]
    receipt: str = Field(pattern=r"^DEMO-[a-zA-Z0-9_-]{3,60}$")
    link: str | None = None


@router.post("/ops/requests/{rid}/markets")
def review(rid: str, body: Evidence, db: DB, actor: Reviewer):
    with db.tx() as t:
        req = accessible(t, rid, actor)
        require(req["service"] == "app" and req["authority"], "不是有效代办订单", 409)
        item = t.one("SELECT * FROM markets WHERE request_id=? AND channel=?", rid, body.channel)
        require(item)
        policy = json.loads(
            t.scalar("SELECT policy FROM inputs WHERE request_id=? AND version=?", rid, req["version"])
        )
        require(policy["agency"] and body.channel in policy["markets"], "未购买代上架", 403)
        if body.status == "listed":
            check(
                body.link
                and re.fullmatch(r"https://demo\.invalid/market/[a-zA-Z0-9_-]{1,80}", body.link),
                "上线结果必须提供已核验的演练地址",
            )
        else:
            check(not body.link, "未上线不能填写上线地址")
        if (
            item["receipt"] == body.receipt
            and item["state"] == body.status
            and item["link"] == body.link
        ):
            return {"duplicate": True}
        require(
            req["state"] == "market_review" and item["state"] == "prepared" and not item["receipt"],
            "审核状态不允许更改",
            409,
        )
        require(
            not t.one("SELECT request_id FROM markets WHERE receipt=?", body.receipt),
            "回执已绑定其他市场",
            409,
        )
        report = decision(body.channel, body.status, body.receipt, body.link)
        candidate = t.one(
            """SELECT blob_id,run_id,channel,name FROM results WHERE request_id=? AND channel=? AND status='candidate'
                        AND kind='market'""",
            rid,
            body.channel,
        )
        require(candidate, "找不到本市场的原始材料包", 409)
        raw = storage.get(t, rid, candidate["blob_id"], "staging")
        prefix = body.channel + "/"
        parts = checked_material(t, req, candidate, raw)
        form = json.loads(parts[prefix + "填报信息.json"])
        form["status"] = report["审核结论"]
        parts[prefix + "填报信息.json"] = pack(form).encode()
        parts[prefix + "审核记录.json"] = pack(report).encode()
        t.execute(
            "UPDATE markets SET state=?,receipt=?,link=? WHERE request_id=? AND channel=?",
            (body.status, body.receipt, body.link, rid, body.channel),
        )
        name = body.channel + "上架材料与审核记录.zip"
        blob = storage.put(t, rid, "staging", "decision", name, archive(parts))
        require(
            t.execute(
                """UPDATE results SET name=?,kind='market',blob_id=? WHERE request_id=? AND channel=?
                          AND status='candidate'""",
                (name, blob, rid, body.channel),
            ).rowcount
            == 1,
            "候选材料异常",
            409,
        )
        if not t.one("SELECT channel FROM markets WHERE request_id=? AND receipt IS NULL", rid):
            t.execute("UPDATE requests SET state='review' WHERE id=?", (rid,))
        touch(t, req, actor, "核实市场回执 " + body.channel, body.reason)
        return {"ok": True}
