"""Transactional outbox, leased workers and compare-and-set completion.

Network and rendering work never executes in the business transaction. Only
request/version references enter the queue. Leases fence late workers.
"""

import json

from fastapi import HTTPException

from services import storage
from services.api.requests import open_task
from services.api.trade import eligible, issuing, stage
from services.catalog import REGISTRATION, manual_cost_steps
from services.db import now, pack, uid
from services.production.types import Job, Missing, Review, Transient
from services.references import check_input, stamp
from services.security import protect_json, reveal


def schedule(t, req, channel="", *, retry=False):
    rid, version = req["id"], req["version"]
    previous = t.one(
        """SELECT id,generation,state FROM runs WHERE request_id=? AND version=? AND channel=?
                   ORDER BY generation DESC LIMIT 1""",
        rid,
        version,
        channel,
    )
    if previous and not retry:
        return previous["id"]
    if previous and previous["state"] in ("working", "queued", "retry"):
        raise HTTPException(409, "已有执行在途")
    policy = json.loads(
        t.scalar("SELECT policy FROM inputs WHERE request_id=? AND version=?", rid, version)
    )
    generation = (previous["generation"] + 1) if previous else 1
    key = uid("EX-")
    versions = {
        "workflow": policy["workflow"],
        "template": policy["template"],
        "rule": policy.get("rule", {}).get("id", policy["rules"]),
        "model": policy.get("model", "disabled"),
        "tool": policy.get("collation", "local-1"),
    }
    if "reference" in policy:
        versions["reference"] = policy["reference"]["version"]
    if channel:
        rule = t.scalar("SELECT rule FROM markets WHERE request_id=? AND channel=?", rid, channel)
        versions["rule"] = json.loads(rule)["version"]
        versions["tool"] = "app-pack-2" if "reference" in policy else "app-pack-1"
        t.execute(
            """UPDATE results SET status='superseded'
               WHERE request_id=? AND channel=? AND status='candidate'""",
            (rid, channel),
        )
    t.insert(
        "runs",
        id=key,
        request_id=rid,
        version=version,
        channel=channel,
        generation=generation,
        state="queued",
        available=now(),
        created=now(),
        versions=pack(versions),
    )
    if channel:
        t.execute(
            "UPDATE markets SET state='queued',generation=? WHERE request_id=? AND channel=?",
            (generation, rid, channel),
        )
    t.execute("UPDATE requests SET state='processing',notice=NULL WHERE id=?", (rid,))
    if req["stage"] == "received":
        stage(t, rid, "processing")
    t.audit(rid, "workflow", "安排生产", trace=key)
    return key


def receive(t, e):
    rid = e["ref"]
    if e["kind"] == "produce":
        req = t.one("SELECT * FROM requests WHERE id=?", rid)
        if req and req["version"] == e["version"] and req["state"] == "queued" and req["authority"]:
            channels = t.all("SELECT channel FROM markets WHERE request_id=?", rid)
            for c in channels or [{"channel": ""}]:
                schedule(t, req, c["channel"])
    elif e["kind"] == "notice":
        allowed = t.scalar(
            """SELECT c.allowed FROM consents c JOIN requests r ON c.account=r.owner
                          WHERE r.id=? AND c.purpose='transaction'""",
            rid,
        )
        if allowed == 0:
            return
        # A local transactional inbox. Marketing cannot add copy here.
        t.execute(
            """INSERT INTO messages(id,dedup,ref,kind,status,created,receipt)
                  VALUES (?,?,?,?,'confirmed',?,?) ON CONFLICT(dedup) DO NOTHING""",
            (uid(), e["dedup"], rid, e["channel"], now(), "local-" + e["id"]),
        )
    elif e["kind"] == "dispatch":
        row = t.one(
            """SELECT d.state,d.recipient,r.state AS entitlement,r.expires,p.dispatch,o.buyer,
                          p.issue,p.mode,p.valid_until,p.allowlist
                   FROM dispatches d JOIN rights r ON r.id=d.right_id JOIN orders o ON o.id=r.order_id
                   JOIN packages p ON p.id=o.service WHERE d.right_id=?""",
            rid,
        )
        if row and row["state"] == "pending" and row["entitlement"] == "available":
            if (
                not row["dispatch"]
                or not issuing(row)
                or row["expires"] <= now()
                or row["buyer"] != row["recipient"]
                or not eligible(t, row, row["recipient"])
            ):
                t.ticket(rid, "发码权限失效", "finance")
                t.execute(
                    "UPDATE dispatches SET state='blocked',ciphertext=NULL,updated=? WHERE right_id=?",
                    (now(), rid),
                )
            else:
                # The synthetic inbox is the only allowed destination.
                t.execute(
                    "UPDATE dispatches SET state='confirmed',receipt=?,updated=? WHERE right_id=?",
                    ("demo-" + rid, now(), rid),
                )
    elif e["kind"] in ("claimed", "collected"):
        req = t.one(
            "SELECT r.service,r.right_id,o.attribution FROM requests r JOIN rights e ON e.id=r.right_id JOIN orders o ON o.id=e.order_id WHERE r.id=?",
            rid,
        )
        if req:
            campaign = t.scalar(
                "SELECT campaign FROM funnel WHERE visitor=? AND action='shop' AND service=?",
                req["attribution"],
                req["service"],
            )
            t.execute(
                """INSERT INTO funnel(id,visitor,campaign,service,action,right_id,at)
                       VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                (
                    uid(),
                    req["right_id"],
                    campaign or "unknown",
                    req["service"],
                    e["kind"],
                    req["right_id"],
                    now(),
                ),
            )


def dispatch(db, limit=60):
    with db.tx(False) as t:
        keys = t.all(
            "SELECT id FROM events WHERE status='pending' AND available<=? ORDER BY created,id LIMIT ?",
            now(),
            limit,
        )
    count = 0
    for key in keys:
        try:
            with db.tx() as t:
                event = t.one(
                    "SELECT * FROM events WHERE id=? AND status='pending' AND available<=?",
                    key["id"],
                    now(),
                )
                if not event:
                    continue
                receive(t, event)
                t.execute(
                    "UPDATE events SET status='sent',sent=?,tries=tries+1,error=NULL WHERE id=?",
                    (now(), event["id"]),
                )
                count += 1
        except Exception as exc:  # noqa: BLE001 - outbox failures must be durably accounted for
            with db.tx() as t:
                e = t.one("SELECT * FROM events WHERE id=? AND status='pending'", key["id"])
                if not e:
                    continue
                t.audit(e["ref"], "workflow", "投递异常", type(exc).__name__, e["id"])
                fail = e["tries"] >= 2
                t.execute(
                    "UPDATE events SET tries=tries+1,available=?,status=?,error=? WHERE id=?",
                    (
                        now() + 1000 * (e["tries"] + 1),
                        "failed" if fail else "pending",
                        "本地投递失败",
                        e["id"],
                    ),
                )
                if fail:
                    t.ticket(e["ref"], "投递失败 " + e["kind"], "admin")
    return count


def interrupt(t, run, reason):
    """Fence a lost process and bill at most the time its lease was valid."""
    active = t.one(
        "SELECT lease FROM runs WHERE id=? AND state='working' AND attempts=?",
        run["id"],
        run["attempts"],
    )
    if not active:
        return False
    if run["attempts"] >= 3:
        failure(t, run, "执行中断超过重试上限")
        return False
    cutoff = min(active["lease"] or now(), now())
    t.execute(
        """UPDATE attempts SET status='interrupted',finished=CASE WHEN started>? THEN started ELSE ? END,error=?
             WHERE run_id=? AND attempt=?""",
        (cutoff, cutoff, reason, run["id"], run["attempts"]),
    )
    t.execute(
        "UPDATE runs SET state='retry',token=NULL,lease=NULL,available=? WHERE id=?", (now(), run["id"])
    )
    t.audit(run["request_id"], "workflow", "中断后重新排队", reason, run["id"])
    return True


def acquire(db, *, service=None):
    with db.tx() as t:
        row = t.one(
            """SELECT x.*,r.service,r.state AS business FROM runs x JOIN requests r ON x.request_id=r.id
                  WHERE ((x.state IN ('queued','retry') AND x.available<=?) OR (x.state='working' AND x.lease<=?))
                  AND r.authority=1 AND r.version=x.version AND r.state IN ('processing','exception')
                  AND (?='' OR r.service=?) ORDER BY x.available,x.created,x.id LIMIT 1""",
            now(),
            now(),
            service or "",
            service or "",
        )
        if not row:
            return None
        if row["state"] == "working" and not interrupt(t, row, "租约到期"):
            return None
        row["attempts"] += 1
        row["token"] = uid()
        row["started"] = now()
        t.execute(
            """UPDATE runs SET state='working',started=COALESCE(started,?),attempts=?,
                  lease=?,token=? WHERE id=?""",
            (
                row["started"],
                row["attempts"],
                now() + db.cfg.lease_seconds * 1000,
                row["token"],
                row["id"],
            ),
        )
        t.insert(
            "attempts",
            run_id=row["id"],
            attempt=row["attempts"],
            started=row["started"],
            status="working",
        )
        return row


def check_budget(policy, steps, cost, elapsed):
    if (
        steps > policy["max_steps"]
        or cost > policy["max_cost"]
        or elapsed >= policy["max_seconds"] * 1000
    ):
        raise Review("超过费用、步骤或时长上限")


def consumed(t, rid):
    totals = t.one(
        """SELECT COALESCE(SUM(steps),0) AS steps,COALESCE(SUM(cost),0) AS cost,
                  (SELECT COALESCE(SUM(a.finished-a.started),0) FROM attempts a JOIN runs x ON a.run_id=x.id
                    WHERE x.request_id=? AND a.finished IS NOT NULL AND a.finished>=a.started) AS elapsed
                  FROM runs WHERE request_id=?""",
        rid,
        rid,
    )
    # PostgreSQL SUM(bigint) returns numeric. Budgets are integral ms, cents and steps.
    return {key: int(value) for key, value in totals.items()}


def gate(policy):
    # No network client or provider credentials exist in the demo. A synthetic
    # refusal exercises the same terminal state as an unavailable provider.
    selection = policy.get("model", "disabled")
    if selection == "local-refusal":
        raise Review("模型拒绝处理，需人工核对，不自动切换供应商")
    if selection != "disabled":
        raise Review("已禁用数据发送，未获模型授权")


def load(db, run):
    rid = run["request_id"]
    with db.tx(False) as t:
        item = t.one("SELECT * FROM inputs WHERE request_id=? AND version=?", rid, run["version"])
        policy = json.loads(item["policy"])
        gate(policy)
        used = consumed(t, rid)
        fields = json.loads(reveal(db.cfg, rid, item["fields"]))
        if run["service"] == "manual":
            planned = manual_cost_steps(fields)
        elif run["service"] == "acceptance":
            planned = len(fields["chapters"]) + 3
        else:
            planned = {"software": 5, "works": 5, "app": 6, "pilot": 7}[run["service"]]
        check_budget(policy, used["steps"] + planned, used["cost"], used["elapsed"])
        if policy.get("rule", {}).get("valid_until", now() + 10000) <= now():
            raise Review("在途单规则已到期")
        manifest = json.loads(item["manifest"])
        check_input(item, fields, manifest, policy)
        files = {k: storage.get(t, rid, v["id"], "original") for k, v in manifest.items()}
        rule = t.scalar("SELECT rule FROM markets WHERE request_id=? AND channel=?", rid, run["channel"])
        return Job(
            rid,
            run["service"],
            run["version"],
            fields,
            policy,
            files,
            {k: v["name"] for k, v in manifest.items()},
            db.cfg.site,
            run["channel"],
            json.loads(rule) if rule else {},
        )


def build(job):
    if job.service == "manual":
        from services.production.manual import produce
    elif job.service in REGISTRATION:
        from services.production.registration import produce
    elif job.service == "app":
        from services.production.market import produce
    elif job.service == "acceptance":
        from services.production.acceptance import produce
    elif job.service == "pilot":
        from services.production.pilot import produce
    else:
        raise Review("未配置该生产流程")
    reference = stamp(job.service, job.policy)
    product = produce(job)
    if reference:
        product.evidence["reference"] = reference
    return product


def current(t, run):
    return t.one(
        """SELECT r.* FROM requests r JOIN runs x ON x.request_id=r.id AND r.version=x.version
                 JOIN rights e ON r.right_id=e.id WHERE x.id=? AND x.token=? AND x.state='working'
                 AND r.authority=1 AND r.state IN ('processing','exception') AND e.state='bound' AND x.lease>?""",
        run["id"],
        run["token"],
        now(),
    )


def finish_attempt(t, run, state, error=None):
    t.execute(
        "UPDATE attempts SET status=?,finished=?,error=? WHERE run_id=? AND attempt=?",
        (state, now(), error, run["id"], run["attempts"]),
    )
    t.execute(
        "UPDATE runs SET state=?,token=NULL,error=?,finished=?,available=? WHERE id=?",
        (state, error, now(), now() + run["attempts"] * 1000, run["id"]),
    )


def failure(t, run, message):
    rid = run["request_id"]
    finish_attempt(t, run, "failed", message)
    t.execute("UPDATE requests SET state='exception' WHERE id=?", (rid,))
    t.execute(
        "UPDATE markets SET state='failed' WHERE request_id=? AND channel=?", (rid, run["channel"])
    )
    t.ticket(
        rid,
        message + (" / " + run["channel"] if run["channel"] else ""),
        "pilot" if run["service"] == "pilot" else "reviewer",
    )
    t.audit(rid, "worker", "转人工", message, run["id"])


def finish(t, run, job, product):
    req = current(t, run)
    if not req:
        return False
    rid = job.rid
    used = consumed(t, rid)
    check_budget(
        job.policy,
        used["steps"] + product.steps,
        used["cost"] + product.cost,
        used["elapsed"] + max(0, now() - run["started"]),
    )
    evidence = product.evidence
    evidence["artifacts"] = []
    for file in product.internal:
        blob = storage.put(
            t, rid, "pilot" if job.service == "pilot" else "staging", file.kind, file.name, file.data
        )
        evidence["artifacts"].append({"file": blob, "name": file.name})
    if job.service == "acceptance":
        from services.production.acceptance import index

        index(t, job, evidence)
    t.execute(
        "UPDATE results SET status='superseded' WHERE request_id=? AND channel=? AND status='candidate'",
        (rid, job.channel),
    )
    for file in product.outputs:
        blob = storage.put(
            t, rid, "pilot" if job.service == "pilot" else "staging", file.kind, file.name, file.data
        )
        t.insert(
            "results",
            id=uid("D-"),
            request_id=rid,
            set_id=f"{rid}/{job.version}",
            run_id=run["id"],
            blob_id=blob,
            name=file.name,
            channel=job.channel,
            kind=file.kind,
            status="candidate",
            created=now(),
        )
    finish_attempt(t, run, "succeeded")
    t.execute(
        "UPDATE runs SET evidence=?,cost=?,steps=? WHERE id=?",
        (protect_json(t.cfg, run["id"], evidence), product.cost, product.steps, run["id"]),
    )
    t.audit(rid, "worker", "生产完成", trace=run["id"])
    state = "case" if job.service in REGISTRATION else "review"
    if job.channel:
        t.execute(
            "UPDATE markets SET state='prepared' WHERE request_id=? AND channel=?", (rid, job.channel)
        )
        statuses = {m["state"] for m in t.all("SELECT state FROM markets WHERE request_id=?", rid)}
        if "failed" in statuses:
            state = "exception"
        elif "queued" in statuses:
            state = "processing"
        elif job.policy["agency"] and "prepared" in statuses:
            state = "market_review"
    t.execute("UPDATE requests SET state=? WHERE id=?", (state, rid))
    return True


def process(db, run):
    try:
        job = load(db, run)
        product = build(job)
        with db.tx() as t:
            return finish(t, run, job, product)
    except Exception as exc:  # noqa: BLE001 - safety boundary around all production adapters
        with db.tx() as t:
            req = current(t, run)
            if not req:
                return False
            t.audit(req["id"], "worker", "执行异常", type(exc).__name__, run["id"])
            if isinstance(exc, Missing) and not req["active_set"]:
                finish_attempt(t, run, "missing", str(exc))
                open_task(t, req, "file", exc.slot, 72, "worker", "材料检查未通过", resume="processing")
            elif isinstance(exc, Transient) and run["attempts"] < 3:
                finish_attempt(t, run, "retry", "临时错误，等待重试")
            else:
                reason = (
                    str(exc)
                    if isinstance(exc, Review)
                    else (
                        "文件检查失败" if isinstance(exc, HTTPException) else "生产异常，需检查执行环境"
                    )
                )
                failure(t, run, reason)
        return False


def drain(db, limit=100):
    count = 0
    for _ in range(limit):
        events = dispatch(db)
        run = acquire(db)
        if run:
            process(db, run)
            count += 1
        elif not events:
            return count
    raise RuntimeError("队列未在限制内清空")


def maintenance(db):
    with db.tx() as t:
        from services.api.commerce import reconcile
        from services.catalog import DAY

        today = (now() + 28800000) // DAY
        if t.scalar("SELECT value FROM settings WHERE key='reconcile'") != str(today):
            reconcile(t)
            t.execute(
                "INSERT INTO settings(key,value) VALUES ('reconcile',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(today),),
            )
        for task in t.all("SELECT * FROM tasks WHERE state='pending' AND due<=?", now()):
            t.execute("UPDATE tasks SET state='expired' WHERE id=?", (task["id"],))
            t.execute(
                "UPDATE requests SET state='exception',notice=? WHERE id=?",
                ("待办已过期，正在核实后续安排。", task["request_id"]),
            )
            t.ticket(task["request_id"], "本人待办超期", "support")
        for req in t.all(
            """SELECT DISTINCT r.id FROM requests r JOIN results s ON s.request_id=r.id
                           LEFT JOIN blobs b ON b.id=s.blob_id WHERE s.status='active' AND
                           (b.expires<=? OR b.deleted IS NOT NULL OR (s.kind='guide' AND s.released<=?))""",
            now(),
            now() - db.cfg.keep_days * DAY,
        ):
            t.execute(
                "UPDATE results SET status='expired' WHERE request_id=? AND status IN ('active','candidate')",
                (req["id"],),
            )
            t.execute(
                "UPDATE requests SET state='closed',active_set=NULL,closed=? WHERE id=?",
                (now(), req["id"]),
            )
            t.cancel_runs(req["id"])
            stage(t, req["id"], "expired", "已过领取期限，请联系原店铺。")
        for row in t.all("SELECT ref FROM events WHERE status='pending' AND created<?", now() - 240000):
            t.ticket(row["ref"], "事件积压", "admin")
        for row in t.all(
            """SELECT request_id FROM runs WHERE (state IN ('queued','retry') AND available<?)
                         OR (state='working' AND lease<?)""",
            now() - 240000,
            now() - 90000,
        ):
            t.ticket(row["request_id"], "生产排队或租约异常", "admin")
        for row in t.all("""SELECT r.id,i.policy FROM requests r JOIN inputs i ON i.request_id=r.id AND i.version=r.version
                           WHERE r.service IN ('works','software') AND r.state NOT IN ('released','closed')"""):
            if json.loads(row["policy"])["rule"]["valid_until"] <= now():
                t.ticket(row["id"], "在途单规则已到期")
        storage.cleanup(t)
