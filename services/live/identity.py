"""One credential per redeemed entitlement. No browser receives an OTP or a staff secret."""

import hashlib
import hmac
import json
import re
import secrets
import sys
from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Literal

import pyotp
from fastapi import APIRouter, Request
from pydantic import Field, SecretStr, StrictBool

from services.api.auth import DB, Admin
from services.catalog import DAY
from services.db import now, uid
from services.security import (
    Body,
    Reason,
    check,
    digest,
    protect,
    protect_json,
    require,
    reveal,
    throttle,
)

router = APIRouter()
_slots = BoundedSemaphore(2)
INVALID = "凭据无效或已过期，请重新核对。"


@contextmanager
def limited():
    require(_slots.acquire(blocking=False), "正在处理其他登录，请稍后再试", 429)
    try:
        yield
    finally:
        _slots.release()


def verifier(password, salt=None):
    salt = salt or secrets.token_hex(16)
    with limited():
        key = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=3, maxmem=64 * 1024 * 1024
        )
    return salt + ":" + key.hex()


def verify(password, stored):
    candidate = verifier(password, stored.split(":")[0] if stored else None)
    return stored and hmac.compare_digest(stored, candidate)


def password_of(body):
    password = body.password.get_secret_value()
    check(
        10 <= len(password) <= 128 and password == password.strip() and len(set(password)) >= 5,
        "密码请用 10 到 128 位字符，避免重复字符或首尾空格",
    )
    return password


def rate_limit(db, request, subject):
    remote = request.client.host if request.client else "local"
    throttle(db, "login-ip:" + digest(db.cfg, "remote", remote), 30)
    throttle(db, "login-credential:" + digest(db.cfg, "identity", subject), 8, 300)


def issue(t, account, role, epoch, expires=None):
    token = secrets.token_urlsafe(36)
    limit = now() + (3600000 if role == "admin" else 8 * 3600000)
    t.execute("DELETE FROM sessions WHERE account=? AND expires<=?", (account, now()))
    t.insert(
        "sessions",
        digest=digest(t.cfg, "session", token),
        account=account,
        epoch=epoch,
        expires=min(limit, expires or limit),
        verified=now(),
    )
    t.audit(account, account, "运营双因素登录" if role == "admin" else "本人登录")
    return {"token": token, "role": role, "account": account}


class CustomerLogin(Body):
    code: str = Field(pattern=r"^YZ-[a-zA-Z0-9_-]{32}$")
    password: SecretStr
    action: Literal["activate", "login"]


def entitlement(t, key):
    return t.one(
        """SELECT e.id,e.state,e.owner,e.expires,o.service,a.epoch,a.enabled,c.verifier
          FROM rights e JOIN orders o ON e.order_id=o.id
          LEFT JOIN accounts a ON e.owner=a.id LEFT JOIN live_credentials c ON a.id=c.account
          WHERE e.digest=? AND e.state IN ('bound','available') AND o.refunded IS NULL
          AND o.status IN ('paid','internal') AND (e.owner IS NOT NULL OR e.expires>?)""",
        key,
        now(),
    )


@router.post("/auth/customer")
def customer(body: CustomerLogin, request: Request, db: DB):
    password = password_of(body)
    key = digest(db.cfg, "claim", body.code)
    rate_limit(db, request, key)
    with db.tx(False) as t:
        record = entitlement(t, key)
    require(record, INVALID, 401)
    activate = body.action == "activate"
    if activate:
        require(not record["owner"], "服务码已核销，请选择查询进度并使用原查询密码。", 409)
        encoded = verifier(password)
    else:
        require(record["enabled"] and verify(password, record["verifier"]), INVALID, 401)
    with db.tx() as t:
        row = entitlement(t, key)
        require(row and row == record, INVALID, 401)
        if activate:
            account = uid("C-")
            rid = uid("SR-")
            ts = now()
            t.insert("accounts", id=account, role="customer")
            t.insert("live_credentials", account=account, verifier=encoded, created=ts)
            require(
                t.execute(
                    """UPDATE rights SET owner=?,state='bound'
                     WHERE id=? AND state='available' AND owner IS NULL""",
                    (account, row["id"]),
                ).rowcount,
                "服务码已使用",
                409,
            )
            fields = {"source": "上传截图", "stepOrder": ["1"]} if row["service"] == "manual" else {}
            t.insert(
                "requests",
                id=rid,
                right_id=row["id"],
                owner=account,
                service=row["service"],
                stage="draft",
                state="draft",
                fields=protect_json(db.cfg, rid, fields),
                created=ts,
                updated=ts,
                due=ts + 7 * DAY,
            )
            t.audit(rid, account, "核销并绑定服务码")
            t.event("claimed", rid)
        else:
            account = row["owner"]
            rid = t.scalar("SELECT id FROM requests WHERE right_id=? AND owner=?", row["id"], account)
            require(rid, INVALID, 401)
        return {**issue(t, account, "customer", row["epoch"] or 1), "request": rid}


class AuthorizeReset(Reason):
    child: str = Field(pattern=r"^[A-Za-z0-9_-]{3,64}$")
    verified: StrictBool


def recoverable(t, right):
    return t.one(
        """SELECT e.owner,e.digest,a.epoch,c.verifier,r.id,o.child
        FROM rights e JOIN orders o ON o.id=e.order_id
        JOIN accounts a ON a.id=e.owner JOIN live_credentials c ON c.account=a.id
        JOIN requests r ON r.right_id=e.id AND r.owner=a.id
        WHERE e.id=? AND e.state='bound' AND e.digest IS NOT NULL
        AND o.status IN ('internal','paid') AND o.refunded IS NULL
        AND a.role='customer' AND a.enabled=1 AND r.state!='closed' AND r.authority=1""",
        right,
    )


@router.post("/ops/rights/{right}/reset")
def authorize_reset(right: str, body: AuthorizeReset, db: DB, actor: Admin):
    check(body.verified, "请先通过原订单确认购买人身份")
    throttle(db, "reset-approval:" + actor.id, 10, 300)
    with db.tx() as t:
        row = recoverable(t, right)
        require(row and row["child"] == body.child, "请核对原订单或确认该需求仍可办理", 409)
        # The supplementary code alone cannot log in or redeem an order.
        value = "YR-" + secrets.token_urlsafe(24)
        expires = now() + 15 * 60000
        t.execute(
            """INSERT INTO live_resets(right_id,digest,expires) VALUES (?,?,?)
            ON CONFLICT(right_id) DO UPDATE SET digest=excluded.digest,expires=excluded.expires""",
            (right, digest(db.cfg, "reset", value), expires),
        )
        t.audit(row["id"], actor.id, "经原订单核验签发限时重置码", body.reason)
        return {"code": value, "expires": expires}


class ResetPassword(Body):
    code: str = Field(pattern=r"^YZ-[a-zA-Z0-9_-]{32}$")
    reset: str = Field(pattern=r"^YR-[a-zA-Z0-9_-]{32}$")
    password: SecretStr


def reset_target(t, claim, token):
    right = t.scalar(
        """SELECT r.right_id FROM live_resets r JOIN rights e ON e.id=r.right_id
        WHERE r.digest=? AND r.expires>? AND e.digest=?""",
        token,
        now(),
        claim,
    )
    row = recoverable(t, right) if right else None
    require(row, "服务码或重置码不正确，或已失效。请联系原店铺核实。", 401)
    return right, row


@router.post("/auth/customer/reset")
def reset_password(body: ResetPassword, request: Request, db: DB):
    password = password_of(body)
    claim = digest(db.cfg, "claim", body.code)
    token = digest(db.cfg, "reset", body.reset)
    rate_limit(db, request, "reset:" + claim)
    with db.tx(False) as t:
        right, row = reset_target(t, claim, token)
    check(not verify(password, row["verifier"]), "请设置与原查询密码不同的新密码")
    encoded = verifier(password)
    with db.tx() as t:
        require(reset_target(t, claim, token) == (right, row), INVALID, 401)
        t.execute("DELETE FROM live_resets WHERE right_id=?", (right,))
        account = row["owner"]
        t.execute("UPDATE live_credentials SET verifier=? WHERE account=?", (encoded, account))
        t.execute("UPDATE accounts SET epoch=epoch+1 WHERE id=?", (account,))
        t.execute("DELETE FROM sessions WHERE account=?", (account,))
        t.audit(row["id"], account, "重置本单查询密码并撤销旧会话")
        return {**issue(t, account, "customer", row["epoch"] + 1), "request": row["id"]}


class StaffLogin(Body):
    account: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,31}$")
    password: SecretStr
    factor: str = Field(pattern=r"^[0-9]{6}$")


@router.post("/ops/auth/login")
def staff(body: StaffLogin, request: Request, db: DB):
    password = password_of(body)
    rate_limit(db, request, body.account)
    with db.tx(False) as t:
        row = t.one(
            """SELECT a.epoch,a.factor,c.* FROM accounts a JOIN live_credentials c
                       ON a.id=c.account WHERE a.id=? AND a.role='admin' AND a.enabled=1
                       AND (c.expires IS NULL OR c.expires>?)""",
            body.account,
            now(),
        )
    require(verify(password, row and row["verifier"]), INVALID, 401)
    totp = pyotp.TOTP(reveal(db.cfg, body.account, row["factor"]))
    step = now() // 30000
    match = next(
        (s for s in [step, step - 1, step + 1] if hmac.compare_digest(totp.at(s * 30), body.factor)),
        None,
    )
    require(match is not None, INVALID, 401)
    with db.tx() as t:
        require(
            t.execute(
                """UPDATE live_credentials SET last_step=?
            WHERE account=? AND last_step<? AND verifier=? AND (expires IS NULL OR expires>?)
            AND EXISTS(SELECT 1 FROM accounts WHERE id=? AND enabled=1 AND epoch=?)""",
                (match, body.account, match, row["verifier"], now(), body.account, row["epoch"]),
            ).rowcount,
            "动态口令已使用或登录已失效，请使用下一组口令。",
            401,
        )
        return issue(t, body.account, "admin", row["epoch"], row["expires"])


class ChangePassword(Body):
    password: SecretStr
    current: SecretStr


@router.post("/ops/auth/password")
def change(body: ChangePassword, db: DB, actor: Admin):
    throttle(db, "change:" + actor.id, 6, 300)
    with db.tx(False) as t:
        old = t.scalar("SELECT verifier FROM live_credentials WHERE account=?", actor.id)
    require(verify(body.current.get_secret_value(), old), "原密码错误", 403)
    encoded = verifier(password_of(body))
    with db.tx() as t:
        t.execute("UPDATE live_credentials SET verifier=? WHERE account=?", (encoded, actor.id))
        t.execute("UPDATE accounts SET epoch=epoch+1 WHERE id=?", (actor.id,))
        t.execute("DELETE FROM sessions WHERE account=?", (actor.id,))
        t.audit(actor.id, actor.id, "更新登录密码并撤销全部会话")
    return {"ok": True}


def provision(db, temporary=False):
    # The console accepts an encrypted SSH stream, never credentials on argv.
    data = json.loads(sys.stdin.buffer.read(2048))
    account = data["account"]
    if not re.fullmatch(r"[a-z][a-z0-9_-]{2,31}", account) or not re.fullmatch(
        r"[A-Z2-7]{32}", data["factor"]
    ):
        raise ValueError("账号或密钥格式无效")
    if not 16 <= len(data["password"]) <= 128 or len(set(data["password"])) < 8:
        raise ValueError("密码强度不足")
    encoded = verifier(data["password"])
    with db.tx() as t:
        if t.one("SELECT id FROM accounts WHERE id=?", account):
            raise ValueError("此账号已存在")
        t.insert("accounts", id=account, role="admin", factor=protect(db.cfg, account, data["factor"]))
        t.insert(
            "live_credentials",
            account=account,
            verifier=encoded,
            created=now(),
            expires=now() + 8 * 3600000 if temporary else None,
        )
        t.audit(account, "console", "开通限时验收权限" if temporary else "开通运营账号")


def revoke_temporary(db):
    with db.tx() as t:
        for row in t.all("""SELECT c.account FROM live_credentials c JOIN accounts a ON c.account=a.id
                         WHERE a.role='admin' AND c.expires IS NOT NULL AND a.enabled=1"""):
            account = row["account"]
            t.execute("UPDATE accounts SET enabled=0,epoch=epoch+1,factor=NULL WHERE id=?", (account,))
            t.execute(
                "UPDATE live_credentials SET verifier='',expires=? WHERE account=?", (now(), account)
            )
            t.execute("DELETE FROM sessions WHERE account=?", (account,))
            t.audit(account, "console", "回收限时权限")
