"""On-demand reading of the catalogue's public sources. No order or production context."""

import hashlib
import re
import time
import unicodedata
from urllib.parse import urljoin, urlsplit

import httpx
from playwright.sync_api import Error as BrowserError

from services.db import sha
from services.runner.browser import browser

# Adding a site or document host is an explicit review, independent of a link in a page.
PUBLISHERS = frozenset(
    {
        "openstd.samr.gov.cn",
        "jnggzy.jinan.gov.cn",
        "www.ncac.gov.cn",
        "www.ccopyright.com.cn",
        "www.depe.tsinghua.edu.cn",
        "www.law.tsinghua.edu.cn",
        "zscq.ujs.edu.cn",
        "jsgzw.jiangsu.gov.cn",
        "gjzwfw.www.gov.cn",
        "www.zqjcy.gov.cn",
        "www.jiangmen.gov.cn",
        "pdsbfx.zfcg.henan.gov.cn",
        "app.mi.com",
        "dev.mi.com",
        "developer.huawei.com",
    }
)
ATTACHMENTS = {
    "manual-jn": ("jnggzy.jinan.gov.cn", "/api-gateway/jpaas-web-server/front/document/download"),
    "acceptance-hn": ("pdsbfx.zfcg.henan.gov.cn", "/cmsweb35rc67w/henan/rootfiles/"),
}
HUAWEI_READS = {
    "/community/servlet/consumer/cn/documentPortal/" + op
    for op in ("getDocumentById", "getCatalogTree", "getNavigationAddress", "checkCenterGrayUser")
}


def host(url):
    parsed = urlsplit(url)
    if parsed.scheme == "https" and parsed.hostname == parsed.netloc:
        return parsed.hostname
    return None


def allowed(key, page, url, method, kind):
    origin, target = host(page), host(url)
    if origin not in PUBLISHERS or not target:
        return False
    if kind == "document":
        return method == "GET" and url == page.partition("#")[0]
    if kind not in ("script", "stylesheet", "xhr", "fetch"):
        return False
    if target == origin:
        return method == "GET"
    if key in ("mi-create", "mi-review"):
        return (
            method == "GET"
            and kind in ("script", "stylesheet")
            and target == "cdn.cnbj3-fusion.fds.api.mi-img.com"
        )
    return (
        key == "hw-apk"
        and target == "svc-drcn.developer.huawei.com"
        and method == "POST"
        and kind in ("xhr", "fetch")
        and urlsplit(url).path in HUAWEI_READS
    )


def normalized_text(key, text):
    body = unicodedata.normalize("NFC", " ".join(text.split()))
    # Ignore ONLY these numeric visitor counters. Application versions, status,
    # dates, numbers in the specification and even changes to labels still count.
    if key == "acceptance-hn":
        body = re.sub(
            r"((?:访问次数|今日本站访问人数|今日本站访问量|今日全站访问量|累计全站访问量)：)\d+",
            r"\1#",
            body,
        )
    elif key == "soft-thu":
        body = re.sub(r"(浏览量: )\d+", r"\1#", body, count=1)
    return body


def page_digest(key, text):
    return sha(normalized_text(key, text).encode())


def excerpt(body, start, stop):
    """Use literal, unique boundaries. Ambiguous or missing markers require review."""
    if body is None or body.count(start) != 1:
        return None
    offset = body.index(start)
    after = offset + len(start)
    if body.count(stop, after) != 1:
        return None
    return body[offset : body.index(stop, after)].strip()


def section_digests(key, text, sections):
    """Only digests and local labels leave the browser check, never publisher text."""
    body = normalized_text(key, text)
    results = {}
    for name, section in sections.items():
        area = excerpt(body, *section["within"]) if "within" in section else body
        part = excerpt(area, section["start"], section["stop"])
        results[name] = sha(part.encode()) if part else None
    return results


def attachment_digest(key, url, *, redirected=False):
    """Compare bytes only. Do not render, extract, execute or persist third-party files."""
    domain, prefix = ATTACHMENTS[key]
    path = urlsplit(url).path
    if redirected:
        valid = key == "manual-jn" and re.fullmatch(
            r"/cms_files/filemanager/[0-9]+/attach/[0-9]{6}/[0-9a-f]{32}\.docx", path
        )
    elif key == "manual-jn":
        valid = path == prefix
    else:
        valid = path.startswith(prefix) and re.fullmatch(
            r"[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9a-f]{32}\.pdf", path[len(prefix) :]
        )
    if host(url) != domain or not valid:
        raise ValueError("附件地址超出核对范围")
    size = 0
    digest = hashlib.sha256()
    with httpx.stream("GET", url, timeout=20, follow_redirects=False, trust_env=False) as response:
        if key == "manual-jn" and not redirected and response.status_code == 302:
            target = urljoin(url, response.headers.get("location", ""))
            return attachment_digest(key, target, redirected=True)
        if response.status_code != 200:
            raise ValueError("附件未能读取")
        for data in response.iter_bytes(65536):
            size += len(data)
            if size > 8 * 1024 * 1024:
                raise ValueError("附件超出读取范围")
            digest.update(data)
    return {"bytes": size, "sha256": digest.hexdigest()}


def attachments(page, key):
    if key not in ATTACHMENTS:
        return []
    selector = 'a[href$=".pdf"]' if key == "acceptance-hn" else 'a[href*="/document/download"]'
    links = page.locator(selector).evaluate_all("els => els.map(e => e.href)")
    if len(links) > 6:
        raise ValueError("附件列表需要人工核对")
    return [attachment_digest(key, url) for url in links]


def guide_html(url):
    """Beijing includes the full Q&A in its public HTML. Read only that document."""
    if host(url) != "gjzwfw.www.gov.cn" or not urlsplit(url).path.startswith("/fwmh/item/v3/"):
        raise ValueError("办事指南地址不在公开栏目内")
    body = bytearray()
    with httpx.stream("GET", url, timeout=20, follow_redirects=False, trust_env=False) as response:
        if (
            response.status_code != 200
            or response.headers.get("content-type", "").split(";")[0].strip().lower() != "text/html"
        ):
            raise ValueError("未能读取公开指南")
        for data in response.iter_bytes(65536):
            body.extend(data)
            if len(body) > 2 * 1024 * 1024:
                raise ValueError("指南超出读取范围")
    return body.decode("utf8")


def read_page(context, key, url, expected):
    def handle(route):
        request = route.request
        if not allowed(key, url, request.url, request.method, request.resource_type):
            return route.abort()
        try:
            response = route.fetch(max_redirects=0, timeout=15000)
            if not 300 <= response.status < 400:
                return route.fulfill(response=response)
        except BrowserError:
            pass
        return route.abort()

    context.route("**/*", (lambda route: route.abort()) if key == "works-bj" else handle)
    context.route_web_socket("**/*", lambda socket: socket.close())
    page = context.new_page()
    page.set_default_timeout(15000)
    if key == "works-bj":
        # Parse in an inert, detached document. Never navigate to an account widget.
        text = page.evaluate(
            """html => {
                const doc = new DOMParser().parseFromString(html, 'text/html');
                doc.querySelectorAll('script,style,noscript,template').forEach(n => n.remove());
                return doc.body.textContent;
            }""",
            guide_html(url),
        )
        if not text.strip():
            raise ValueError("未能读取公开指南")
        return page, text
    response = page.goto(url.partition("#")[0], wait_until="domcontentloaded", timeout=30000)
    if not response or response.status != 200:
        raise ValueError("未能读取原始页面")
    if key == "hw-apk":
        page.get_by_text("APK应用（手机）", exact=True).first.click()
    # Hydration can be asynchronous. Do not bless a loading shell as a new baseline.
    end = time.monotonic() + 9
    digest = None
    while True:
        text = page.locator("body").inner_text()
        current = page_digest(key, text)
        if (current == expected and current == digest) or time.monotonic() >= end:
            break
        digest = current
        page.wait_for_timeout(400)
    if not text.strip() or page.url.partition("#")[0] != url.partition("#")[0]:
        raise ValueError("页面空白或地址发生变化")
    return page, text


def observe(selected):
    with browser() as engine:
        for key, record in selected.items():
            # Beijing publishes its guidance as static HTML. Do not start its
            # interactive account / sign-in widgets for this public-text check.
            context = engine.new_context(
                locale="zh-CN",
                service_workers="block",
                accept_downloads=False,
                java_script_enabled=key != "works-bj",
            )
            try:
                result = {}
                page, text = read_page(context, key, record["url"], record["visibleDigest"])
                result["page"] = page_digest(key, text)
                result["sections"] = section_digests(key, text, record["sections"])
                result["attachments"] = attachments(page, key)
            except (BrowserError, httpx.HTTPError, ValueError):
                # Only report the failed stage. Exceptions can include temporary
                # download URLs, returned text or private browser details.
                pass
            finally:
                context.unroute_all(behavior="wait")
                context.close()
            yield key, result
