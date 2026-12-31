"""Versioned reference material. Workers never fetch website content or send order data."""

import io
import json
from copy import deepcopy
from zipfile import BadZipFile, ZipFile

from cryptography.exceptions import InvalidTag
from fastapi import HTTPException

from services import storage
from services.catalog import FILING_COLLATIONS, REGISTRATION
from services.config import ROOT
from services.db import pack, sha
from services.production.types import Review
from services.security import require, reveal

BOOK = json.loads((ROOT / "packages/contracts/document-sources.json").read_text("utf8"))
EDITIONS = json.loads((ROOT / "packages/contracts/document-editions.json").read_text("utf8"))
TOPICS = json.loads((ROOT / "packages/contracts/document-topics.json").read_text("utf8"))


def requires_filing(verified_reference):
    """Only pre-catalogue orders and the first edition predate the filing packet."""
    # Call after stamp(): new editions still require explicit per-service approval.
    return verified_reference is not None and verified_reference["version"] != "cn-20261231.1"


def snapshot(service, markets=()):
    if service == "pilot":
        return None
    sources = {}
    markets = tuple(f"{m}演练" if m in ("小米", "华为") else m for m in markets)
    for key in BOOK["profiles"][service]:
        if service == "app":
            if key in ("mi-create", "mi-review", "app-case") and "小米演练" not in markets:
                continue
            if key == "hw-apk" and "华为演练" not in markets:
                continue
        sources[key] = deepcopy(BOOK["sources"][key])
    body = {
        "version": BOOK["version"],
        "service": service,
        "checked": BOOK["checked"],
        "sources": sources,
    }
    return {**body, "digest": sha(pack(body).encode())}


def stamp(service, policy):
    if "reference" not in policy:
        if policy.get("collation") in FILING_COLLATIONS:
            raise Review("新版登记核对稿缺少文档依据")
        return None  # Legacy orders were submitted before the first catalogue.
    ref = policy["reference"]
    if not isinstance(ref, dict):
        raise Review("缺少文档依据，需核实原始版本")
    body = {k: v for k, v in ref.items() if k != "digest"}
    edition = EDITIONS.get(str(ref.get("version")), {})
    profile = service
    if service == "app":
        markets = policy.get("markets")
        if not isinstance(markets, (list, tuple)) or not all(isinstance(x, str) for x in markets):
            raise Review("文档依据缺少适用市场")
        profile += ":" + "+".join(sorted(f"{m}演练" if m in ("小米", "华为") else m for m in markets))
    if (
        ref.get("service") != service
        or not isinstance(ref.get("sources"), dict)
        or not ref["sources"]
        or edition.get(profile) != ref.get("digest")
        or ref.get("digest") != sha(pack(body).encode())
    ):
        raise Review("文档依据与锁定版本不符，需人工核对")
    return {"version": ref["version"], "digest": ref["digest"], "sources": sorted(ref["sources"])}


def review_topics(service, policy):
    """Supplement the review screen only. Never rewrite an order's frozen policy."""
    try:
        verified = stamp(service, policy)
    except Review:
        return None  # A reviewer must still be able to inspect a mismatched snapshot.
    if (
        not verified
        or verified["version"] != TOPICS["edition"]
        or policy["reference"]["checked"] != TOPICS["checked"]
        or any(key not in TOPICS["items"] for key in verified["sources"])
    ):
        return None
    return {key: TOPICS["items"][key] for key in verified["sources"]}


def check_input(item, fields, manifest, policy):
    if sha(pack([fields, manifest, policy]).encode()) != item["digest"]:
        raise Review("锁定资料或文档依据已变化，请核对输入版本")


def require_packet(t, rid, item, evidence):
    message = "登记核对包与本次锁定材料不一致，请复核"
    entries = evidence.get("artifacts")
    require(
        isinstance(entries, list) and len(entries) == 1 and isinstance(entries[0], dict), message, 409
    )
    key = entries[0].get("file")
    require(
        isinstance(key, str)
        and t.one("SELECT id FROM blobs WHERE id=? AND request_id=? AND slot='collation'", key, rid),
        message,
        409,
    )
    data = storage.get(t, rid, key, "staging")
    require(sha(data) == evidence.get("packetDigest"), message, 409)
    index = {k: v for k, v in evidence.items() if k not in ("artifacts", "packetDigest")}
    digests = {k: v["digest"] for k, v in json.loads(item["manifest"]).items()}
    require(
        index.get("inputVersion") == item["version"] and index.get("digests") == digests, message, 409
    )
    with ZipFile(io.BytesIO(data)) as packet:
        require(packet.read("对照索引.json") == pack(index).encode(), message, 409)
        for record in (index["filing"], index["reviewChecklist"]):
            require(sha(packet.read(record["name"])) == record["digest"], message, 409)


def require_proof(t, req, *, channel="", candidates=None):
    """A receipt or release must match the latest run of this exact input and channel."""
    rid, version = req["id"], req["version"]
    item = t.one("SELECT * FROM inputs WHERE request_id=? AND version=?", rid, version)
    current = t.one(
        """SELECT id,state,evidence,versions FROM runs WHERE request_id=? AND version=? AND channel=?
           ORDER BY generation DESC LIMIT 1""",
        rid,
        version,
        channel,
    )
    message = "文档依据与当前执行记录不符，请重新核对"
    require(item and current and current["state"] == "succeeded" and current["evidence"], message, 409)
    if candidates:
        require(all(r["run_id"] == current["id"] for r in candidates), message, 409)
    try:
        policy = json.loads(item["policy"])
        fields = json.loads(reveal(t.cfg, rid, item["fields"]))
        require(fields == json.loads(reveal(t.cfg, rid, req["fields"])), message, 409)
        check_input(item, fields, json.loads(item["manifest"]), policy)
        expected = stamp(req["service"], policy)
        actual = json.loads(reveal(t.cfg, current["id"], current["evidence"]))
        versions = json.loads(current["versions"])
        require(isinstance(actual, dict) and isinstance(versions, dict), message, 409)
        require(
            actual.get("reference") == expected
            and versions.get("reference") == (expected and expected["version"]),
            message,
            409,
        )
        if req["service"] == "software" and policy.get("collation"):
            require(
                versions.get("tool") == policy["collation"]
                and isinstance(actual.get("collation"), dict)
                and actual["collation"].get("profile") == policy["collation"],
                message,
                409,
            )
        if req["service"] in REGISTRATION and requires_filing(expected):
            require_packet(t, rid, item, actual)
    except (Review, InvalidTag, BadZipFile, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(409, message) from exc
