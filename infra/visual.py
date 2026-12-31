"""Browser layout probes and contact sheets for the review archive."""

import json

from PIL import Image, ImageColor, ImageDraw

from services.config import ROOT
from services.runner.browser import browser

OUT = ROOT / "output/playwright"
WIDTHS = (360, 390, 768, 1440)


def luminance(css):
    def channel(value):
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = map(channel, ImageColor.getrgb(css))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def palette(page):
    # Measure live values of the shared UI tokens after the stylesheet loads.
    pairs = [
        (fg, bg) for fg in ("ink", "text", "muted", "brand", "primary") for bg in ("paper", "bg", "soft")
    ]
    pairs.extend(
        [("jade", "mint"), ("amber", "sand"), ("red", "blush"), ("paper", "hover"), ("paper", "primary")]
    )
    values = page.evaluate(
        """names=>Object.fromEntries(names.map(k=>[
      k,getComputedStyle(document.documentElement).getPropertyValue('--'+k).trim()
    ]))""",
        sorted({v for pair in pairs for v in pair}),
    )
    ratios = {}
    for fg, bg in pairs:
        light, dark = sorted((luminance(values[fg]), luminance(values[bg])), reverse=True)
        ratio = (light + 0.05) / (dark + 0.05)
        assert ratio >= 4.5, (fg, bg, ratio)
        ratios[f"{fg}/{bg}"] = round(ratio, 3)
    return {
        "scope": "共享基础文字和状态标签的颜色变量，不含禁用态、插图或抗锯齿像素。",
        "colors": values,
        "ratios": ratios,
    }


def shot(page, root, suffix, full=True):
    root.mkdir(exist_ok=True, parents=True)
    width = page.viewport_size["width"]
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(275)
    file = root / f"{width}-{suffix}.png"
    page.screenshot(
        path=file,
        full_page=full,
        animations="disabled",
        mask=[
            page.locator("[data-secret]:not(:placeholder-shown),.demo-code,input[type=password],#otp")
        ],
    )
    overflow = page.evaluate("""()=>[...document.querySelectorAll('body *:not(svg *)')].filter(e=>{
      let r=e.getBoundingClientRect();return (r.left < -1 || r.right>innerWidth+1)&&r.width>0
      && !e.closest('[hidden]')&&!e.closest('.scrollable')
    }).map(el=>el.tagName+' '+el.className).slice(0,6)""")
    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth"), (file, overflow)
    if width <= 390:
        small = page.locator(
            ".btn,.icon-button,.file-area,.queue-row:not(.queue-head),[role=tab],select"
        ).evaluate_all(
            """els=>els.filter(e=>{const r=e.getBoundingClientRect();return r.width && (r.width<43.99 || r.height<43.99)})
              .map(e=>[e.tagName,e.className,e.clientWidth,e.clientHeight])"""
        )
        assert not small, (file, small)
    return file


def grid(files, target, w=400, h=460, cols=4):
    files = list(files)
    target.parent.mkdir(exist_ok=True, parents=True)
    result = Image.new("RGB", (cols * w, ((len(files) + cols - 1) // cols) * h), "#dae0ea")
    draw = ImageDraw.Draw(result)
    for i, f in enumerate(files):
        x, y = i % cols * w, i // cols * h
        draw.text((x + 8, y + 4), f.stem, fill="#132141")
        with Image.open(f) as im:
            im.thumbnail((w - 4, h - 22))
            result.paste(im, (x + (w - im.width) // 2, y + 20))
    result.save(target)


def baseline(url):
    root = OUT / "baseline"
    root.mkdir(exist_ok=True, parents=True)
    files = []
    with browser() as b:
        for w in WIDTHS:
            page = b.new_page(viewport={"width": w, "height": 900}, locale="zh-CN")
            page.goto(url)
            tabs = page.get_by_role("tab")
            assert tabs.count() == 5
            if w == WIDTHS[0]:
                (OUT / "contrast.json").write_text(
                    json.dumps(palette(page), ensure_ascii=False, indent=2), encoding="utf8"
                )
            tabs.first.focus()
            for n in range(5):
                if n:
                    page.keyboard.press("ArrowRight")
                assert tabs.nth(n).evaluate("e=>e===document.activeElement && e.ariaSelected==='true'")
                files.append(shot(page, root, f"service-{n + 1}"))
            page.keyboard.press("Home")
            page.emulate_media(reduced_motion="reduce")
            page.keyboard.press("ArrowRight")
            assert page.locator(".art").evaluate("e=>getComputedStyle(e).animationName") == "none"
            shot(page, root, "reduced")
            page.close()
    grid(files, OUT / "baseline.png", w=320, h=400, cols=5)


if __name__ == "__main__":
    baseline("http://127.0.0.1:8321/")
