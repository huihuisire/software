"""Replay the bundled, offline engineering board without accessing other sites."""

from playwright.sync_api import expect

from infra.progress import BOARD, tasks
from infra.verify import OUT, save
from infra.visual import WIDTHS, grid
from services.runner.browser import browser


def run():
    items, sheet = tasks()
    assert BOARD.read_text("utf8") == sheet
    out = OUT / "board"
    out.mkdir(parents=True, exist_ok=True)
    images = []
    errors = []
    passed = sum(row["local"] for row in items)
    with browser() as b:
        for width in WIDTHS:
            page = b.new_page(viewport={"width": width, "height": 920}, locale="zh-CN", offline=True)
            page.set_default_timeout(3500)
            page.on("pageerror", lambda error: errors.append(str(error)[:160]))
            page.goto(BOARD.as_uri())
            expect(page.locator("#accepted")).to_have_text(f"{passed} / 60")
            expect(page.locator("#list .block")).to_have_count(10)

            def shot(name, *, page=page, width=width):
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (name, width)
                file = out / f"{width}-{name}.png"
                page.screenshot(path=file, animations="disabled")
                images.append(file)

            shot("home")
            page.locator(".arch").evaluate("e=>e.scrollIntoView()")
            shot("pipeline")
            page.locator("#list .block button").nth(3).click()
            hits = page.locator("#result details")
            expect(hits).to_have_count(6)
            page.locator("#clear").click()
            expect(hits).to_have_count(60)
            for role in "ABF":
                page.locator("#role").select_option(role)
                expect(hits).to_have_count(20)
            page.locator("#clear").click()
            page.locator("#ext").select_option("need")
            expect(hits).to_have_count(sum(bool(t["external"]) for t in items))
            page.locator("#q").fill("B17")
            expect(hits).to_have_count(1)
            page.locator("#expand").click()
            expect(hits.locator(".help")).to_be_visible()
            shot("tasks")
            page.locator("#godesign").click()
            page.locator(".modes button").nth(2).click()
            expect(page.locator("#route [aria-current=step]")).to_contain_text("可领取")
            page.emulate_media(reduced_motion="reduce")
            expect(page.locator("#quiet")).to_be_checked()
            page.locator(".modes button").first.click()
            expect(page.locator("#smsg")).to_contain_text("已收到")
            page.locator("#gopace").click()
            expect(page.locator("#prediction b")).to_have_count(3)
            page.locator("#time").fill("0")
            expect(page.locator("#prediction")).to_contain_text("正数")
            shot("estimate")
            page.close()
    assert not errors, errors
    grid(images, out / "overview.jpg", w=340, h=400, cols=4)
    print(
        save(
            "board/report.json",
            {
                "screens": len(images),
                "widths": WIDTHS,
                "accepted": passed,
                "tasks": len(items),
                "checks": [
                    "离线",
                    "批次",
                    "领域",
                    "正式启用条件",
                    "筛选",
                    "展开",
                    "切换节点",
                    "减少动态效果",
                    "工期测算",
                ],
                "errors": errors,
            },
        )
    )


if __name__ == "__main__":
    run()
