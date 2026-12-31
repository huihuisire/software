"""Record manually checked originals. Never impersonate an authority or synthesize a decision."""

import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter
from fastapi import Body as Payload
from pydantic import Field, StrictBool

from services import storage
from services.api.auth import DB, Admin
from services.api.files import fields_for
from services.api.operations import accessible, current_collation, touch
from services.api.requests import open_task
from services.api.trade import stage, stop
from services.catalog import DAY, REGISTRATION
from services.db import now, pack, sha, uid
from services.references import require_proof
from services.security import Reason, check, require, throttle

router = APIRouter()
STEPS = {
    "processing": ("submitted", "rejected"),
    "submitted": ("accepted", "correction", "rejected"),
    "accepted": ("issued", "correction", "rejected"),
}


def downloads_for_review(t, actor, rid):
    return {
        row["id"]: row["at"]
        for row in t.all(
            """SELECT b.id,v.at FROM blobs b JOIN live_reviews v ON v.blob_id=b.id AND v.request_id=b.request_id
            AND v.digest=b.digest WHERE b.request_id=? AND v.account=? AND b.scan='clean'
            AND b.deleted IS NULL AND b.expires>? AND v.at>?""",
            rid,
            actor,
            now(),
            now() - DAY,
        )
    }


def require_read(t, actor, rid, key):
    require(
        key in downloads_for_review(t, actor, rid),
        "请先下载并核对本次放行的全部文件，复核记录保留 24 小时。",
        409,
    )


def available(t, rid, actor):
    req = accessible(t, rid, actor)
    require(
        req["service"] in REGISTRATION and req["state"] == "case" and req["authority"],
        "登记材料尚未完成核对或已结案",
        409,
    )
    require_proof(t, req)
    packets = current_collation(t, req)
    require(len(packets) == 1, "缺少本版登记核对包", 409)
    require_read(t, actor.id, rid, next(iter(packets)))
    return req


@router.post("/ops/requests/{rid}/original")
def original(
    rid: str,
    ext: Literal["pdf", "png", "jpg", "jpeg"],
    body: Annotated[bytes, Payload(media_type="application/octet-stream")],
    db: DB,
    actor: Admin,
):
    throttle(db, "receipt:" + actor.id, 15)
    with db.tx(False) as t:
        available(t, rid, actor)
    name = "机构凭据." + ext
    storage.scan(name, body, {"pdf", "png", "jpg", "jpeg"})
    with db.tx() as t:
        req = available(t, rid, actor)
        key = storage.put(t, rid, "staging", "receipt-" + str(req["version"]), name, body, days=1)
        t.audit(rid, actor.id, "待核验凭据入库", trace=key)
    return {"file": key, "digest": sha(body)}


class Receipt(Reason):
    kind: Literal["submitted", "accepted", "issued", "correction", "rejected"]
    channel: str = Field(min_length=3, max_length=70, pattern=r"^[\p{Han}A-Za-z0-9（）()· -]+$")
    caseNo: str = Field(min_length=3, max_length=90, pattern=r"^[\p{Han}A-Za-z0-9（）()【】〔〕./_-]+$")
    title: str = Field(min_length=1, max_length=120)
    owner: str = Field(min_length=1, max_length=160)
    version: str = Field(min_length=1, max_length=100)
    file: str = Field(pattern="^B-[a-f0-9]{20}$")
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    at: int = Field(strict=True, gt=0)
    verified: StrictBool
    slot: str = Field(default="", max_length=32)
    due: int | None = None


@router.post("/ops/requests/{rid}/receipts")
def record(rid: str, body: Receipt, db: DB, actor: Admin):
    check(body.verified, "请在机构官方渠道核验原件、授权和签章")
    check(not re.search(r"(?i)demo|模拟|演练|测试", body.channel + body.caseNo), "只接受正式机构凭据")
    with db.tx() as t:
        req = available(t, rid, actor)
        require(body.kind in STEPS.get(req["stage"], ()), "请按实际受理顺序录入，不能重复或跳步", 409)
        item = t.one(
            "SELECT digest,policy FROM inputs WHERE request_id=? AND version=?", rid, req["version"]
        )
        require(json.loads(item["policy"])["rule"]["valid_until"] > now(), "登记规则已到期", 409)
        fields = fields_for(t, req)
        check(
            all(fields[k] == getattr(body, k) for k in ("title", "version", "owner")),
            "请核对原件名称、版本和权利人，与本单锁定信息不一致",
        )
        previous = t.scalar("SELECT MAX(at) FROM case_events WHERE request_id=?", rid)
        check((previous or req["submitted"] - 60000) <= body.at <= now(), "请核对凭据时间与顺序")
        case = t.one("SELECT * FROM case_numbers WHERE request_id=?", rid)
        if case:
            require(
                case["channel"] == body.channel and case["case_no"] == body.caseNo,
                "机构或办件号与本单不一致",
                409,
            )
        else:
            require(
                not t.one(
                    "SELECT request_id FROM case_numbers WHERE channel=? AND case_no=?",
                    body.channel,
                    body.caseNo,
                ),
                "此办件号已登记",
                409,
            )
            t.insert("case_numbers", request_id=rid, channel=body.channel, case_no=body.caseNo)
        blob = t.one(
            "SELECT * FROM blobs WHERE id=? AND request_id=? AND slot=?",
            body.file,
            rid,
            "receipt-" + str(req["version"]),
        )
        require(
            blob
            and blob["digest"] == body.digest
            and not t.one("SELECT event FROM live_receipts WHERE digest=?", body.digest),
            "凭据已使用或与当前版本不符",
            409,
        )
        data = storage.get(t, rid, body.file, "staging")
        require(sha(data) == body.digest, "原件摘要已改变", 409)
        event = uid("E-")
        t.execute("UPDATE blobs SET expires=? WHERE id=?", (now() + t.cfg.keep_days * DAY, body.file))
        t.insert(
            "case_events",
            id=event,
            request_id=rid,
            channel=body.channel,
            case_no=body.caseNo,
            kind=body.kind,
            evidence=body.file,
            at=body.at,
            recorded=now(),
            actor=actor.id,
            source="运营核验原件",
            fingerprint=sha(pack(body.model_dump()).encode()),
            status="confirmed",
            comparison=pack({"名称": True, "版本": True, "权利人": True}),
        )
        t.insert(
            "live_receipts",
            event=event,
            version=req["version"],
            digest=body.digest,
            input_digest=item["digest"],
            verified_at=now(),
        )
        if body.kind in ("submitted", "accepted"):
            stage(t, rid, body.kind)
        elif body.kind == "rejected":
            stop(t, rid, "rejected", "受理机构未予通过，请与原店铺核对正式结论和后续安排。")
        elif body.kind == "correction":
            check(body.slot and body.due and body.due > now(), "请按通知核实补正材料和未来的截止时间")
            open_task(
                t, req, "correction", body.slot, 72, actor.id, body.reason, resume="case", due=body.due
            )
        else:
            if fields["authorization"] == "代办，本人领取":
                name = "本人领取指引.txt"
                instructions = guide(body.channel, body.caseNo)
                key = storage.put(t, rid, "staging", "collection", name, instructions)
                kind = "collection"
            else:
                require(blob["name"].endswith(".pdf"), "代领证书请提交机构核发的 PDF 原件", 422)
                kind = "certificate"
                name = "软件著作权登记证书.pdf" if req["service"] == "software" else "作品登记证书.pdf"
                key = body.file
            t.insert(
                "results",
                id=uid("D-"),
                request_id=rid,
                set_id=event,
                blob_id=key,
                name=name,
                kind=kind,
                channel=body.channel,
                status="candidate",
                created=now(),
            )
            t.execute("UPDATE requests SET state='review',updated=? WHERE id=?", (now(), rid))
        touch(t, req, actor, "核验机构原件 " + body.kind, body.reason)
        return {"ok": True}


def guide(channel, number):
    return f"本人领取指引\n受理机构　{channel}\n办件号　{number}\n请本人登录该机构的官方办理渠道，在本人办件中按以上编号领取原件。请勿向他人提供密码或验证码。\n".encode()


def verify_release(t, req, rows, policy):
    rid = req["id"]
    require(
        len(rows) == 1 and policy["rule"]["valid_until"] > now(), "请核对本单登记规则和核发原件", 409
    )
    row = rows[0]
    record = t.one(
        """SELECT e.*,l.digest FROM case_events e JOIN live_receipts l ON e.id=l.event
               JOIN inputs i ON i.request_id=e.request_id AND i.version=l.version AND i.digest=l.input_digest
               WHERE e.id=? AND e.request_id=? AND e.kind='issued' AND e.status='confirmed' AND l.version=?""",
        row["set_id"],
        rid,
        req["version"],
    )
    require(
        record
        and not row["link"]
        and sha(storage.get(t, rid, record["evidence"], "staging")) == record["digest"],
        "未取得本单核发凭据或凭据校验不通过",
        409,
    )
    if fields_for(t, req)["authorization"] == "代办，本人领取":
        require(
            row["kind"] == "collection"
            and storage.get(t, rid, row["blob_id"], "staging")
            == guide(record["channel"], record["case_no"]),
            "仅允许本人领取指引",
            409,
        )
    else:
        require(
            row["kind"] == "certificate" and row["blob_id"] == record["evidence"], "请核对核发原件", 409
        )
