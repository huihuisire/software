"""First-party mobile web fixture. No APK, device bridge or external network."""

from pathlib import Path

from playwright.sync_api import Error, expect

from services.db import sha
from services.runner.browser import browser


def capture_mobile(*, authorized=False, available=True):
    if not authorized or not available:
        return {"status": "请使用客户提供的截图", "screens": []}
    fixture = Path(__file__).with_name("mobile.html").read_text("utf-8")
    paths = [
        ("项目概览", "春季展览"),
        ("我的任务", "整理参展清单"),
        ("团队统计", "林荫组"),
        ("近期日程", "布展协调会"),
    ]
    images = []
    try:
        with browser() as b:
            context = b.new_context(
                viewport={"width": 390, "height": 844},
                is_mobile=True,
                has_touch=True,
                device_scale_factor=2,
                offline=True,
                service_workers="block",
                accept_downloads=False,
                locale="zh-CN",
            )
            page = context.new_page()
            page.route("**/*", lambda r: r.abort())
            page.set_content(fixture)
            for name, record in paths:
                page.get_by_role("button", name=name).tap()
                expect(page.locator("h1")).to_have_text(name)
                expect(page.locator("article").first).to_contain_text(record)
                assert page.url == "about:blank" and len(context.pages) == 1
                images.append(page.screenshot(animations="disabled"))
            context.close()
    except Error:
        return {"status": "环境不可用，请使用客户提供的截图", "screens": []}
    return {
        "status": "自有移动 Web，Chromium 触屏模拟",
        "screens": images,
        "digests": [sha(png) for png in images],
        "package": "cn.example.qingzhu",
        "version": "V1.0",
        "permissions": [],
        "sdks": [],
    }
