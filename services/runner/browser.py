"""A closed, locally fulfilled browser. Only our three predeclared actions exist."""

import os
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import expect, sync_playwright

from services.db import sha
from services.production.types import Missing

URL = "https://fixture.invalid/"
STEPS = (
    (
        "新建项目",
        "create",
        "春日走访",
        "保存",
        "项目已保存",
        "选择左侧的「新建项目」，在项目名称栏中输入名称，例如“春日走访”。",
        "选择「保存」，检查列表首行是否出现新项目。",
    ),
    (
        "查询项目",
        "search",
        "青竹",
        "查询",
        "找到 1 个项目",
        "选择左侧的「查询项目」，在项目名称栏中输入关键词“青竹”。",
        "选择「查询」，查看名称匹配的记录。",
    ),
    (
        "查看统计",
        "stats",
        "",
        "",
        "项目总数　3",
        "选择左侧的「查看统计」，进入项目统计页。",
        "核对图中的项目名称与页面下方的项目总数。",
    ),
)


class Blocked(Exception):
    pass


def chrome():
    for path in [
        os.getenv("YEZHOU_CHROME"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/usr/bin/chromium",
        "/usr/bin/google-chrome",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]:
        if path and Path(path).is_file():
            return path
    return None


@contextmanager
def browser():
    with sync_playwright() as p:
        keep = {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "TMPDIR",
            "LANG",
            "LC_ALL",
            "HOME",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "DISPLAY",
            "XDG_RUNTIME_DIR",
        }
        engine = p.chromium.launch(
            executable_path=chrome(),
            headless=True,
            env={k: v for k, v in os.environ.items() if k.upper() in keep},
            args=["--disable-background-networking", "--disable-sync", "--no-first-run"],
        )
        try:
            yield engine
        finally:
            engine.close()


def allow(url, method, action):
    if url != URL or method != "GET" or action not in {x[1] for x in STEPS}:
        raise Blocked("非授权页面或动作")


def capture(engine, site, supplements=None):
    source = site.read_text("utf-8")
    results = []
    for i, (title, mode, value, action, expected, first, second) in enumerate(STEPS, 1):
        if supplements and i in supplements:
            results.append(supplements[i])
            continue
        ctx = engine.new_context(
            viewport={"width": 1120, "height": 650},
            locale="zh-CN",
            service_workers="block",
            accept_downloads=False,
        )
        blocked = []

        def route(handler, *, mode=mode, blocked=blocked):
            request = handler.request
            try:
                allow(request.url, request.method, mode)
                if request.resource_type != "document":
                    raise Blocked()
            except Blocked:
                blocked.append(True)
                handler.abort()
            else:
                handler.fulfill(status=200, content_type="text/html; charset=utf-8", body=source)

        ctx.route("**/*", route)
        ctx.add_init_script("""window.addEventListener('securitypolicyviolation',()=>{
                                document.documentElement.dataset.denied='1'
                              })""")
        page = ctx.new_page()
        page.set_default_timeout(4000)
        try:
            page.goto(URL)
            page.get_by_role("button", name=title, exact=True).click()
            if value:
                page.get_by_label("项目名称").fill(value)
                page.get_by_role("button", name=action, exact=True).click()
            expect(page.locator("output")).to_have_text(expected)
            if mode != "stats":
                expect(page.locator(".row").first).to_contain_text(value)
            if (
                blocked
                or page.url != URL
                or len(ctx.pages) != 1
                or page.locator("html[data-denied]").count()
            ):
                raise Blocked("跳转或请求超出范围")
            png = page.screenshot(
                mask=[page.locator("[data-private]")], mask_color="#d8e4e3", animations="disabled"
            )
            results.append(
                {
                    "index": i,
                    "title": title,
                    "first": first,
                    "second": second,
                    "expected": expected,
                    "mode": mode,
                    "role": "项目管理员",
                    "image": png,
                    "digest": sha(png),
                    "source": "本地路径断言",
                }
            )
        except (AssertionError, BrowserTimeout) as exc:
            if (
                blocked
                or page.url != URL
                or len(ctx.pages) != 1
                or page.locator("html[data-denied]").count()
            ):
                raise Blocked("跳转或请求超出范围") from exc
            raise Missing(f"screen{i}") from exc
        finally:
            ctx.close()
    return results
