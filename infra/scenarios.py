"""End-to-end browser acceptance. Screenshots and sanitized field lists only."""

import json
import re
import time
from contextlib import closing
from datetime import datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

from playwright.sync_api import expect

from infra import samples
from infra.browser_case import Portal, advance, claim, login, submit
from infra.pdf_checks import checked_pdf
from infra.visual import OUT, WIDTHS, grid, shot
from services.catalog import BEIJING
from services.db import sha
from services.runner.browser import browser

ART = OUT / "flows"


def resize(page, width):
    page.set_viewport_size({"width": width, "height": 860 if width < 700 else 960})


def widths(page, name, full=True, *, center=None):
    previous = page.viewport_size
    images = []
    for width in WIDTHS:
        resize(page, width)
        if name == "finance-focus":
            assert page.get_by_label("搜索子单").evaluate("e => e.scrollWidth <= e.clientWidth"), width
            assert "财务 · 财务" not in page.locator(".ops-top").inner_text()
        if center:
            center.evaluate("e=>e.scrollIntoView({block:'center'})")
        images.append(shot(page, ART, name, full))
    page.set_viewport_size(previous)
    return images


def animation(page, selector, action, name):
    # Pause the real CSS animation to inspect three deterministic samples.
    style = page.add_style_tag(content=selector + "{animation-play-state:paused!important}")
    try:
        action()
        page.locator(selector).first.wait_for(state="visible")
        for label, fraction in [("start", 0), ("middle", 0.5), ("end", 1)]:
            count = page.locator(selector).evaluate_all(
                """(els,t)=>{let count=0;for(const el of els){
              for(const a of el.getAnimations()){a.currentTime=a.effect.getTiming().duration*t;count++}
            }return count}""",
                fraction,
            )
            assert count > 0, name
            page.screenshot(
                path=ART / f"motion-{name}-{label}.png", mask=[page.locator("[data-secret],.demo-code")]
            )
    finally:
        style.evaluate("e=>e.remove()")


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def feed_file(element, pair):
    name, content = pair
    element.set_input_files(
        {
            "name": name,
            "mimeType": "image/png" if name.endswith(".png") else "application/octet-stream",
            "buffer": content,
        }
    )


def basics(page, values):
    for k, v in values.items():
        if k == "consent":
            continue
        box = page.locator("#field-" + k)
        if isinstance(v, list):
            for label in v:
                box.get_by_role("checkbox", name=label, exact=True).check()
        elif box.evaluate("el=>el.tagName") == "SELECT":
            box.select_option(label=v)
        else:
            box.fill(v)


def fill(page, values, files, *, snap="", skip=()):
    basics(page, values)
    if snap:
        widths(page, snap + "-input")
    advance(page)
    expect(page.get_by_role("heading", name="准备办理资料")).to_be_visible()
    for key, pair in files.items():
        if key in skip:
            continue
        feed_file(page.locator("#file-" + key), pair)
        expect(page.get_by_text(pair[0], exact=True)).to_be_visible(timeout=12000)
    if snap:
        widths(page, snap + "-attachments")
    advance(page)
    expect(page.get_by_role("heading", name="确认本次需求")).to_be_visible()


def wait_state(portal, rid, expected, page, timeout=25):
    for _ in range(timeout * 5):
        row = portal.call("ops/requests/" + rid)
        if row["state"] == expected:
            return row
        if row["state"] == "exception" and expected != "exception":
            raise AssertionError((rid, row["runs"][0].get("error")))
        page.wait_for_timeout(200)
    raise AssertionError((rid, expected, row["state"]))


def approval(page, label, reason="已按演练清单逐项核对", *, within=None, prepare=None):
    button(within or page, label).click()
    prompt = page.get_by_role("dialog", name=label, exact=True)
    if prepare:
        prepare(prompt)
    prompt.get_by_label("操作原因").fill(reason)
    button(prompt, "确认" + label).click()
    expect(prompt).to_have_count(0, timeout=10000)


def open_order(ops, url, rid):
    ops.goto(url + "/ops/")
    ops.get_by_role("textbox", name="搜索需求").fill(rid)
    row = button(ops, "查看 " + rid)
    row.click()
    expect(ops.get_by_role("dialog", name="需求详情")).to_be_visible()
    expect(ops.get_by_role("dialog").get_by_text(rid, exact=True)).to_be_visible()
    return row


def event(ops, name, bad=False):
    ops.get_by_role("combobox", name="办理事件").select_option(label=name)
    button(ops, "载入本机合成样例").click()
    if bad:
        original = ops.get_by_label("核验内容")
        data = json.loads(original.input_value())
        data["owner"] = "另一工作室"
        original.fill(json.dumps(data, ensure_ascii=False))
    ops.get_by_role("checkbox", name=re.compile("已核对原件")).check()
    ops.get_by_label("操作原因").fill("已检查演练回执")
    button(ops, "核验并记录回执").click()
    if bad:
        expect(ops.get_by_text("权利人不匹配", exact=True).first).to_be_visible()
    elif name == "核发记录":
        expect(button(ops, "质检放行")).to_be_visible()
    elif name == "最终未通过":
        expect(ops.get_by_text("已关闭", exact=True).first).to_be_visible()
    else:
        expect(ops.get_by_role("combobox", name="办理事件")).to_have_value("")


def registration_copies(ops):
    """Only the fixed software sample may produce documentation screenshots."""
    box = ops.get_by_role("region", name="登记材料核对稿")
    expect(box).to_contain_text("123 行")
    expect(box).to_contain_text("4 行")
    expect(box).to_contain_text("原页 3 非空 23 行")
    expect(box).to_contain_text("原页 1 非空 4 行")
    widths(ops, "collation", False, center=box)
    reflow = box.locator(".reflow")
    reflow.locator("summary").focus()
    ops.keyboard.press("Enter")
    expect(reflow).to_contain_text("试排 2 页")
    expect(reflow).to_contain_text("目录起点尚未确认")
    table = reflow.get_by_role("table", name="程序试排与原行对照")
    expect(table.locator("tbody tr")).to_have_count(2)
    expect(table).to_contain_text("1–61")
    expect(table).to_contain_text("62–123")
    widths(ops, "reflow", False, center=reflow)
    reflow.locator("summary").click()
    expect(table).not_to_be_visible()
    box.locator(".filing summary").click()
    expect(box).to_contain_text("无法唯一确认目录起点")
    expect(box).to_contain_text("开发目的")
    widths(ops, "filing", False, center=box.locator(".filing"))
    box.locator(".filing summary").click()
    with ops.expect_download() as download:
        approval(ops, "下载核对包", "对照合成样本的页序和文字")
    assert download.value.suggested_filename == "内部登记核对.zip"
    images = []
    with ZipFile(download.value.path()) as z:
        index = json.loads(z.read("对照索引.json"))
        assert index["inputVersion"] == 1
        assert sha(z.read("内部核对清单.txt")) == index["reviewChecklist"]["digest"]
        assert sha(z.read("内部填表对照.txt")) == index["filing"]["digest"]
        trial = index["collation"]["documents"][0]["reflow"]
        assert trial["nonempty"] == 123 and trial["total"] == trial["selected"] == 2
        assert sha(z.read(trial["name"])) == trial["digest"]
        with checked_pdf(
            z.read(trial["name"]),
            [["内部试排", "非空 61 行", "row_57 = 57"], ["试排页 2 / 2", "非空 62 行", "row_119 = 119"]],
            "程序试排",
        ) as pdf:
            assert len(pdf) == 2
        for i, (kind, pages) in enumerate([("程序", 3), ("文档", 1)]):
            item = index["collation"]["documents"][i]
            raw = z.read(item["name"])
            assert item["kind"] == kind and item["digest"] == sha(raw)
            words = [["青竹", "V1.0", f"原页 {p} / {pages}", f"第 {p} 页"] for p in range(1, pages + 1)]
            with (
                checked_pdf(raw, words, kind) as doc,
                closing(doc[0]) as page,
                closing(page.render(scale=1.25)) as bitmap,
            ):
                path = ART / f"deposit-{i}.png"
                bitmap.to_pil().save(path)
                images.append(path)
    grid(images, ART / "collation.jpg", w=520, h=750, cols=2)


def check_reference_panel(ops, service, references):
    """Exercise filtering on the order's own sources without opening a publisher."""
    query, result = {
        "manual": ("docx", "14 个内嵌图形"),
        "software": ("第十条", "普通交存页数与行数"),
        "works": ("作品说明书", "实际创作过程"),
        "acceptance": ("验收日期", "12 月 23 日公示"),
        "app": ("竖图", "4 至 5 张竖图"),
    }[service]
    search = references.get_by_role("searchbox", name="检索本单依据")
    count = references.get_by_role("link").count()
    expect(references.locator("details")).to_have_count(count)
    search.fill(query)
    hit = references.locator("details[open]").filter(has_text=result).first
    expect(hit).to_be_visible()
    expect(hit.locator("mark").first).to_be_visible()
    if service == "software":
        widths(ops, "reference-sections", False, center=hit)
        hit.locator("summary").focus()
        ops.keyboard.press("Enter")
        expect(references.locator("details[open]")).to_have_count(0)
        ops.keyboard.press("Space")
        expect(hit).to_be_visible()
    search.fill("本单没有这个段落")
    expect(references.get_by_role("link")).to_have_count(0)
    expect(references.get_by_text("本单依据中没有匹配项", exact=False)).to_be_visible()
    button(references, "清空依据检索").click()
    expect(search).to_be_focused()
    expect(references.get_by_role("link")).to_have_count(count)
    expect(references.locator("details[open]")).to_have_count(0)


def capture_order(
    portal, page, ops, url, service, values, files, *, case=None, missing=False, other=None
):
    name = case or service
    order = portal.order(service)
    page.goto(url + "/claim")
    rid = claim(page, order["code"])
    fill(page, values, files, snap=name, skip=("screen2",) if missing else ())
    submit(page)
    shot(page, ART, name + "-locked")
    if missing:
        wait_state(portal, rid, "waiting", page)
        page.reload()
        expect(page.get_by_text("需要你办理")).to_be_visible()
        widths(page, "missing")
        assert page.locator("input[type=file]").count() == 1
        feed_file(page.locator("#file-screen2"), files["screen2"])
        expect(button(page, "提交指定补件")).to_be_enabled()
        button(page, "提交指定补件").click()
        expect(page.get_by_text("需要你办理")).to_have_count(0)
    reg = service in ("software", "works")
    wait_state(portal, rid, "case" if reg else "review", page)
    assert "results" not in portal.call("me/requests/" + rid, account="甲")
    open_order(ops, url, rid)
    if reg:
        if service == "software" and case != "rejected":
            registration_copies(ops)
            button(ops, "发起待办").click()
            prompt = ops.get_by_role("dialog", name="发起待办")
            prompt.get_by_label("指定事项").select_option("sign")
            prompt.get_by_label("操作原因").fill("核对演练签署内容")
            button(prompt, "确认发起待办").click()
            expect(prompt).to_have_count(0)
            page.reload()
            expect(page.get_by_text(re.compile("我已阅读本单名称"))).to_be_visible()
            widths(page, "sign")
            page.get_by_role("checkbox").check()
            button(page, "确认已完成").click()
            wait_state(portal, rid, "case", page)
            open_order(ops, url, rid)
        event(ops, "已提交")
        event(ops, "已受理")
        if case == "rejected":
            event(ops, "最终未通过")
            page.reload()
            expect(page.get_by_role("heading", name="未通过")).to_be_visible()
            assert not page.get_by_role("button", name="领取文件").count()
            widths(page, "not-approved")
            return {"service": service, "state": "rejected", "id": rid}
        if service == "software":
            event(ops, "核发记录", bad=True)
            widths(
                ops, "wrong-identity", False, center=ops.get_by_text("权利人不匹配", exact=True).first
            )
            assert portal.call("me/requests/" + rid, account="甲")["stage"] == "accepted"
        event(ops, "核发记录")
    if service == "app":
        compare = ops.get_by_role("region", name="市场材料核对")
        expect(compare.get_by_role("columnheader")).to_have_count(3)
        for size in ("1080 × 1920", "450 × 800", "512 × 512", "216 × 216"):
            expect(compare.get_by_text(size, exact=True)).to_have_count(1)
        expect(compare.get_by_text("已逐项核对", exact=True)).to_have_count(2)
        expect(compare.get_by_text("4 张 PNG", exact=True)).to_have_count(2)
        for amount in ("单张 ≤ 2 MB", "单张 ≤ 5 MB"):
            expect(compare.get_by_text(amount, exact=True)).to_have_count(1)
        expect(compare).to_contain_text("仅有客户声明")
        expect(compare).to_contain_text("仅交材料")
        widths(ops, "market-comparison", False, center=compare)
    if service != "pilot":
        toggle = ops.get_by_text("文档依据与公开案例", exact=True)
        toggle.click()
        references = ops.get_by_role("region", name="本单文档依据")
        expect(references).to_contain_text("公开案例")
        expect(references).to_contain_text("核对于")
        assert references.get_by_role("link").evaluate_all("""nodes=>nodes.length>=2 && nodes.every(a=>
            a.href.startsWith("https://") && a.referrerPolicy==="no-referrer" &&
            a.relList.contains("noopener") && a.relList.contains("noreferrer"))""")
        assert not page.get_by_text("文档依据与公开案例").count()
        assert not page.get_by_role("searchbox", name="检索本单依据").count()
        check_reference_panel(ops, service, references)
        if service == "acceptance":
            expect(references).to_contain_text("河南财经政法大学")
            widths(ops, "references", False, center=references.locator("li").nth(1))
        toggle.click()
    if service == "acceptance":
        ops.get_by_text(re.compile("生产执行 ·")).first.click()
        expect(ops.get_by_text(re.compile("未验证")).first).to_be_visible()
    widths(ops, name + "-review", False, center=button(ops, "质检放行"))
    approval(ops, "质检放行")
    wait_state(portal, rid, "released", page)
    portal.call("me/requests/" + rid, account="乙", status=404)
    page.reload()
    expect(page.get_by_text("最终结果", exact=True)).to_be_visible()
    assert page.locator("form").count() == 0
    assert not page.get_by_text(
        re.compile("预览|留言|批注|修改需求|内部意见|提示词|下载原件|试排|核对稿")
    ).count()
    if other:
        other.goto(url + "/me/" + rid)
        expect(other.get_by_role("alert")).to_be_visible()
        assert not other.get_by_text("最终结果", exact=True).count()
    details = portal.call("me/requests/" + rid, account="甲")
    assert not (
        set(details)
        & {
            "fields",
            "draft",
            "files",
            "handler",
            "audit",
            "runs",
            "cost",
            "evidence",
            "state",
            "receipts",
        }
    )
    for result in details["results"]:
        if result["kind"] == "guide":
            portal.call("me/results/" + result["id"] + "/guide", account="乙", status=404)
        else:
            path = "me/results/" + result["id"] + "/download"
            portal.call(path, account="乙", status=404)
            data = portal.call(path, account="甲", binary=True)
            assert data
            if service == "pilot":
                verify_deployment(page.context.browser, data, name)
    widths(page, name + "-ready")
    if details["results"][0]["kind"] == "guide":
        page.get_by_role("link", name="本人领取指引").click()
        expect(page.get_by_role("heading", name="本人领取指引")).to_be_visible()
        widths(page, name + "-guide")
    return {
        "service": service,
        "state": details["stage"],
        "id": rid,
        "keys": sorted(details),
        "results": [r["kind"] for r in details["results"]],
    }


def public(page, url):
    page.goto(url + "/")
    animation(page, ".hero .enter", lambda: page.get_by_role("tab", name="作品登记").click(), "hero")
    for n in (4, 0, 4, 2, 0):
        page.get_by_role("tab").nth(n).click()
    expect(page.get_by_role("heading", name="软件操作说明书")).to_be_visible()
    page.get_by_role("link", name="免费资料自查").click()
    expect(page.get_by_role("checkbox")).to_have_count(3)
    for checkbox in page.get_by_role("checkbox").all():
        checkbox.check()
    button(page, "查看自查结果").click()
    expect(button(page, "前往演练店铺")).to_be_visible()
    widths(page, "check")
    button(page, "前往演练店铺").click()
    page.wait_for_url("**/shop")
    expect(button(page, "模拟已付款并获取服务码")).to_be_visible()
    button(page, "模拟已付款并获取服务码").click()
    expect(page.get_by_label("店铺服务码")).to_have_value(re.compile("^YZ-"))
    button(page, "核对套餐").click()
    button(page, "确认使用").click()
    page.wait_for_url("**/me/SR-*")
    page.goto(url + "/consult")
    button(page, "查询套餐").click()
    expect(button(page, "转人工核对")).to_be_visible()
    widths(page, "consult")
    button(page, "转人工核对").click()
    expect(page.get_by_text(re.compile("已转售前"))).to_be_visible()


def ordered_manual(portal, page, ops, url):
    """Exercise a changing order on both sides, including a removed file and a late supplement."""
    resize(page, 390)
    page.goto(url + "/claim")
    rid = claim(page, portal.order()["code"])
    page.get_by_label("软件名称").fill("青竹跨部门项目协作平台")
    page.get_by_label("使用角色").fill("项目负责人")
    page.get_by_label("版本号").fill("V2.1")
    page.get_by_label("资料方式").select_option("上传截图")
    button(page, "删除操作 3").click()
    button(page, "删除操作 2").click()
    expect(button(page, "删除操作 1")).to_be_disabled()
    advance(page)
    expect(page.locator("#field-step1")).to_be_focused()
    button(page, "添加操作").press("Enter")
    expect(page.locator("#field-step2")).to_be_focused()
    page.emulate_media(reduced_motion="reduce")
    button(page, "添加操作").click()
    expect(page.locator("#field-step3")).to_be_focused()
    assert not page.locator("#operation-3").evaluate("e=>e.getAnimations().length")
    page.emulate_media(reduced_motion="no-preference")
    animation(page, "#operation-4", lambda: button(page, "添加操作").click(), "add-operation")
    expect(page.locator("#field-step4")).to_be_focused()
    for _ in range(4):
        button(page, "添加操作").click()
    expect(button(page, "已达到 8 项上限")).to_be_disabled()
    for i in (8, 7, 6, 5):
        button(page, f"删除操作 {i}").click()
    labels = ["新建项目", "临时设置", "邀请成员", "分配本月跨部门协作任务并保存"]
    for i, label in enumerate(labels, 1):
        page.locator(f"#field-step{i}").fill(f"打开工作台，选择「{label}」。")
        page.locator(f"#field-heading{i}").fill(label)
        page.locator(f"#field-expected{i}").fill("页面提示保存成功，列表中出现对应的任务记录。")
    widths(page, "operations-input")
    advance(page)
    for i in (1, 2, 3):
        feed_file(page.locator(f"#file-screen{i}"), (f"材料{i}.png", samples.picture(i)))
        expect(page.get_by_text(f"材料{i}.png", exact=True)).to_be_visible()
    button(page, "上一步").click()
    page.get_by_label("资料方式").select_option("自有测试站")
    expect(page.get_by_role("dialog", name="切换资料方式")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_label("资料方式")).to_have_value("上传截图")
    remove = button(page, "删除操作 2")
    remove.click()
    button(page, "保留内容").click()
    expect(remove).to_be_focused()
    remove.click()
    widths(page, "operations-discard", False)
    button(page, "确认移除").click()
    expect(page.locator("#operation-3")).to_be_focused()
    button(page, "上移操作 3").press("Enter")
    expect(page.locator("#operation-4")).to_be_focused()
    button(page, "保存并退出").click()
    page.wait_for_url("**/me")
    desktop = page.context.browser.new_page(viewport={"width": 1440, "height": 960}, locale="zh-CN")
    try:
        login(desktop, url + "/me")
        desktop.goto(url + "/me/" + rid)
        expect(desktop.locator(".operation").nth(1).locator("input").first).to_have_value(labels[3])
        expect(desktop.locator(".operation").last).to_contain_text("材料3.png")
        desktop.locator("#field-expected4").fill("任务已分配到本月协作计划。")
        button(desktop, "保存并退出").click()
        desktop.wait_for_url("**/me")
    finally:
        desktop.close()
    page.goto(url + "/me/" + rid)
    expect(page.locator("#field-expected4")).to_have_value("任务已分配到本月协作计划。")
    expect(page.locator(".operation")).to_have_count(3)
    draft = portal.call("me/requests/" + rid, account="甲")["draft"]
    assert draft["fields"]["stepOrder"] == ["1", "4", "3"]
    assert "step2" not in draft["fields"] and {f["slot"] for f in draft["files"]} == {
        "screen1",
        "screen3",
    }
    # Let a save start, then undo its reordering before its receipt arrives.
    held = []
    page.route("**/api/requests/*/draft", lambda route: held.append(route), times=1)
    button(page, "上移操作 2").click()
    expect(page.get_by_text("正在保存…", exact=True)).to_be_visible()
    button(page, "下移操作 1").click()
    assert len(held) == 1
    held[0].continue_()
    expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    restored = portal.call("me/requests/" + rid, account="甲")["draft"]
    assert restored["revision"] == draft["revision"] + 2
    assert restored["fields"] == draft["fields"]
    advance(page)
    expect(page.locator(".upload-action")).to_have_text([labels[0], labels[3], labels[2]])
    assert page.locator(".upload input").evaluate_all("els=>els.map(el=>el.id)") == [
        "file-screen1",
        "file-screen4",
        "file-screen3",
    ]
    widths(page, "operations-attachments")
    advance(page)
    expect(page.locator(".operation-review").nth(1)).to_contain_text("未上传截图")
    widths(page, "operations-confirm")
    submit(page)
    wait_state(portal, rid, "waiting", page)
    page.reload()
    expect(page.get_by_role("heading", name="请补充操作 2 的脱敏截图")).to_be_visible()
    expect(page.locator("input[type=file]")).to_have_count(1)
    assert not page.locator("textarea, .operation, .delivery").count()
    feed_file(page.locator("#file-screen4"), ("材料4.png", samples.picture(4)))
    button(page, "提交指定补件").click()
    row = wait_state(portal, rid, "review", page)
    assert not any(f["name"] == "材料2.png" for f in row["files"])
    open_order(ops, url, rid)
    ops.get_by_text("锁定信息与权属", exact=True).click()
    expect(ops.locator(".kv").filter(has_text=labels[3]).first).to_contain_text("材料4.png")
    widths(ops, "operations-review", False, center=ops.get_by_text(labels[3], exact=True).first)
    approval(ops, "质检放行")
    wait_state(portal, rid, "released", page)
    page.reload()
    expect(button(page, "领取文件")).to_have_count(2)
    assert not page.locator(".operation, textarea, input[type=file]").count()
    public = portal.call("me/requests/" + rid, account="甲")
    assert "stepOrder" not in str(public) and labels[3] not in str(public)
    return {"id": rid, "service": "manual", "keys": sorted(public), "order": [1, 4, 3], "supplement": 2}


def document_limits(portal, page, url):
    print("browser document scope and conditional fields", flush=True)
    resize(page, 390)
    values, files = samples.market()
    page.goto(url + "/claim")
    claim(page, portal.order("app")["code"])
    basics(page, {**values, "description": "短介绍"})
    advance(page)
    expect(page.locator("#field-description")).to_be_focused()
    page.locator("#field-description").fill(values["description"] * 2)
    advance(page)
    expect(page.locator("#field-brief")).to_be_focused()
    page.locator("#field-brief").fill("按团队跟踪项目进度")
    advance(page)
    for key, pair in files.items():
        if key != "screen4":
            feed_file(page.locator("#file-" + key), pair)
            expect(page.get_by_text(pair[0], exact=True)).to_be_visible()
    advance(page)
    expect(page.locator("#file-screen4")).to_be_focused()
    expect(page.get_by_role("alert")).to_contain_text("竖屏截图 4")
    widths(page, "market-count", False, center=page.locator("#file-screen4"))

    page.goto(url + "/claim")
    claim(page, portal.order("app", markets=["华为演练"])["code"])
    basics(page, {**values, "description": "团队日程"})
    advance(page)
    expect(page.get_by_text("竖屏截图 4（可选）", exact=False)).to_be_visible()
    expect(page.get_by_text("请按展示顺序上传 3 至 5 张", exact=False)).to_be_visible()

    page.goto(url + "/claim")
    rid = claim(page, portal.order("works")["code"])
    values, files = samples.registration("剧本")
    basics(page, {**values, "creation": "改编"})
    advance(page)
    expect(page.locator("#field-origin")).to_be_focused()
    page.locator("#field-origin").fill("青竹手记")
    advance(page)
    expect(page.get_by_text("改编还需标明原作来源", exact=False)).to_be_visible()
    for key, pair in files.items():
        feed_file(page.locator("#file-" + key), pair)
        expect(page.get_by_text(pair[0], exact=True)).to_be_visible()
    advance(page)
    expect(page.locator("#file-agreement")).to_be_focused()
    expect(page.get_by_role("alert")).to_contain_text("相关合同或共同授权")
    widths(page, "work-agreement", False, center=page.locator("#file-agreement"))
    text = "作品名称：青竹\n作者署名：青竹\n权利人：青竹工作室\n原作来源：青竹手记\n创作方式：改编"
    feed_file(page.locator("#file-agreement"), ("合成协议.txt", text.encode()))
    expect(page.get_by_text("合成协议.txt", exact=True)).to_be_visible()
    advance(page)
    submit(page)
    wait_state(portal, rid, "case", page)
    visible = portal.call("me/requests/" + rid, account="甲")
    assert "agreement" not in str(visible) and "results" not in visible
    return {
        "service": "works",
        "keys": sorted(visible),
        "agreement": True,
        "shortIntroBlocked": True,
        "countChecked": True,
    }


def pilot_quote(portal, page, ops, url):
    print("browser pilot opt-in and withdrawal", flush=True)
    resize(page, 390)
    page.goto(url + "/claim")
    rid = claim(page, portal.order("pilot")["code"])
    values, _ = samples.pilot()
    basics(page, {**values, "rights": "需另行商议", "title": "专用试点草稿"})
    expect(button(page, "下一步")).to_be_disabled()
    card = page.locator(".scope-box")
    widths(page, "pilot-scope", False, center=card)
    button(page, "申请售前核价").click()
    expect(page.get_by_role("heading", name="已转售前，等待核价")).to_be_focused()
    number = card.locator("code").inner_text()
    button(page, "撤回核价").click()
    expect(page.get_by_role("heading", name="已撤回核价")).to_be_visible()
    button(page, "申请售前核价").click()
    expect(page.get_by_role("heading", name="已转售前，等待核价")).to_be_visible()
    next_number = card.locator("code").inner_text()
    assert number != next_number
    page.reload()
    expect(card.locator("code")).to_have_text(next_number)
    widths(page, "pilot-quote", False, center=card)
    page.locator("#field-delivery").select_option(label="其他交付形态，需核价")
    expect(card).to_contain_text("请撤回后再按新类别申请")
    expect(card.locator(".scope-code")).not_to_contain_text("交付形态")
    expect(button(page, "申请售前核价")).to_have_count(0)
    expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    ops.goto(url + "/ops/campaigns")
    button(ops, "售前转接").click()
    row = ops.locator(".entry").filter(has_text=next_number)
    expect(row).to_contain_text("权属")
    expect(row).to_contain_text("待人工核对")
    expect(ops.locator(".entry").filter(has_text=number)).to_contain_text("核价已停止")
    assert not ops.get_by_text("专用试点草稿").count() and rid not in row.inner_text()
    widths(ops, "pilot-handoff", False, center=row)
    approval(ops, "结束核对", within=row)
    expect(row).to_contain_text("人工已核对")
    page.reload()
    expect(page.get_by_role("heading", name="售前已核对范围")).to_be_visible()
    expect(button(page, "下一步")).to_be_disabled()
    expect(card).to_contain_text("可按新类别重新申请")
    button(page, "申请售前核价").click()
    expect(card.locator(".scope-code")).to_contain_text("权属、交付形态")
    assert card.locator("code").inner_text() != next_number
    page.locator("#field-delivery").select_option(label="Web 源码与部署包")
    page.locator("#field-rights").select_option(label="已确认约定")
    advance(page)
    advance(page)
    submit(page)
    wait_state(portal, rid, "review", page)
    visible = portal.call("me/requests/" + rid, account="甲")
    assert not {"draft", "quote", "results"} & set(visible) and next_number not in str(visible)
    return {
        "service": "pilot",
        "keys": sorted(visible),
        "quote": True,
        "withdrawn": True,
        "explicit": True,
    }


def filing_fields(portal, page, ops, url):
    print("browser software registration proof", flush=True)
    resize(page, 390)
    page.goto(url + "/claim")
    rid = claim(page, portal.order("software")["code"])
    fields, files = samples.registration()
    basics(
        page,
        {
            **fields,
            "alias": "青竹",
            "published": "已发表",
            "publishDate": "2025-02-01",
            "publishPlace": "中国杭州",
            "rightsScope": "部分权利",
            "rightsItems": "复制权",
            "softwareNature": "修改他人软件",
            "changes": "演练变更内容",
            "development": "委托开发",
            "acquisition": "受让",
        },
    )
    advance(page)
    expect(page.locator("#field-alias")).to_be_focused()
    page.locator("#field-alias").fill("青")
    tech = page.locator(".tech-fields")
    tech.locator("summary").click()
    basics(page, {"sourceSize": "0", "languages": "Python", "purpose": "整理演练记录"})
    tech.locator("summary").click()
    advance(page)
    expect(page.locator("#field-sourceSize")).to_be_focused()
    expect(page.get_by_role("alert")).to_contain_text("正整数")
    page.locator("#field-sourceSize").fill("123")
    widths(page, "software-tech", False, center=tech)
    advance(page)
    expect(page.get_by_role("heading", name="准备办理资料")).to_be_visible()
    attachments = [
        ("developmentProof", "开发方式：委托开发"),
        ("license", "授权范围：代办并代领"),
        ("succession", "权利取得方式：受让"),
    ]
    for i, (key, line) in enumerate(attachments):
        files[key] = (f"演练依据{i + 1}.txt", ("名称：青竹\n权利人：青竹工作室\n" + line).encode())
    for key, pair in files.items():
        if key == "developmentProof":
            advance(page)
            expect(page.locator("#file-" + key)).to_be_focused()
            widths(page, "development-proof", False, center=page.locator("#file-" + key))
        feed_file(page.locator("#file-" + key), pair)
        expect(page.get_by_text(pair[0], exact=True)).to_be_visible(timeout=12000)
    button(page, "上一步").click()
    dev = page.locator("#field-development")
    dev.select_option("独立开发")
    confirm = page.get_by_role("dialog", name="更改资料选项")
    expect(confirm).to_contain_text("开发合同")
    button(confirm, "保留内容").click()
    expect(dev).to_have_value("委托开发")
    dev.select_option("独立开发")
    button(confirm, "确认移除").click()
    expect(confirm).to_have_count(0)
    expect(dev).to_have_value("独立开发")
    draft = portal.call("me/requests/" + rid, account="甲")["draft"]
    assert {f["slot"] for f in draft["files"]} == set(files) - {"developmentProof"}
    dev.select_option("委托开发")
    advance(page)
    feed_file(page.locator("#file-developmentProof"), files["developmentProof"])
    expect(page.get_by_text(files["developmentProof"][0], exact=True)).to_be_visible()
    advance(page)
    expect(page.get_by_role("heading", name="确认本次需求")).to_be_visible()
    expect(page.locator(".review-lines")).not_to_contain_text("undefined")
    expect(page.locator(".review-lines")).to_contain_text("中国杭州")
    submit(page)
    wait_state(portal, rid, "case", page)
    open_order(ops, url, rid)
    ops.locator(".filing summary").click()
    expect(ops.locator(".filing")).to_contain_text("仅有部分权利")
    expect(ops.locator(".filing")).to_contain_text("继受取得")
    expect(ops.locator(".filing")).not_to_contain_text("源程序总行数")
    detail = portal.call("me/requests/" + rid, account="甲")
    assert not {"draft", "results", "filing"} & set(detail)
    assert "权利" not in str(detail) and "Python" not in str(detail)
    event(ops, "已提交")
    ops.get_by_role("combobox", name="办理事件").select_option(label="要求补正")
    box = ops.locator(".correction-notice")
    expect(box).to_contain_text("72 小时")
    expect(box).to_contain_text("发出补正通知之日起 30 日内")
    box.get_by_label("指定补正材料").select_option("license")
    due = (datetime.now(BEIJING) + timedelta(days=26)).replace(
        hour=16, minute=10, second=0, microsecond=0
    )
    date_input = box.get_by_label("通知截止时间")
    date_input.fill(due.strftime("%Y-%m-%dT%H:%M"))
    button(ops, "载入本机合成样例").click()
    comparison = ops.locator(".case-panel .comparison")
    expect(comparison).to_contain_text("截止时间")
    expect(comparison).to_contain_text(due.isoformat(timespec="minutes"))
    checked = ops.get_by_role("checkbox", name=re.compile("已核对原件"))
    checked.check()
    box.get_by_label("指定补正材料").select_option("program")
    expect(checked).not_to_be_checked()
    expect(comparison).to_contain_text("不符")
    box.get_by_label("指定补正材料").select_option("license")
    expect(comparison).not_to_contain_text("不符")
    widths(ops, "correction-notice", False, center=box)
    checked.check()
    ops.get_by_label("操作原因").fill("核对演练补正通知的截止时间和文件")
    button(ops, "核验并记录回执").click()
    wait_state(portal, rid, "waiting", page)
    task = portal.call("me/requests/" + rid, account="甲")["task"]
    assert task["slot"] == "license" and task["due"] == int(due.timestamp()) * 1000
    page.reload()
    task_box = page.locator(".task-box")
    expect(task_box).to_contain_text("北京时间 " + due.strftime("%Y/%m/%d %H:%M"))
    expect(task_box).to_contain_text("原软件权利人许可证明")
    expect(page.locator("input[type=file]")).to_have_count(1)
    widths(page, "correction-task", False, center=task_box)
    feed_file(page.locator("#file-license"), files["license"])
    button(page, "提交指定补件").click()
    expect(task_box).to_have_count(0)
    row = wait_state(portal, rid, "case", page)
    assert row["version"] == 2 and row["runs"][0]["evidence"]["inputVersion"] == 2
    return {
        "service": "software",
        "filing": True,
        "noticeDeadline": True,
        "discardConfirmed": True,
        "conditionalProof": len(attachments),
        "keys": sorted(detail),
    }


def suite(url, cfg):
    ART.mkdir(parents=True, exist_ok=True)
    portal = Portal(url)
    errors = []
    completed = []
    with browser() as b:

        def new(w):
            page = b.new_page(viewport={"width": w, "height": 900}, locale="zh-CN")
            page.on("pageerror", lambda error: errors.append(str(error)[:120]))
            page.set_default_timeout(9000)
            return page

        user, other, ops = new(390), new(360), new(1440)
        try:
            login(user, url + "/me")
            login(other, url + "/me", "乙")
            login(ops, url + "/ops/", "管理员")
            widths(other, "empty")
            public(user, url)
            for key, inputs, name, w in [
                ("manual", samples.manual(), "manual", 390),
                ("software", samples.registration(), "software", 1440),
                ("software", samples.registration(), "rejected", 390),
                ("works", samples.registration("美术", True), "art", 360),
                ("works", samples.registration("小说"), "novel", 768),
                ("works", samples.registration("剧本"), "script", 1440),
                ("acceptance", samples.acceptance(), "acceptance", 390),
                ("app", samples.market(), "markets", 1440),
                ("pilot", samples.pilot(), "tasks", 360),
                ("pilot", samples.pilot("库存管理"), "stock", 768),
                ("pilot", samples.pilot("客户跟进"), "leads", 1440),
            ]:
                print("browser", name, flush=True)
                resize(user, w)
                result = capture_order(
                    portal, user, ops, url, key, *inputs, case=name, missing=key == "manual", other=other
                )
                completed.append(result)
            completed.append(ordered_manual(portal, user, ops, url))
            additional(portal, user, ops, url, completed, cfg)
            consultation_topics(b, ops, url)
            completed.append(document_limits(portal, user, url))
            completed.append(pilot_quote(portal, user, ops, url))
            completed.append(filing_fields(portal, user, ops, url))
            assert not errors, errors
        except Exception:
            for i, p in enumerate((user, other, ops)):
                p.screenshot(
                    path=ART / f"failure-{i}.png", mask=[p.locator("[data-secret],.demo-code,input")]
                )
            raise
    (ART / "fields.json").write_text(json.dumps(completed, ensure_ascii=False, indent=2), "utf8")
    for name in ["input", "attachments", "ready", "review", "dashboard", "recovery", "deploy"]:
        files = sorted(
            ART.glob("*-" + name + ".png"),
            key=lambda p: (p.stem.split("-", 1)[1], int(p.stem.split("-")[0])),
        )
        if files:
            grid(files, ART / ("contact-" + name + ".jpg"), w=330, h=360, cols=4)
    grid(
        [
            ART / f"motion-{name}-{frame}.png"
            for name in ["hero", "step", "timeline", "drawer"]
            for frame in ["start", "middle", "end"]
        ],
        ART / "motion.jpg",
        w=490,
        h=390,
        cols=3,
    )


def verify_deployment(engine, data, name):
    from services.production.pilot import verify_app

    with ZipFile(BytesIO(data)) as archive:
        files = {f: archive.read(f) for f in archive.namelist()}

    def check(url, keys):
        web = engine.new_page(locale="zh-CN", viewport={"width": 390, "height": 844})
        web.set_default_timeout(5000)
        try:
            for role in ("只读成员", "管理员"):
                web.goto(url)
                expect(web.locator("#domain")).not_to_be_empty()
                web.get_by_label("访问口令").fill(keys[role])
                button(web, "进入工作台").click()
                expect(web.get_by_text("演练记录", exact=True)).to_be_visible()
                if role == "只读成员":
                    assert not button(web, "编辑").count()
                else:
                    button(web, "编辑").click()
                    expect(web.locator("input[name=title]")).to_have_value("演练记录")
                    button(web, "保存记录").click()
                    expect(web.get_by_text("已保存")).to_be_visible()
                    web.get_by_label("关键词搜索").fill("无匹配内容")
                    expect(web.get_by_text("暂无匹配记录")).to_be_visible()
                    web.get_by_label("关键词搜索").clear()
                    widths(web, name + "-deploy")
        finally:
            web.close()

    assert verify_app(files, check)["restart"]


def weak_network(portal, page, ops, url):
    print("browser weak network, motion, keyboard", flush=True)
    order = portal.order()
    resize(page, 360)
    page.goto(url + "/claim")
    entry = page.get_by_label("店铺服务码")
    entry.fill(order["code"])
    page.route("**/api/claims/check", lambda r: r.abort(), times=1)
    entry.press("Enter")
    expect(page.get_by_role("alert")).to_contain_text("连接中断")
    assert entry.input_value() == order["code"]
    widths(page, "network-recovery")
    entry.press("Enter")
    expect(page.locator("#verified")).to_be_focused()
    seen = []

    def slow(route):
        seen.append(route.request.method)
        time.sleep(0.65)
        route.continue_()

    page.route("**/api/claims", slow)
    # Keep interception stable until the next document has loaded its initial draft.
    with page.expect_response("**/api/me/requests/SR-*") as detail:
        button(page, "确认使用").evaluate("b=>{b.click();b.click();b.click()}")
        page.wait_for_url("**/me/SR-*")
    rid = page.url.rsplit("/", 1)[1]
    assert detail.value.status == 200 and detail.value.json()["id"] == rid
    expect(page.get_by_role("heading", name="填写基本信息")).to_be_focused()
    page.unroute("**/api/claims", slow)
    assert seen == ["POST"]
    title = "青竹跨地区项目协同管理与进度统计服务平台特别演练版本"
    page.route("**/api/requests/*/draft", lambda r: r.abort(), times=1)
    page.get_by_label("软件名称").fill(title)
    expect(page.get_by_text("未保存", exact=True)).to_be_visible()
    widths(page, "draft-recovery")
    button(page, "重试").click()
    expect(page.get_by_text("已保存", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_label("软件名称")).to_have_value(title)
    page.get_by_label("版本号").fill("V1.0")
    page.get_by_label("使用角色").fill("项目管理员")
    page.get_by_label("资料方式").select_option("自有测试站")

    def proceed():
        advance(page)
        expect(page.get_by_role("heading", name="准备办理资料")).to_be_focused()

    animation(page, ".form-panel>.enter", proceed, "step")
    button(page, "上一步").click()
    expect(page.get_by_label("软件名称")).to_have_value(title)
    page.emulate_media(reduced_motion="reduce")
    proceed()
    assert page.locator(".form-panel>.enter").evaluate("e=>!e.getAnimations().length")
    advance(page)
    expect(page.get_by_role("heading", name="确认本次需求")).to_be_visible()
    widths(page, "long-confirm")
    page.emulate_media(reduced_motion="no-preference")
    page.get_by_role("checkbox", name=re.compile("我确认信息真实")).check()
    seen.clear()
    page.route("**/api/requests/*/submit", slow)
    button(page, "提交需求").click()
    button(page, "确认提交").evaluate("b=>{b.click();b.click()}")
    expect(page.get_by_role("heading", name="办理记录")).to_be_visible()
    page.unroute("**/api/requests/*/submit", slow)
    assert seen == ["POST"]
    wait_state(portal, rid, "review", page)
    page.reload()
    expect(page.get_by_role("heading", name="办理中", exact=True)).to_be_visible()
    assert not page.locator(".current.enter").count()
    ops.goto(url + "/ops/")
    ops.get_by_label("选择套餐").select_option("manual")
    target = button(ops, "查看 " + rid)
    target.focus()
    scroll = ops.evaluate("scrollY")

    def drawer():
        ops.keyboard.press("Enter")
        expect(ops.get_by_role("dialog", name="需求详情").get_by_text(rid, exact=True)).to_be_visible()

    animation(ops, ".drawer", drawer, "drawer")
    ops.keyboard.press("Escape")
    expect(target).to_be_focused()
    assert ops.evaluate("scrollY") == scroll
    expect(ops.get_by_label("选择套餐")).to_have_value("manual")
    ops.emulate_media(reduced_motion="reduce")
    drawer()
    assert ops.locator(".drawer").evaluate("e=>!e.getAnimations().length")
    approval(ops, "暂停接管")
    expect(button(ops, "重跑任务")).to_be_visible()
    approval(ops, "重跑任务")
    wait_state(portal, rid, "review", page)
    open_order(ops, url, rid)
    ops.emulate_media(reduced_motion="no-preference")

    def deliver():
        approval(ops, "质检放行")
        button(page, "刷新进度").click()
        expect(page.get_by_text("最终结果", exact=True)).to_be_visible()
        page.locator(".current").scroll_into_view_if_needed()

    animation(page, ".current.enter", deliver, "timeline")
    page.reload()
    expect(page.get_by_text("最终结果", exact=True)).to_be_visible()
    assert not page.locator(".current.enter").count()
    page.route("**/api/me/requests/*", lambda r: r.abort(), times=1)
    button(page, "刷新进度").click()
    expect(page.get_by_role("alert")).to_be_visible()
    assert not button(page, "领取文件").count()
    button(page, "重试").click()
    expect(button(page, "领取文件")).to_have_count(2)
    return {
        "id": rid,
        "claimPosts": 1,
        "submitPosts": 1,
        "service": "manual",
        "state": "ready",
        "recovery": "slow-network",
    }


def incident(portal, page, ops, url, cfg):
    from services.db import Database
    from services.workflows.engine import maintenance

    print("browser incident", flush=True)
    resize(page, 390)
    page.goto(url + "/claim")
    rid = claim(page, portal.order()["code"])
    fields, files = samples.manual()
    files["screen2"] = ("重复页.png", files["screen1"][1])
    fill(page, fields, files)
    submit(page)
    wait_state(portal, rid, "exception", page)
    open_order(ops, url, rid)
    expect(ops.get_by_text("截图缺失或重复", exact=True).first).to_be_visible()
    widths(ops, "incident-recovery", False)

    def request_replacement():
        approval(
            ops,
            "发起待办",
            prepare=lambda dialog: dialog.get_by_label("指定事项").select_option("screen2"),
        )

    request_replacement()
    db = Database(cfg)
    with db.tx() as t:
        t.execute("UPDATE tasks SET due=0 WHERE request_id=? AND state='pending'", (rid,))
    maintenance(db)
    page.reload()
    expect(page.get_by_text(re.compile("待办已过期"))).to_be_visible()
    assert page.locator("input[type=file]").count() == 0
    widths(page, "expired-recovery")
    open_order(ops, url, rid)
    request_replacement()
    page.reload()
    upload = page.locator("#file-screen2")
    feed_file(upload, ("补正第二项.png", samples.picture(2)))
    button(page, "提交指定补件").click()
    wait_state(portal, rid, "review", page)
    open_order(ops, url, rid)
    approval(ops, "质检放行")
    page.reload()
    expect(button(page, "领取文件")).to_have_count(2)
    return {
        "id": rid,
        "service": "manual",
        "state": "ready",
        "recovery": "duplicate-image; expired-task; renewed",
    }


def orders(portal, page, ops, url):
    print("browser finance", flush=True)
    ops.goto(url + "/ops/orders")
    button(ops, "导入订单").click()
    child = ops.get_by_label("外部子单号").input_value()
    ops.get_by_label("交易对象").select_option("甲")
    ops.get_by_label("操作原因").fill("对照店铺演练流水")
    widths(ops, "import", False)
    button(ops, "确认核单并生成服务码").click()
    code = ops.locator("[data-secret]").inner_text()
    button(ops, "完成").click()
    ops.get_by_label("搜索子单").fill(child)
    approval(ops, "作废")
    expect(ops.get_by_text("已作废", exact=True)).to_be_visible()
    portal.call("claims/check", {"code": code}, "甲", 404)
    approval(ops, "重发")
    new = ops.locator("[data-secret]").inner_text()
    assert new != code
    button(ops, "完成").click()
    page.goto(url + "/claim")
    rid = claim(page, new)
    button(ops, "退款冻结").click()
    ops.get_by_label("操作原因").fill("已核对演练子单全额退款")
    widths(ops, "refund-confirm", False)
    button(ops, "确认退款冻结").click()
    expect(ops.get_by_text("已退款", exact=True)).to_be_visible()
    widths(ops, "orders-dashboard")
    page.reload()
    expect(page.get_by_role("heading", name="退款关闭")).to_be_visible()
    widths(page, "refund-recovery")
    return {"id": rid, "service": "manual", "state": "refunded", "recovery": "void; reissue; refund"}


def marketing(page, ops, url):
    print("browser marketing", flush=True)
    page.goto(url + "/preferences")
    subscription = page.get_by_label("接收营销推广")
    subscription.check()
    expect(page.get_by_text("设置已保存")).to_be_visible()
    widths(page, "consents")
    subscription.uncheck()
    expect(subscription).not_to_be_checked()
    expect(subscription).to_be_enabled()
    ops.goto(url + "/ops/campaigns")
    approval(ops, "生成三类素材")
    expect(button(ops, "内容预审")).to_have_count(3)
    assert not button(ops, "计划发布").count()
    approval(ops, "内容预审", within=ops.locator("article").first)
    expect(button(ops, "计划发布")).to_be_visible()
    widths(ops, "materials-dashboard")
    approval(ops, "计划发布")
    expect(ops.get_by_text("已确认发布", exact=True)).to_be_visible(timeout=18500)
    page.goto(url + "/")
    expect(page.get_by_role("heading", name="服务指南")).to_be_visible()
    page.locator(".guides summary").click()
    widths(page, "published")
    title = page.locator(".guides summary").inner_text().split("　")[0]
    page.get_by_role("link", name="去做资料自查").click()
    expect(page.get_by_role("heading", name="免费资料自查")).to_be_visible()
    checks = page.locator(".check-list input")
    expect(checks).to_have_count(3)
    for check in checks.all():
        check.check()
    button(page, "查看自查结果").click()
    button(page, "前往演练店铺").click()
    expect(page.get_by_role("heading", name="演练店铺", exact=True)).to_be_visible()
    ops.goto(url + "/ops/funnel")
    source = ops.locator("section").filter(has=ops.locator(".funnel-source")).filter(has_text=title)
    expect(source.get_by_text("已确认发布", exact=True)).to_be_visible()
    expect(source.locator("dd")).to_have_text(["1", "1", "0", "1", "0", "0", "0", "0"])
    widths(ops, "attribution", False, center=source)
    ops.goto(url + "/ops/campaigns")
    button(ops, "发布日历").click()
    approval(ops, "撤回")
    expect(ops.get_by_text("已撤回", exact=True)).to_be_visible()
    page.goto(url + "/")
    expect(page.get_by_role("heading", name="软件操作说明书")).to_be_visible()
    assert page.locator(".guides summary").count() == 0
    button(ops, "素材库").click()
    approval(ops, "计划发布", prepare=lambda d: d.get_by_label("发布渠道").select_option("图文平台"))
    expect(ops.get_by_text("待导出", exact=True)).to_be_visible()
    with ops.expect_download() as pending:
        button(ops, "导出").click()
    exported = json.loads(pending.value.path().read_text("utf8"))
    assert exported["material"]["approved_by"] == "管理员"
    widths(ops, "calendar-dashboard")
    for tab, name in [("渠道权限", "channels"), ("售前转接", "leads")]:
        button(ops, tab).click()
        widths(ops, name + "-dashboard")
    approval(ops, "结束核对")
    expect(ops.get_by_text("人工已核对", exact=True)).to_be_visible()
    expect(button(ops, "结束核对")).to_have_count(0)


def consultation_topics(engine, ops, url):
    """Separate anonymous browser contexts, never an order or a marketing subscription."""
    ops.goto(url + "/ops/campaigns")
    button(ops, "咨询选题").click()
    service = ops.get_by_role("region", name="软件著作权登记", exact=True)
    entry = service.get_by_role("listitem").filter(has_text="最终会拿到什么")
    approval(ops, "暂停拟稿", within=service)
    expect(button(service, "恢复拟稿")).to_be_visible()
    for i in range(3):
        anon = engine.new_page(
            viewport={"width": 390 if i == 0 else 1440, "height": 900}, locale="zh-CN"
        )
        try:
            anon.goto(url + "/consult?service=software")
            expect(anon.get_by_label("服务类别")).to_have_value("software")
            question = button(anon, "最终会拿到什么")
            if not i:
                anon.emulate_media(reduced_motion="reduce")
                question.press("Space")
                expect(question).to_have_attribute("aria-pressed", "true")
                assert anon.locator(".quick-questions .enter").evaluate("e=>!e.getAnimations().length")
                anon.get_by_label("想了解什么（选填）").fill("想了解资料")
                expect(question).to_have_attribute("aria-pressed", "false")
                question.click()
                button(anon, "办理前需要准备什么").click()
                button(anon, "办理前需要准备什么").click()
                expect(anon.get_by_label("想了解什么（选填）")).to_have_value("想了解资料")
                anon.emulate_media(reduced_motion="no-preference")
                widths(anon, "quick-question", center=question)
            question.click()
            expect(anon.get_by_label("想了解什么（选填）")).to_have_value("最终会拿到什么")
            if not i:
                widths(anon, "quick-selected", center=question)
            else:
                ys = anon.locator(".quick-questions button svg:first-child").evaluate_all(
                    "els=>els.map(e=>e.getBoundingClientRect().top)"
                )
                assert len(ys) == 3 and max(ys) - min(ys) < 1
            button(anon, "查询套餐").click()
            expect(anon.locator(".quick-answer h3")).to_have_text("办理结果")
            expect(anon.get_by_role("heading", name="软件著作权登记", exact=True)).to_be_focused()
            if not i:
                widths(anon, "quick-quote")
                button(anon, "重新咨询").click()
                expect(anon.get_by_label("想了解什么（选填）")).to_be_focused()
                button(anon, "查询套餐").click()
                expect(anon.locator(".quick-answer h3")).to_have_text("办理结果")
        finally:
            anon.close()
    button(ops, "刷新").click()
    expect(entry).to_contain_text("3 次")
    expect(entry).to_contain_text("暂停生成")
    approval(ops, "恢复拟稿", within=service)
    drafts = button(entry, "查看 3 份素材")
    expect(drafts).to_be_visible(timeout=20000)
    widths(ops, "topics-dashboard", False, center=service)
    drafts.click()
    expect(ops.get_by_role("heading", name="软著登记 · 最终会拿到什么", exact=True)).to_be_focused()
    expect(ops.locator("article")).to_have_count(3)
    expect(ops.get_by_text("自动拟稿 · 生成时收到 3 次匿名选择", exact=True)).to_have_count(3)
    assert not button(ops, "计划发布").count()
    widths(ops, "topic-drafts", False, center=ops.locator("article").first)
    button(ops, "全部素材").click()
    expect(button(ops, "生成三类素材")).to_be_visible()


def additional(portal, page, ops, url, completed, cfg):
    completed.append(weak_network(portal, page, ops, url))
    completed.append(incident(portal, page, ops, url, cfg))
    completed.append(orders(portal, page, ops, url))
    dashboards(page, ops, url, completed)
    completed.append(receipts(portal, page, ops, url, cfg))


def receipts(portal, page, ops, url, cfg):
    """Only this new, disposable fixture simulates receipt permissions. No transport exists."""
    from services.api.trade import Trade, record
    from services.db import Database, now, uid

    print("browser inbox and disputed receipts", flush=True)
    page.goto(url + "/me")
    page.locator(".notices summary").click()
    expect(page.locator(".notices a").first).to_be_visible()
    widths(page, "notices-dashboard", False, center=page.locator(".notices a").first)
    db = Database(cfg)
    child = uid("STORE-")
    with db.tx() as t:
        t.execute("UPDATE packages SET dispatch=1 WHERE id='manual'")
        item = Trade(shop="demo-shop", event=child, child=child, sku="WEB-01", amount=19900, buyer="甲")
        right = record(t, item, "demo-shop", "隔离回执演练", automatic=True)["items"][0]["right"]
        t.execute("UPDATE dispatches SET state='unknown' WHERE right_id=?", (right,))
        t.ticket(right, "发码状态待核对", "finance")
    ops.goto(url + "/ops/orders")
    ops.get_by_label("搜索子单").fill(child)
    expect(button(ops, "核对发码回执")).to_be_visible()
    assert not button(ops, "重发").count() and not button(ops, "作废").count()

    def finance(dialog):
        dialog.get_by_label("原发送结果").select_option("confirmed")
        dialog.get_by_label("演练回执号").fill("DEMO-confirmed-order")
        dialog.get_by_role("checkbox").check()
        widths(ops, "dispatch-dashboard", False)

    approval(ops, "核对发码回执", prepare=finance)
    expect(ops.get_by_text("已确认", exact=True)).to_be_visible()
    assert len(portal.call("me/dispatches", account="甲")) == 1
    assert not portal.call("me/dispatches", account="乙")
    page.reload()
    button(page, "读取店铺服务码").click()
    expect(page.get_by_label("店铺服务码")).to_have_value(re.compile("^YZ-"))
    button(page, "核对套餐").click()
    button(page, "确认使用").click()
    page.wait_for_url("**/me/SR-*")
    rid = page.url.rsplit("/", 1)[1]
    assert not portal.call("me/dispatches", account="甲")
    m = portal.call("ops/materials", {"service": "app", "source": "scope", "reason": "渠道回执演练"})[0]
    portal.call("ops/materials/" + m["id"] + "/approve", {"reason": "核对演练依据"})
    pub = portal.call(
        "ops/publications",
        {"material": m["id"], "channel": "短视频平台", "due": now(), "reason": "未授权默认导出"},
    )
    assert pub["state"] == "export"
    with db.tx() as t:
        t.execute("UPDATE channels SET enabled=1,permitted='仅演练回执' WHERE id='短视频平台'")
        t.execute("UPDATE publications SET state='unknown',sent=? WHERE id=?", (now(), pub["id"]))
    ops.goto(url + "/ops/campaigns")
    button(ops, "发布日历").click()

    def confirm(dialog):
        dialog.get_by_label("发布结果").select_option("published")
        dialog.get_by_label("演练回执号").fill("DEMO-material")
        dialog.get_by_role("checkbox").check()
        widths(ops, "publication-dashboard", False)

    approval(ops, "核对发布回执", prepare=confirm)
    row = ops.locator("article").filter(has_text="DEMO-material")
    expect(row.get_by_text("已确认发布", exact=True)).to_be_visible()
    assert not button(row, "撤回").count()
    return {
        "id": rid,
        "service": "manual",
        "state": "draft",
        "checks": ["inbox", "dispatchLookup", "publicationLookup", "noResend"],
    }


def dashboards(page, ops, url, completed):
    marketing(page, ops, url)
    for path, title in [
        ("", "办理队列"),
        ("rules", "机构规则版本"),
        ("funnel", "获客漏斗"),
        ("monitor", "运行与审计"),
        ("settings", "权限与开关"),
        ("tickets", "异常工单"),
        ("help", "处理指引"),
        ("business", "经营分析"),
    ]:
        print("browser dashboard", path, flush=True)
        ops.goto(url + "/ops/" + path)
        expect(ops.get_by_role("heading", name=title, exact=True)).to_be_visible()
        if path == "help":
            expect(ops.locator(".guide-topic")).to_have_count(8)
            ops.get_by_label("搜索指引").fill("登记回执冲突")
            ops.locator(".guide-topic summary").click()
            expect(ops.get_by_text(re.compile("按原办件号查询"))).to_be_visible()
        if path == "business":
            expect(ops.get_by_text("没有匹配的付费样本")).to_be_visible()
            ops.get_by_label("仅看演练数据").check()
            expect(ops.get_by_text("单均净贡献").first).to_be_visible()
        assert not ops.get_by_role("alert").count()
        widths(ops, (path or "queue") + "-dashboard", path != "monitor")
        if path == "help":
            ops.get_by_role("link", name="打开办理队列").click()
            expect(ops.get_by_role("heading", name="办理队列", exact=True)).to_be_visible()
    page.goto(url + "/missing-page")
    expect(page.get_by_role("heading", name="当前页面不存在")).to_be_visible()
    widths(page, "not-found")
    page.goto(url + "/me")
    expect(page.locator(".request-list")).to_be_visible()
    widths(page, "my-requests")
    checked = ops.context.browser.new_page(locale="zh-CN")
    try:
        login(checked, url + "/ops/", "客服")
        open_order(checked, url, completed[0]["id"])
        assert not button(checked, "质检放行").count()
        assert not checked.get_by_text("核验文件", exact=True).count()
        widths(checked, "support", False)
    finally:
        checked.close()
    finance = ops.context.browser.new_page(locale="zh-CN")
    try:
        login(finance, url + "/ops/business", "财务")
        finance.goto(url + "/ops/business")
        finance.get_by_label("仅看演练数据").check()
        incident_id = next(c["id"] for c in completed if "duplicate-image" in c.get("recovery", ""))
        finance.get_by_role("link", name=incident_id, exact=True).click()
        expect(finance.get_by_label("搜索子单")).to_have_value(incident_id)
        expect(finance.locator(".ledger")).to_have_count(1)
        expect(finance.locator(".ledger")).to_contain_text(incident_id)
        assert not finance.get_by_role("link", name="办理队列").count()
        widths(finance, "finance-focus", False)
    finally:
        finance.close()


if __name__ == "__main__":
    from infra.verify import isolated

    with isolated() as (url, cfg):
        suite(url, cfg)
