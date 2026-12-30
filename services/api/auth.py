import hmac
import secrets
from dataclasses import dataclass
from typing import Annotated

import pyotp
from fastapi import APIRouter, Depends, Header, Request
from pydantic import Field

from services.db import Database, now, uid
from services.security import Body, Reason, digest, require, reveal, throttle

router = APIRouter()


def database(request: Request):
    # Dependency cache is request-local. Never store an identity on the shared
    # database used by the scheduler or another HTTP session.
    if not hasattr(request.state, "db"):
        request.state.db = Database(request.app.state.db.cfg)
    return request.state.db


DB = Annotated[Database, Depends(database)]


@dataclass(frozen=True)
class Principal:
    id: str
    role: str
    token: str
    verified: int


def authenticated(db: DB, authorization: Annotated[str | None, Header()] = None):
    require(authorization and authorization.startswith("Bearer "), "请先登录", 401)
    token = digest(db.cfg, "session", authorization[7:])
    with db.tx(False) as t:
        row = t.one(
            """SELECT a.id,a.role,s.verified FROM accounts a JOIN sessions s ON a.id=s.account
                     WHERE s.digest=? AND a.epoch=s.epoch AND a.enabled=1 AND s.expires>?""",
            token,
            now(),
        )
        require(row, "登录已失效，请重新登录", 401)
        db.actor = Principal(**row, token=token)
        return db.actor


def permit(*roles):
    def verify(actor: Annotated[Principal, Depends(authenticated)]):
        require(actor.role in roles, "当前账号没有该操作权限", 403)
        if actor.role != "customer":
            require(actor.verified + 3600000 > now(), "请重新完成运营二次验证", 401)
        return actor

    return Depends(verify)


Customer = Annotated[Principal, permit("customer")]
Admin = Annotated[Principal, permit("admin")]
Finance = Annotated[Principal, permit("finance", "admin")]
Reviewer = Annotated[Principal, permit("reviewer", "admin")]
Support = Annotated[Principal, permit("support", "reviewer", "admin")]
Marketing = Annotated[Principal, permit("marketing", "admin")]
Operator = Annotated[Principal, permit("finance", "reviewer", "support", "admin")]
Pilot = Annotated[Principal, permit("pilot", "admin")]


class Start(Body):
    account: str = Field(min_length=1, max_length=32)


class Login(Body):
    challenge: str = Field(min_length=1, max_length=64)
    otp: str = Field(pattern=r"^[0-9]{6}$")
    factor: str = Field(default="", pattern=r"^([0-9]{6})?$")


def begin(body, request, db, staff):
    throttle(
        db,
        f"otp:{request.client.host if request.client else 'local'}:"
        + digest(db.cfg, "login", body.account),
        12,
    )
    with db.tx() as t:
        account = t.one("SELECT * FROM accounts WHERE id=? AND enabled=1", body.account)
        require(account and (account["role"] != "customer") == staff, "账号或入口不正确", 403)
        otp = f"{secrets.randbelow(1000000):06d}"
        challenge = uid()
        t.execute("DELETE FROM challenges WHERE account=? OR expires<=?", (body.account, now()))
        t.insert(
            "challenges",
            id=challenge,
            account=body.account,
            digest=digest(db.cfg, challenge, otp),
            expires=now() + 180000,
        )
        response = {"challenge": challenge}
        # Available only in the local synthetic identity provider, never a real SMS.
        if db.cfg.demo:
            response["demoOtp"] = otp
            if staff:
                response["demoFactor"] = pyotp.TOTP(
                    reveal(db.cfg, body.account, account["factor"])
                ).now()
        return response


def login(body, db, staff):
    with db.tx() as t:
        account = t.one(
            """SELECT a.*,c.digest,c.attempts FROM challenges c
                     JOIN accounts a ON a.id=c.account
                     WHERE c.id=? AND a.enabled=1 AND c.expires>? AND c.attempts<5""",
            body.challenge,
            now(),
        )
        require(account and (account["role"] != "customer") == staff, "验证码失效，请重新获取", 401)
        t.execute("UPDATE challenges SET attempts=attempts+1 WHERE id=?", (body.challenge,))
        valid = hmac.compare_digest(account["digest"], digest(db.cfg, body.challenge, body.otp))
        if staff:
            valid = valid and pyotp.TOTP(reveal(db.cfg, account["id"], account["factor"])).verify(
                body.factor, valid_window=1
            )
        if valid:
            token = secrets.token_urlsafe(32)
            t.execute("DELETE FROM challenges WHERE id=?", (body.challenge,))
            t.insert(
                "sessions",
                digest=digest(db.cfg, "session", token),
                account=account["id"],
                epoch=account["epoch"],
                expires=now() + (1 if staff else 24) * 3600000,
                verified=now(),
            )
            t.audit(account["id"], account["id"], "运营验证登录" if staff else "客户登录")
            return {"token": token, "account": account["id"], "role": account["role"]}
    require(False, "验证码或动态口令错误，请核对后重试", 401)


@router.post("/auth/start")
def customer_start(body: Start, request: Request, db: DB):
    return begin(body, request, db, False)


@router.post("/ops/auth/start")
def ops_start(body: Start, request: Request, db: DB):
    return begin(body, request, db, True)


@router.post("/auth/login")
def customer_login(body: Login, db: DB):
    return login(body, db, False)


@router.post("/ops/auth/login")
def ops_login(body: Login, db: DB):
    return login(body, db, True)


@router.post("/auth/logout")
def logout(actor: Annotated[Principal, Depends(authenticated)], db: DB):
    with db.tx() as t:
        t.execute("DELETE FROM sessions WHERE digest=?", (actor.token,))
    return {"ok": True}


@router.get("/ops/accounts")
def accounts(db: DB, actor: Admin):
    with db.tx(False) as t:
        return t.all("SELECT id,role,enabled FROM accounts ORDER BY id")


class Permission(Reason):
    enabled: bool


@router.post("/ops/accounts/{account}")
def revoke(account: str, body: Permission, actor: Admin, db: DB):
    require(account != actor.id, "请使用其他管理员处理本人权限", 409)
    with db.tx() as t:
        require(
            t.execute(
                "UPDATE accounts SET enabled=?,epoch=epoch+1 WHERE id=?", (int(body.enabled), account)
            ).rowcount
        )
        t.execute("DELETE FROM sessions WHERE account=?", (account,))
        t.execute("DELETE FROM challenges WHERE account=?", (account,))
        t.audit(account, actor.id, "启用账号" if body.enabled else "撤销权限", body.reason)
    return {"ok": True}
