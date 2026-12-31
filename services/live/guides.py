"""Public pre-sale checklists. Only a voluntary inquiry creates an anonymous attribution record."""

import html
import os
import re
import secrets
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import Field, StrictBool

from services.api.auth import DB, Admin
from services.api.trade import issuing
from services.catalog import CATALOG, DAY
from services.config import ROOT
from services.db import now
from services.live.runtime import SERVICES
from services.security import Body, Reason, check, digest, require, sensitive, throttle

router = APIRouter()
Channel = Literal["site", "article", "poster", "video", "store"]
DEFAULT_SHOPS = (
    "item.taobao.com,detail.tmall.com,www.goofish.com,item.jd.com,weidian.com,mobile.yangkeduo.com"
)
LIFETIME = 7 * DAY


def hosts():
    return sorted(
        {
            item.strip().lower()
            for item in os.getenv("YEZHOU_SHOP_HOSTS", DEFAULT_SHOPS).split(",")
            if re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", item.strip())
        }
    )


def public_link(url):
    if not url:
        return ""
    check(
        re.fullmatch(r"https://[a-zA-Z0-9.-]+/[a-zA-Z0-9_./%?=&+-]+", url) and not sensitive(url),
        "请使用不含账号、口令或个人资料的公开 HTTPS 商品地址",
    )
    parts = urlsplit(url)
    check(parts.hostname in hosts(), "该店铺域名尚未在服务器登记")
    entries = parse_qsl(parts.query, keep_blank_values=True)
    allowed = {"id", "itemid", "item_id", "goods_id", "sku", "skuid", "sku_id", "shopid", "product_id"}
    check(
        all(k.lower() in allowed and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", v) for k, v in entries)
        and len(set(k.lower() for k, _ in entries)) == len(entries)
        and (parts.path != "/" or entries),
        "只保留商品链接和商品编号，请去掉追踪或跳转参数",
    )
    return url


def guide(t, key):
    require(key in SERVICES)
    package = t.one("SELECT issue,mode,valid_until FROM packages WHERE id=?", key)
    require(package)
    enabled = bool(issuing(package))
    url = t.scalar("SELECT value FROM settings WHERE key=?", "shop-link:" + key) or ""
    if url and urlsplit(url).hostname not in hosts():
        url = ""
    return {"service": key, "enabled": enabled, "shop": url if enabled else ""}


@router.get("/public/guides/{key}")
def public(key: str, db: DB):
    with db.tx(False) as t:
        return guide(t, key)


class Inquiry(Body):
    channel: Channel
    consent: StrictBool


@router.post("/public/guides/{key}/inquiries")
def inquire(key: str, body: Inquiry, request: Request, db: DB):
    require(key in SERVICES)
    check(body.consent, "请先确认生成匿名咨询号")
    remote = request.client.host if request.client else "local"
    throttle(db, "guide:" + digest(db.cfg, "remote", remote), 10, 300)
    with db.tx() as t:
        require(guide(t, key)["enabled"], "当前服务暂停接单，请稍后再来", 409)
        code = "YQ-" + secrets.token_hex(7).upper()
        ts = now()
        t.insert(
            "live_inquiries",
            digest=digest(t.cfg, "inquiry", code),
            service=key,
            channel=body.channel,
            created=ts,
        )
        return {"code": code, "expires": ts + LIFETIME}


def attribute(t, code, service, oid):
    if not code:
        return
    require(
        t.execute(
            """UPDATE live_inquiries SET order_id=?
            WHERE digest=? AND service=? AND created>? AND order_id IS NULL""",
            (oid, digest(t.cfg, "inquiry", code), service, now() - LIFETIME),
        ).rowcount
        == 1,
        "咨询号已使用、过期或服务不匹配。核实后可留空，不影响原店铺交易。",
        409,
    )


@router.get("/ops/guides")
def report(db: DB, actor: Admin):
    with db.tx(False) as t:
        details = [guide(t, key) for key in SERVICES]
        for entry in details:
            entry["shop"] = (
                t.scalar("SELECT value FROM settings WHERE key=?", "shop-link:" + entry["service"]) or ""
            )
        return {
            "hosts": hosts(),
            "guides": details,
            "metrics": t.all(
                """SELECT q.service,q.channel,COUNT(*) AS consultations,
                COUNT(CASE WHEN o.source='external' AND o.status='paid' AND o.refunded IS NULL
                    THEN 1 END) AS paid
                FROM live_inquiries q LEFT JOIN orders o ON q.order_id=o.id
                WHERE q.created>? GROUP BY q.service,q.channel""",
                now() - LIFETIME,
            ),
        }


class ShopLink(Reason):
    shop: str = Field(max_length=360)
    verified: StrictBool


@router.post("/ops/guides/{key}")
def configure(key: str, body: ShopLink, db: DB, actor: Admin):
    require(key in SERVICES)
    check(body.verified, "请先核对店铺、商品与服务")
    link = public_link(body.shop)
    with db.tx() as t:
        t.execute(
            """INSERT INTO settings(key,value) VALUES (?,?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            ("shop-link:" + key, link),
        )
        t.audit(key, actor.id, "更新售前商品入口" if link else "下线售前商品入口", body.reason)
        return {"ok": True}


def page(key: str, db: DB):
    require(key in SERVICES)
    service = CATALOG[key]
    title = html.escape(service["name"] + "办理清单 · 页舟")
    desc = html.escape(service["description"])
    url = html.escape(db.cfg.origin + "/yezhou/guide/" + key + "/")
    document = (ROOT / "dist-live/index.html").read_text()
    document = re.sub(
        r"<title>.*?</title>", f'<title>{title}</title><link rel="canonical" href="{url}">', document
    )
    document = re.sub(
        r'<meta\s+name="description"\s+content="[^"]*"\s*/?>',
        f'<meta name="description" content="{desc}"><meta property="og:title" content="{title}"><meta property="og:description" content="{desc}"><meta property="og:url" content="{url}">',
        document,
    )
    return HTMLResponse(document)
