import json
import re
from datetime import date

import pyotp

from services.config import ROOT
from services.db import now, pack
from services.security import check, protect

CATALOG = {p["id"]: p for p in json.loads((ROOT / "packages/contracts/catalog.json").read_text("utf8"))}
STAGES = json.loads((ROOT / "packages/contracts/status.json").read_text("utf8"))
REGISTRATION = {"works", "software"}
DAY = 86400000
MARKETS = {
    "小米演练": {"width": 1080, "height": 1920, "icon": 512, "count": 3, "version": "mi-demo-1"},
    "华为演练": {"width": 1080, "height": 2160, "icon": 768, "count": 3, "version": "hw-demo-1"},
}
ACCOUNTS = {
    "甲": "customer",
    "乙": "customer",
    "客服": "support",
    "财务": "finance",
    "复核": "reviewer",
    "营销": "marketing",
    "管理员": "admin",
    "试点": "pilot",
}


def seed(db):
    with db.tx() as t:
        for account, role in ACCOUNTS.items():
            if not t.one("SELECT id FROM accounts WHERE id=?", account):
                t.insert(
                    "accounts",
                    id=account,
                    role=role,
                    factor=protect(db.cfg, account, pyotp.random_base32())
                    if role != "customer"
                    else None,
                )
        for key, p in CATALOG.items():
            if not t.one("SELECT id FROM packages WHERE id=?", key):
                t.insert(
                    "packages",
                    id=key,
                    name=p["name"],
                    sku=p["sku"],
                    price=p["price"],
                    valid_until=now() + 365 * DAY,
                    mode="internal",
                    shop="demo-shop",
                    allowlist="[]",
                    daily=500,
                    issue=1,
                    deliver=1,
                    dispatch=0,
                    template="page-1",
                    workflow="flow-1",
                    rules="demo-1",
                    max_cost=1000,
                    max_steps=30,
                    max_seconds=120,
                )
        for category in ("美术", "小说", "剧本", "软件"):
            key = category + "-demo-1"
            if not t.one("SELECT id FROM rules WHERE id=?", key):
                t.insert(
                    "rules",
                    id=key,
                    agency="演练受理处",
                    category=category,
                    version="demo-1",
                    authorization="代办并代领/代办，本人领取",
                    checklist=pack(
                        ["原始程序", "文档", "权属授权"]
                        if category == "软件"
                        else ["原作", "创作过程", "署名", "授权"]
                    ),
                    valid_from=now() - DAY,
                    valid_until=now() + 365 * DAY,
                )
        for channel in ("本站", "图文平台", "短视频平台", "站内营销"):
            t.execute(
                """INSERT INTO channels(id,enabled,expires,zone,permitted)
                         VALUES (?,?,?,'Asia/Shanghai',?) ON CONFLICT DO NOTHING""",
                (
                    channel,
                    int(channel in ("本站", "站内营销")),
                    now() + 365 * DAY,
                    "站内演练" if channel in ("本站", "站内营销") else "导出",
                ),
            )


def applicable(item, fields):
    return all(
        fields.get(key) in (values if isinstance(values, list) else [values])
        for key, values in item.get("when", {}).items()
    )


def active(service, section, fields):
    return [i for i in CATALOG[service][section] if applicable(i, fields)]


def validate_fields(service, fields, final=False):
    valid = {i["key"]: i for i in active(service, "fields", fields)}
    check(set(fields) <= {*valid, "consent"}, "存在套餐外或当前条件不适用的字段")
    check(isinstance(fields.get("consent", False), bool), "请核对授权")
    for key, f in valid.items():
        value = fields.get(key)
        label = f["label"]
        if not value:
            check(not final, f"请填写{label}")
            continue
        if f.get("type") == "multi":
            check(
                isinstance(value, list)
                and all(isinstance(i, str) for i in value)
                and len(value) == len(set(value))
                and set(value) <= set(f["choices"]),
                f"请核对{label}",
            )
            continue
        check(
            isinstance(value, str) and not re.search(r"[\x00-\x08\x0b-\x1f]", value),
            f"请检查{label}格式",
        )
        check(not re.search(r"(?i)YZ-[a-z0-9_-]{20,}", value), "请勿将服务码填入需求资料")
        if f.get("type") == "number":
            check(
                value.isascii() and value.isdigit() and len(value) <= 3 and 0 < int(value) <= f["max"],
                f"请核对{label}",
            )
        else:
            check(len(value) <= f.get("max", 64) and (not final or value.strip()), f"请核对{label}长度")
        if "choices" in f:
            check(value in f["choices"], f"请重新选择{label}")
        if f.get("type") == "date":
            try:
                check(date.fromisoformat(value) <= date.today(), f"请核对{label}")
            except ValueError:
                check(False, f"请核对{label}")
        if key == "package" and final:
            check(re.fullmatch(r"[a-zA-Z][\w]*(?:\.[a-zA-Z][\w]*)+", value, re.ASCII), "请核对应用包名")
    if final:
        check(fields.get("consent") is True, "请先确认本次资料用途")
        if service == "manual" and fields["source"] == "自有测试站":
            check(fields["role"] == "项目管理员", "自有测试站仅提供项目管理员角色，其他角色请上传截图")
        if service == "pilot":
            check(
                fields["rights"] == "已确认约定"
                and "管理员" in fields["roles"]
                and "记录管理" in fields["modules"],
                "试点至少需要管理员、记录管理和权属确认，其他需求请转售前",
            )
