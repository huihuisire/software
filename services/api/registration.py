"""Evidence-driven case ledger. Only synthetic, reviewer-confirmed records are supported."""

import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import Field

from services import storage
from services.api.auth import DB, Admin, Customer, Reviewer
from services.api.files import fields_for, owned
from services.api.operations import accessible, touch
from services.api.requests import open_task
from services.api.trade import stage, stop
from services.catalog import DAY, REGISTRATION
from services.db import now, pack, sha, uid
from services.references import require_proof
from services.security import Reason, check, require

router = APIRouter()
NAMES = {
    "title": "名称",
    "version": "版本",
    "owner": "权利人",
    "request": "需求编号",
    "caseNo": "办件号",
    "channel": "受理机构",
    "kind": "事件",
    "demo": "来源",
    "deadline": "补正截止时间",
    "slot": "补正材料",
}
STEPS = {
    "processing": ("submitted", "rejected"),
    "submitted": ("accepted", "correction", "rejected"),
    "accepted": ("issued", "correction", "rejected"),
}


class Receipt(Reason):
    event: str = Field(pattern=r"^[A-Za-z0-9_-]{3,80}$")
    channel: Literal["演练受理处"]
    case_no: str = Field(pattern=r"^DEMO-[A-Za-z0-9_-]{3,70}$")
    kind: Literal["submitted", "accepted", "correction", "issued", "rejected", "unknown"]
    at: int = Field(gt=0)
    original: str | None = Field(default=None, max_length=50000)
    verified: bool = False
    lookup: bool = False
    slot: str = ""
    hours: int = Field(default=72, ge=1, le=168)
    deadline: str | None = Field(
        default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}\+08:00$"
    )


def compare(raw, expected):
    try:
        data = storage.evidence_json(raw)
    except (ValueError, RecursionError):
        check(False, "请上传字段唯一、格式正确的演练原件 JSON")
    check(isinstance(data, dict) and set(data) <= set(expected), "演练原件含未授权字段")
    return {NAMES[k]: v == data.get(k) and type(v) is type(data.get(k)) for k, v in expected.items()}


def requirements(t, req, case_no, kind, channel):
    fields = fields_for(t, req)
    return {
        "demo": True,
        "request": req["id"],
        "caseNo": case_no,
        "kind": kind,
        "title": fields["title"],
        "version": fields["version"],
        "owner": fields["owner"],
        "channel": channel,
    }


@router.post("/ops/requests/{rid}/receipts")
def receipt(rid: str, body: Receipt, actor: Reviewer, db: DB):
    # Preserve the event fingerprint of older receipts without a notice deadline.
    fingerprint = sha(
        pack(body.model_dump(exclude={"deadline"} if body.deadline is None else set())).encode()
    )
    with db.tx() as t:
        req = accessible(t, rid, actor)
        require(req["service"] in REGISTRATION, "非登记订单", 409)
        previous = t.one("SELECT * FROM case_events WHERE id=?", body.event)
        if previous:
            require(
                previous["request_id"] == rid and previous["fingerprint"] == fingerprint,
                "回执事件冲突",
                409,
            )
            require(previous["status"] != "blocked", "本次原件未通过核验", 409)
            return {"duplicate": True}
        require(req["authority"] and req["state"] == "case", "当前未完成登记材料核实或已结案", 409)
        require_proof(t, req)
        policy = json.loads(
            t.scalar("SELECT policy FROM inputs WHERE request_id=? AND version=?", rid, req["version"])
        )
        require(
            policy["rule"]["agency"] == body.channel and policy["rule"]["valid_until"] > now(),
            "机构规则不匹配或已过期",
            409,
        )
        case = t.one(
            "SELECT * FROM case_numbers WHERE request_id=? OR (channel=? AND case_no=?)",
            rid,
            body.channel,
            body.case_no,
        )
        require(
            not case or (case["request_id"] == rid and case["case_no"] == body.case_no),
            "办件号与订单冲突",
            409,
        )
        unresolved = t.one(
            "SELECT id,channel,case_no FROM case_events WHERE request_id=? AND status='unknown'", rid
        )
        require(
            not unresolved
            or (
                body.lookup
                and body.kind != "unknown"
                and body.case_no == unresolved["case_no"]
                and body.channel == unresolved["channel"]
            ),
            "请先按原办件号查询未知回执，不能重复提交",
            409,
        )
        check(req["submitted"] <= body.at <= now() + 30000, "回执时间不在办理范围内")
        check(
            body.kind == "correction" or (not body.slot and body.deadline is None),
            "仅补正通知可指定材料与截止时间",
        )
        due = None
        if body.deadline:
            check(
                body.slot and "hours" not in body.model_fields_set, "请指定补正材料，仅使用通知截止时间"
            )
            try:
                due = int(datetime.fromisoformat(body.deadline).timestamp()) * 1000
            except (ValueError, OverflowError):
                check(False, "请核对通知截止日期和时间")
            check(due > max(now(), body.at), "截止时间已过或早于通知，请向受理方核实")
        fields = {
            "id": body.event,
            "request_id": rid,
            "channel": body.channel,
            "case_no": body.case_no,
            "kind": body.kind,
            "at": body.at,
            "recorded": now(),
            "actor": actor.id,
            "source": "演练回执查询" if body.lookup else "演练人工核验",
            "fingerprint": fingerprint,
        }
        if body.kind == "unknown":
            t.insert("case_events", **fields, status="unknown")
            t.ticket(rid, "外部状态不明，请查回执")
            touch(t, req, actor, "外部状态待确认", body.reason)
            return {"status": "unknown"}
        check(body.verified and body.original, "须核对原始凭据，识别结果不能代替原件")
        if body.kind == "submitted" and req["stage"] != "processing":
            require(False, "已有提交凭据，请勿重复提交", 409)
        last = t.scalar("SELECT MAX(at) FROM case_events WHERE request_id=? AND status='confirmed'", rid)
        require(
            (not last or last <= body.at) and body.kind in STEPS.get(req["stage"], ()),
            "不接受乱序、重复或跳过必要凭据",
            409,
        )
        expected = requirements(t, req, body.case_no, body.kind, body.channel)
        if body.deadline:
            expected.update(deadline=body.deadline, slot=body.slot)
        compare_result = compare(body.original, expected)
        matches = all(compare_result.values())
        data = body.original.encode()
        blob = storage.put(t, rid, "staging", "receipt", f"演练回执-{body.kind}.json", data)
        t.insert(
            "case_events",
            **fields,
            evidence=blob,
            status="confirmed" if matches else "blocked",
            comparison=pack(compare_result),
        )
        if not matches:
            reason = "、".join(k for k, v in compare_result.items() if not v) + "不匹配"
            t.ticket(rid, reason)
            touch(t, req, actor, "阻止错证", reason)
            return JSONResponse({"detail": reason}, 409)
        if not case:
            t.insert("case_numbers", channel=body.channel, case_no=body.case_no, request_id=rid)
        if unresolved:
            t.execute("UPDATE case_events SET status='resolved' WHERE id=?", (unresolved["id"],))
            t.execute(
                "UPDATE tickets SET state='resolved',resolved=?,resolution='已取得回执' WHERE ref=? AND kind='外部状态不明，请查回执' AND state='open'",
                (now(), rid),
            )
        if body.kind in ("submitted", "accepted"):
            stage(t, rid, body.kind)
        elif body.kind == "correction":
            open_task(
                t,
                req,
                "correction",
                body.slot,
                body.hours,
                actor.id,
                body.reason,
                resume="case",
                due=due,
            )
            if due:
                first_expiry = t.scalar(
                    """SELECT MIN(b.expires) FROM blobs b JOIN attachments a
                       ON b.id=a.blob_id AND b.request_id=a.request_id
                       WHERE a.request_id=? AND a.slot<>?""",
                    rid,
                    body.slot,
                )
                if (first_expiry and first_expiry <= due) or policy["rule"]["valid_until"] <= due:
                    t.ticket(rid, "补正截止前原件或规则将到期，请核实办理安排")
        elif body.kind == "rejected":
            stop(t, rid, "rejected", "演练机构反馈本次未通过。请按原交易渠道核对后续处理方式。")
        elif body.kind == "issued":
            self_collect = fields_for(t, req)["authorization"] == "代办，本人领取"
            key = uid("D-")
            t.insert(
                "results",
                id=key,
                request_id=rid,
                set_id=body.event,
                blob_id=None if self_collect else blob,
                name="本人领取指引" if self_collect else "演练核发记录.json",
                link="/guide/" + key if self_collect else None,
                channel=body.channel,
                kind="guide" if self_collect else "certificate",
                status="candidate",
                created=now(),
            )
            t.execute("UPDATE requests SET state='review' WHERE id=?", (rid,))
        touch(t, req, actor, "核验回执 " + body.kind, body.reason)
        return {"status": "confirmed", "matches": compare_result}


def verify_release(t, req, rows, policy):
    require(len(rows) == 1 and policy["rule"]["valid_until"] > now(), "登记规则或证书状态异常", 409)
    result = rows[0]
    event = t.one(
        """SELECT e.* FROM case_events e JOIN case_numbers c ON c.request_id=e.request_id
               AND c.channel=e.channel AND c.case_no=e.case_no WHERE e.request_id=? AND e.id=?
               AND e.kind='issued' AND e.status='confirmed'""",
        req["id"],
        result["set_id"],
    )
    require(event and event["channel"] == policy["rule"]["agency"], "未取得匹配的核发凭据", 409)
    raw = storage.get(t, req["id"], event["evidence"], "staging")
    checks = compare(raw, requirements(t, req, event["case_no"], "issued", event["channel"]))
    require(all(checks.values()) and pack(checks) == event["comparison"], "核发记录与原件不一致", 409)
    self_collect = fields_for(t, req)["authorization"] == "代办，本人领取"
    if self_collect:
        require(
            result["link"] == "/guide/" + result["id"]
            and not result["blob_id"]
            and result["kind"] == "guide",
            "本人领取范围不符",
            409,
        )
    else:
        require(
            result["blob_id"] == event["evidence"]
            and result["kind"] == "certificate"
            and not result["link"],
            "代领凭据不一致",
            409,
        )


@router.get("/me/results/{key}/guide")
def collection(key: str, actor: Customer, db: DB):
    with db.tx() as t:
        row = t.one(
            """SELECT s.*,c.case_no,c.channel AS institution FROM results s
                   JOIN case_numbers c ON s.request_id=c.request_id WHERE s.id=? AND s.kind='guide' AND s.status='active'""",
            key,
        )
        require(row)
        req = owned(t, row["request_id"], actor.id)
        require(
            req["active_set"] == row["set_id"]
            and req["authority"]
            and req["deliver"]
            and req["entitlement"] == "bound"
        )
        require(row["released"] + t.cfg.keep_days * DAY > now())
        t.insert("downloads", id=uid(), result_id=key, request_id=req["id"], account=actor.id, at=now())
        t.event("collected", req["id"])
        t.audit(req["id"], actor.id, "查看本人领取指引", trace=key)
        return {
            "caseNo": row["case_no"],
            "agency": row["institution"],
            "instructions": "请本人在已核验的受理机构账号下，按办件号查找核发记录。本次为内部演练，未接通真实领证渠道。",
        }


class Rule(Reason):
    category: Literal["美术", "剧本", "小说", "软件"]
    version: str = Field(pattern=r"^[a-zA-Z0-9_-]{2,30}$")
    authorization: Literal["代办并代领", "代办，本人领取", "代办并代领/代办，本人领取"]
    checklist: list[str] = Field(min_length=1, max_length=20)
    valid_until: int


@router.get("/ops/rules")
def rules(db: DB, actor: Admin):
    with db.tx(False) as t:
        return t.all("SELECT * FROM rules ORDER BY valid_from DESC")


@router.post("/ops/rules")
def rule(body: Rule, actor: Admin, db: DB):
    check(
        body.valid_until > now() and all(0 < len(x) <= 80 for x in body.checklist), "请核对有效期和清单"
    )
    with db.tx() as t:
        key = body.category + "-" + body.version
        require(not t.one("SELECT id FROM rules WHERE id=?", key), "规则版本已存在", 409)
        start = max(
            now(),
            1 + (t.scalar("SELECT MAX(valid_from) FROM rules WHERE category=?", body.category) or 0),
        )
        t.insert(
            "rules",
            id=key,
            category=body.category,
            version=body.version,
            agency="演练受理处",
            authorization=body.authorization,
            checklist=pack(body.checklist),
            valid_from=start,
            valid_until=body.valid_until,
        )
        for row in t.all("""SELECT r.id,i.policy FROM requests r JOIN inputs i ON i.request_id=r.id AND i.version=r.version
                          WHERE r.service IN ('works','software') AND r.state NOT IN ('closed','released')"""):
            if json.loads(row["policy"])["rule"]["category"] == body.category:
                t.ticket(row["id"], "登记规则变更，请复核原版本")
        t.audit(key, actor.id, "新增机构规则版本", body.reason)
        return {"id": key}
