import io
import zipfile

import pytest

from services.production.pilot import bundle, verify_app
from services.production.types import Review


def inputs(domain):
    return {
        "title": "青竹协作台",
        "domain": domain,
        "direction": "内部协作",
        "style": {"库存管理": "海蓝", "客户跟进": "松绿", "任务看板": "暖橙"}[domain],
        "roles": ["管理员", "只读成员"],
        "modules": ["记录管理", "关键词搜索", "状态统计"],
        "delivery": "Web 源码与部署包",
        "rights": "已确认约定",
        "consent": True,
    }


@pytest.mark.parametrize("domain", ["库存管理", "客户跟进", "任务看板"])
def test_isolated_code_and_redeployment(api, domain):
    rid = api.submit(api.order("pilot")["code"], inputs(domain))
    api.run()
    path = "/ops/requests/" + rid
    api.get(path, "复核", 403)
    api.post(path + "/receipts", {"reason": "不得转登记"}, "复核", 422)
    row = api.get(path, "试点")
    assert row["state"] == "review"
    assert row["runs"][0]["evidence"]["restart"] is True
    api.release(rid, "试点")
    key = api.get("/me/requests/" + rid)["results"][0]["id"]
    data = api.get("/me/results/" + key + "/download", binary=True)
    api.get("/me/results/" + key + "/download", "乙", 404)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert set(z.namelist()) == {
            "server.py",
            "index.html",
            "config.json",
            "app.js",
            "style.css",
            "README.md",
            "LICENSES.txt",
        }
        files = {n: z.read(n) for n in z.namelist()}
        assert verify_app(files)["restart"]


def test_no_foreign_code():
    files = bundle(inputs("任务看板"))
    files["server.py"] += b"\nprint('unapproved')\n"
    with pytest.raises(Review):
        verify_app(files)
    with pytest.raises(Review):
        bundle({**inputs("库存管理"), "modules": ["执行脚本"]})


def test_explicit_isolation_never_falls_back(api, monkeypatch):
    from services.production import pilot

    def unexpected(*args):
        raise AssertionError("不得降级到普通运行")

    monkeypatch.setenv("YEZHOU_ISOLATION", "unsupported")
    monkeypatch.setattr(pilot, "running", unexpected)
    rid = api.submit(api.order("pilot")["code"], inputs("库存管理"))
    api.run()
    row = api.get("/ops/requests/" + rid, "试点")
    assert row["state"] == "exception" and "隔离" in row["runs"][0]["error"]
    assert not row["candidates"] and row["tickets"][0]["owner"] == "pilot"
    api.release(rid, "试点", 409)


def test_isolated_runner_rejects_modified_files_before_launch(monkeypatch):
    from services.runner import sandbox

    files = bundle(inputs("库存管理"))
    files["app.js"] += b"// changed"
    monkeypatch.setattr(sandbox, "sandbox_command", lambda mode: pytest.fail("白名单应在启动之前检查"))
    with pytest.raises(Review):
        sandbox.run_isolated(files, "linux")
