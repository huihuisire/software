import io
import json
import re
from typing import Literal
from zipfile import ZipFile

from fastapi import APIRouter
from pydantic import Field

from services import storage
from services.api.auth import DB, Reviewer
from services.api.operations import accessible, touch
from services.db import pack
from services.production.market import archive
from services.security import Reason, check, require

router = APIRouter()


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
        t.execute(
            "UPDATE markets SET state=?,receipt=?,link=? WHERE request_id=? AND channel=?",
            (body.status, body.receipt, body.link, rid, body.channel),
        )
        conclusion = {"approved": "审核通过", "listed": "已上线", "rejected": "审核未通过"}[body.status]
        report = pack(
            {
                "渠道": body.channel,
                "演练回执": body.receipt,
                "审核结论": conclusion,
                "演练链接": body.link,
                "真实上线": False,
            }
        )
        candidate = t.one(
            """SELECT blob_id FROM results WHERE request_id=? AND channel=? AND status='candidate'
                        AND kind='market'""",
            rid,
            body.channel,
        )
        require(candidate, "找不到本市场的原始材料包", 409)
        raw = storage.get(t, rid, candidate["blob_id"], "staging")
        prefix = body.channel + "/"
        with ZipFile(io.BytesIO(raw)) as bundle:
            parts = {n: bundle.read(n) for n in bundle.namelist()}
        require(
            all(n.startswith(prefix) for n in parts) and prefix + "填报信息.json" in parts,
            "材料与市场不匹配",
            409,
        )
        form = json.loads(parts[prefix + "填报信息.json"])
        form["status"] = conclusion
        parts[prefix + "填报信息.json"] = pack(form).encode()
        parts[prefix + "审核记录.json"] = report.encode()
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
