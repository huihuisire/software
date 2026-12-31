"""Only explicit, anonymous fixed questions can contribute to local content drafts."""

from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from services.catalog import DAY
from services.db import now
from services.workflows.publications import tick

QUESTIONS = {
    "prepare": "办理前需要准备什么",
    "scope": "最终会拿到什么",
    "process": "购买后如何办理",
}


def select_topic(api, service="software", topic="prepare", **changes):
    visit = api.post("/public/visit", {"service": service}, None)
    body = {
        **visit,
        "service": service,
        "deadline": "两周内",
        "readiness": "齐全",
        "topic": topic,
        "question": QUESTIONS[topic],
        **changes,
    }
    result = api.post("/public/consult", body, None)
    assert not result["handoff"]
    return body


def group(api, service="software"):
    report = api.get("/ops/topics", "营销")
    assert (report["threshold"], report["days"]) == (3, 7)
    assert {s["service"] for s in report["services"]} == {
        "manual",
        "software",
        "works",
        "acceptance",
        "app",
    }
    assert not any(name in str(report) for name in ("account", "visitor", "v-", "fingerprint", "Q-"))
    return next(s for s in report["services"] if s["service"] == service)


def test_unique_selections_draft_once_and_never_contact_or_publish(api):
    a = select_topic(api)
    for _ in range(4):
        api.post("/public/consult", a, None)
    select_topic(api)
    select_topic(api, topic="scope")
    select_topic(api, service="manual")
    tick(api.db)
    assert not api.get("/ops/materials", "营销")
    assert [item["count"] for item in group(api)["items"]] == [2, 1, 0]
    select_topic(api)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: tick(api.db), range(3)))
    docs = api.get("/ops/materials", "营销")
    assert len(docs) == 3 and {d["kind"] for d in docs} == {"指南", "图文文案", "短视频脚本"}
    assert all(
        d["status"] == "generated" and not d["approved_by"] and d["interest_count"] == 3 for d in docs
    )
    assert all(
        d["service"] == "software" and d["topic"] == "prepare" and a["visitor"] not in str(d)
        for d in docs
    )
    assert not api.get("/public/guides", None) and not api.get("/ops/publications", "营销")
    assert not api.get("/me/promotions") and not api.get("/me/inbox")
    assert group(api)["items"][0]["available"] == 3
    assert not api.get("/ops/materials?service=manual&topic=prepare", "营销")
    assert len(api.get("/ops/materials?service=software&topic=prepare", "营销")) == 3
    with api.db.tx(False) as t:
        assert a["visitor"] not in str(t.all("SELECT * FROM topic_choices"))
        assert t.scalar("SELECT COUNT(*) FROM audit WHERE action='匿名咨询自动拟稿'") == 3
        assert t.scalar("SELECT COUNT(*) FROM consents") == 0


def test_only_explicit_choices_from_this_service_count(api):
    signal = select_topic(api, topic="process")
    free = {**signal, "topic": None, "question": "如何准备春夏版本的素材"}
    api.post("/public/consult", free, None)
    api.post("/public/consult", {**free, "topic": "prepare"}, None, 422)
    api.post("/public/consult", {**signal, "service": "works"}, None, 422)
    api.post("/public/consult", {**signal, "visitor": None}, None, 422)
    api.post("/public/consult", {**signal, "topic": "custom"}, None, 422)
    api.post("/public/consult", {**signal, "human": True}, None)
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM topic_choices") == 1
        assert "春夏版本" not in str(t.all("SELECT * FROM topic_choices"))
    assert [row["count"] for row in group(api)["items"]] == [0, 0, 1]
    for actor in ("甲", "客服", "复核", "财务", "试点"):
        api.get("/ops/topics", actor, 403)
        api.post("/ops/topics/software", {"enabled": False, "reason": "无权暂停"}, actor, 403)


def test_pause_resume_and_rolling_expiry(api):
    for _ in range(3):
        select_topic(api, "app", "process")
    api.post("/ops/topics/app", {"enabled": False, "reason": "本期不自动拟稿"}, "营销")
    tick(api.db)
    assert not group(api, "app")["enabled"] and not api.get("/ops/materials", "营销")
    api.post("/ops/topics/app", {"enabled": True, "reason": "恢复演练"}, "管理员")
    tick(api.db)
    assert len(api.get("/ops/materials", "营销")) == 3
    with api.db.tx() as t:
        t.execute("UPDATE topic_choices SET chosen=?", (now() - 7 * DAY,))
        t.execute("UPDATE materials SET expires=?", (now() - 1,))
    tick(api.db)
    assert group(api, "app")["items"][2]["count"] == 0
    assert all(row["status"] == "expired" for row in api.get("/ops/materials", "营销"))
    with api.db.tx(False) as t:
        assert t.scalar("SELECT COUNT(*) FROM topic_choices") == 0


def test_existing_manual_copy_and_package_stop_prevent_duplicates(api):
    for _ in range(3):
        select_topic(api, "manual", "scope")
        select_topic(api, "works")
    api.post("/ops/materials", {"service": "manual", "source": "scope", "reason": "预先备稿"}, "营销")
    with api.db.tx() as t:
        t.execute("UPDATE packages SET mode='paused' WHERE id='works'")
    tick(api.db)
    assert not group(api, "works")["active"]
    assert len(api.get("/ops/materials", "营销")) == 3
    with api.db.tx() as t:
        t.execute("UPDATE packages SET mode='internal' WHERE id='works'")
    tick(api.db)
    docs = api.get("/ops/materials", "营销")
    assert len(docs) == 6 and all(d["service"] == "works" for d in docs if d["interest_count"])


def test_invalid_topic_draft_cannot_block_other_topics(api, monkeypatch):
    from services.workflows import topics

    for _ in range(3):
        select_topic(api, "manual", "process")
        select_topic(api, "software", "scope")
    generate = topics.generate

    def faulty(service, topic):
        yield from generate(service, topic)
        if service == "manual":
            raise HTTPException(status_code=422, detail="不合规素材")

    monkeypatch.setattr(topics, "generate", faulty)
    tick(api.db)
    tick(api.db)
    docs = api.get("/ops/materials", "营销")
    assert len(docs) == 3 and all(d["service"] == "software" for d in docs)
    assert (
        len([t for t in api.get("/ops/tickets", "营销") if t["kind"] == "自动拟稿未通过内容检查"]) == 1
    )


def test_export_keeps_anonymous_statistics_internal(api):
    import json

    for _ in range(3):
        select_topic(api, "manual", "process")
    tick(api.db)
    item = api.get("/ops/materials", "营销")[0]
    path = "/ops/materials/" + item["id"]
    api.get(path + "/export", "营销", 409)
    api.post(path + "/approve", {"reason": "演练内容通过"}, "营销")
    doc = json.loads(api.get(path + "/export", "营销", binary=True))
    assert doc["material"]["approved_by"] == "营销"
    assert "interest_count" not in doc["material"] and "topic" not in doc["material"]
    assert not api.get("/public/guides", None)


def test_partial_generator_rolls_no_content_forward_and_alert_can_be_cleared(api, monkeypatch):
    from services.workflows import topics

    for _ in range(3):
        select_topic(api)
    generate = topics.generate
    with monkeypatch.context() as scoped:
        scoped.setattr(topics, "generate", lambda s, q: [next(generate(s, q))])
        tick(api.db)
    tick(api.db)
    assert not api.get("/ops/materials", "营销")
    assert group(api)["items"][0]["blocked"]
    alert = api.get("/ops/tickets", "营销")[0]
    api.post("/ops/tickets/" + alert["id"] + "/resolve", {"reason": "已恢复完整模板"}, "营销")
    tick(api.db)
    assert len(api.get("/ops/materials", "营销")) == 3
    assert not group(api)["items"][0]["blocked"]


def test_migration_preserves_approved_material_and_recognizes_existing_topic(tmp_path, monkeypatch):
    import shutil

    from conftest import isolated_db

    from services import db as schema
    from services.catalog import seed
    from services.config import ROOT

    legacy = tmp_path / "legacy"
    folder = legacy / "infra/migrations"
    folder.mkdir(parents=True)
    for f in (ROOT / "infra/migrations").glob("00[1-5]_*.sql"):
        shutil.copyfile(f, folder / f.name)
    with isolated_db(tmp_path / "old") as cfg:
        database = schema.Database(cfg)
        with monkeypatch.context() as patch:
            patch.setattr(schema, "ROOT", legacy)
            database.migrate()
            seed(database)
            with database.tx() as t:
                t.insert(
                    "materials",
                    id="M-legacy",
                    service="software",
                    kind="指南",
                    title="软件著作权登记，最终会拿到什么？",
                    body="旧版文案",
                    basis="旧套餐",
                    template="demo-copy-1",
                    status="approved",
                    expires=now() + DAY,
                    created=now(),
                    approved_by="营销",
                    approved=now(),
                )
        database.migrate()
        database.migrate()
        with database.tx(False) as t:
            row = t.one("SELECT * FROM materials WHERE id='M-legacy'")
            assert row["topic"] == "scope" and row["interest_count"] is None
            assert row["approved_by"] == "营销" and row["body"] == "旧版文案"
            assert t.scalar("SELECT COUNT(*) FROM topic_choices") == 0
