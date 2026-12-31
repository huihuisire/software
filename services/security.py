import base64
import hashlib
import hmac
import re
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from services.db import now, pack


def require(predicate, message="记录不存在", status=404):
    if not predicate:
        raise HTTPException(status, message)


def check(condition, message):
    require(condition, message, 422)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Reason(Body):
    reason: str = Field(min_length=2, max_length=160)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value):
        if sensitive(value) or "\n" in value:
            raise ValueError("原因请勿包含敏感信息")
        return value


def sensitive(text):
    return re.search(
        r"(?i)(?:Y[ZR]-[A-Z0-9_-]{20,}|(?:password|passwd|api[_-]?key|token|secret|密码|密钥)\s*[=:：]\s*\S+|"
        r"BEGIN (?:RSA )?PRIVATE KEY|\b1[3-9]\d{9}\b|(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+|\b\d{17}[0-9Xx]\b)",
        text,
    )


def digest(cfg, purpose, value):
    return hmac.new(cfg.key, f"{purpose}\0{value}".encode(), hashlib.sha256).hexdigest()


def seal(cfg, purpose, data: bytes):
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(cfg.key).encrypt(nonce, data, purpose.encode())


def unseal(cfg, purpose, data: bytes):
    return AESGCM(cfg.key).decrypt(data[:12], data[12:], purpose.encode())


def protect(cfg, purpose, text):
    return base64.b64encode(seal(cfg, purpose, text.encode())).decode()


def reveal(cfg, purpose, token):
    return unseal(cfg, purpose, base64.b64decode(token)).decode()


def protect_json(cfg, purpose, data):
    return protect(cfg, purpose, pack(data))


def throttle(db, bucket, limit, seconds=60):
    # Commit failures separately from business transactions.
    ts = now()
    with db.tx() as t:
        t.execute("DELETE FROM throttles WHERE bucket=? AND expires<=?", (bucket, ts))
        t.execute(
            """INSERT INTO throttles (bucket,count,expires) VALUES (?,1,?)
                     ON CONFLICT(bucket) DO UPDATE SET count=throttles.count+1""",
            (bucket, ts + seconds * 1000),
        )
        n = t.scalar("SELECT count FROM throttles WHERE bucket=?", bucket)
    require(n <= limit, "操作过于频繁，请稍后再试", 429)
