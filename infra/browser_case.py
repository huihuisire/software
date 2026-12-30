"""Two isolated browser contexts. No personal data or credentials in the evidence."""

import re
import time
import uuid

import httpx
from playwright.sync_api import expect

from infra.visual import OUT, grid, shot
from services.db import sha
from services.runner.browser import browser


class Portal:
    def __init__(self, url):
        self.url = url.rstrip("/")
        self.http = httpx.Client(base_url=self.url + "/api/", timeout=30, trust_env=False)
        self.tokens = {}

    def auth(self, account="管理员"):
        prefix = "" if account in ("甲", "乙") else "ops/"
        challenge = (
            self.http.post(prefix + "auth/start", json={"account": account}).raise_for_status().json()
        )
        res = (
            self.http.post(
                prefix + "auth/login",
                json={
                    "challenge": challenge["challenge"],
                    "otp": challenge["demoOtp"],
                    "factor": challenge.get("demoFactor", ""),
                },
            )
            .raise_for_status()
            .json()
        )
        self.tokens[account] = res["token"]

    def call(self, path, body=None, account="管理员", status=200, binary=False):
        if account not in self.tokens:
            self.auth(account)
        r = self.http.request(
            "POST" if body is not None else "GET",
            path.lstrip("/"),
            json=body,
            headers={"Authorization": "Bearer " + self.tokens[account]},
        )
        assert r.status_code == status, (path, r.status_code, r.text[:100])
        return r.content if binary else r.json()

    def order(self, service="manual", **kw):
        packages = {
            "manual": ["WEB-01", 19900],
            "works": ["ART-01", 36900],
            "software": ["SW-01", 45900],
            "acceptance": ["DOC-01", 89900],
            "app": ["APP-02", 29900],
            "pilot": ["LAB-01", 129900],
        }
        sku, amount = packages[service]
        child = "DEMO-" + uuid.uuid4().hex
        data = {"shop": "demo-shop", "event": child, "child": child, "sku": sku, "amount": amount, **kw}
        result = self.call("ops/orders/import", {"orders": [data], "reason": "自有站演练"})[0]
        return result["items"][0]

    def upload(self, rid, slot, pair, revision):
        name, data = pair
        info = self.call(
            "requests/" + rid + "/uploads",
            {"slot": slot, "name": name, "size": len(data), "sha256": sha(data), "revision": revision},
            "甲",
        )
        path = "uploads/" + info["id"]
        for offset in range(info["offset"], len(data), info["chunk"]):
            res = self.http.put(
                path + "?offset=" + str(offset),
                content=data[offset : offset + info["chunk"]],
                headers={"Authorization": "Bearer " + self.tokens["甲"]},
            )
            res.raise_for_status()
        return self.call(path + "/finish", {}, "甲")["revision"]

    def prepare(self, service, fields, files):
        rid = self.call("claims", {"code": self.order(service)["code"]}, "甲")["id"]
        saved = self.call("requests/" + rid + "/draft", {"revision": 0, "fields": fields}, "甲")
        revision = saved["revision"]
        for key, pair in files.items():
            revision = self.upload(rid, key, pair, revision)
        return rid, {"revision": revision}

    def wait(self, rid, timeout=90):
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            detail = self.call("ops/requests/" + rid)
            if detail["state"] not in ("processing", "queued") and all(
                run["state"] not in ("working", "queued", "retry") for run in detail["runs"]
            ):
                return detail
            time.sleep(0.15)
        raise TimeoutError("执行超时 " + rid)


def login(page, url, who="甲"):
    page.goto(url)
    page.get_by_label("演练账号").select_option(label=who)
    page.get_by_role("button", name="获取验证码", exact=True).click()
    page.get_by_role("button", name="填入演练凭据").click()
    page.get_by_role("button", name="验证并登录").click()
    expect(page.get_by_label("演练账号")).to_have_count(0)
    expect(
        page.get_by_role("button", name=re.compile("退出登录|退出账号"), include_hidden=True)
    ).to_be_attached()


def claim(page, code):
    page.get_by_label("店铺服务码").fill(code)
    page.get_by_role("button", name="核对套餐").click()
    page.get_by_role("button", name="确认使用", exact=True).click()
    page.wait_for_url("**/me/SR-*")
    expect(page.get_by_role("heading", name="填写基本信息")).to_be_visible()
    return page.url.rsplit("/", 1)[1]


def advance(page):
    page.get_by_role("button", name="下一步").click()


def submit(page):
    page.get_by_role("checkbox", name=re.compile("我确认信息真实")).check()
    page.get_by_role("button", name="提交需求", exact=True).click()
    page.get_by_role("button", name="确认提交", exact=True).click()
    expect(page.get_by_role("heading", name="办理记录")).to_be_visible(timeout=10000)


def first(url):
    root = OUT / "first"
    portal = Portal(url)
    order = portal.order()
    with browser() as b:
        mobile = b.new_page(viewport={"width": 390, "height": 844}, locale="zh-CN")
        login(mobile, url + "/claim")
        shot(mobile, root, "claim")
        rid = claim(mobile, order["code"])
        expect(mobile.get_by_role("heading", name="填写基本信息")).to_be_focused()
        advance(mobile)
        expect(mobile.get_by_label("软件名称")).to_be_focused()
        shot(mobile, root, "invalid")
        mobile.get_by_label("软件名称").fill("青竹项目管理")
        mobile.get_by_label("版本号").fill("V1.0")
        mobile.get_by_label("使用角色").fill("项目管理员")
        mobile.get_by_label("资料方式").select_option("自有测试站")
        expect(mobile.get_by_text("已保存", exact=True)).to_be_visible()
        shot(mobile, root, "form")
        desktop = b.new_page(viewport={"width": 1440, "height": 930}, locale="zh-CN")
        login(desktop, url + "/me")
        desktop.get_by_text(rid).click()
        expect(desktop.get_by_label("软件名称")).to_have_value("青竹项目管理")
        shot(desktop, root, "resume")
        advance(desktop)
        shot(desktop, root, "materials")
        advance(desktop)
        shot(desktop, root, "confirm")
        submit(desktop)
        shot(desktop, root, "progress")
        for _ in range(60):
            ops = portal.call("ops/requests/" + rid)
            if ops["state"] in ("review", "exception"):
                break
            desktop.wait_for_timeout(500)
        assert ops["state"] == "review", ops["runs"]
        assert "results" not in portal.call("me/requests/" + rid, account="甲")
        portal.call(
            "ops/requests/" + rid + "/release",
            {"reason": "逐项核对演练成品", "expected": ops["reviewToken"]},
        )
        portal.call("me/requests/" + rid, account="乙", status=404)
        mobile.reload()
        expect(mobile.get_by_text("最终结果", exact=True)).to_be_visible()
        shot(mobile, root, "ready")
        expect(desktop.get_by_text("最终结果", exact=True)).to_be_visible(timeout=10000)
        shot(desktop, root, "ready")
        for i in range(2):
            with desktop.expect_download() as pending:
                desktop.get_by_role("button", name="领取文件").nth(i).click()
            assert pending.value.path().stat().st_size > 5000
        portal.call("ops/orders/" + order["order"] + "/refund", {"reason": "售后演练"})
        mobile.reload()
        expect(mobile.get_by_role("heading", name="退款关闭")).to_be_visible()
        shot(mobile, root, "refunded")
        for page in [mobile, desktop]:
            assert page.get_by_text(re.compile("预览|评论|修改需求|内部意见|确认收货按钮")).count() == 0
        grid(sorted(root.glob("*.png")), root / "overview.jpg", cols=3, w=430, h=450)
    print("first order verified", rid)


if __name__ == "__main__":
    first("http://127.0.0.1:8321")
