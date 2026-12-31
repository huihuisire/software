"""Closed vocabulary generation from the approved service catalog, never order data."""

import json
import re

from services.catalog import CATALOG
from services.config import ROOT
from services.security import check, sensitive

SOURCES = json.loads((ROOT / "packages/contracts/topics.json").read_text("utf8"))


def check_copy(text):
    check(
        "AI 辅助整理" in text
        and not sensitive(text)
        and not re.search(
            r"保证|包过|绝对|百分之百|100%|永久|官方规定|政策|一定成功|最优|全网第一|1[3-9]\d{9}|https?://|SR-[\da-f]+",
            text,
        ),
        "素材包含敏感信息、无依据承诺或缺少标识",
    )


def generate(key, source):
    p = CATALOG[key]
    question = SOURCES[source]
    items = p["materials"]
    intro = {
        "prepare": "先按清单准备资料，可以减少遗漏。",
        "scope": p["outcome"] + "。",
        "process": "从店铺取得服务码后，登录客户中心核对套餐，再提交需求。",
    }[source]
    heading = f"{p['name']}，{question}？"
    note = f"{p['limitation']}\n按本次购买的服务范围办理。\nAI 辅助整理"
    snippets = {
        "指南": intro
        + "\n\n准备清单\n"
        + "\n".join(f"{i}. {line}" for i, line in enumerate(items, 1))
        + "\n\n提交后，用同一账号进入「我的需求」查看进度。\n"
        + note,
        "图文文案": intro
        + "\n"
        + "\n".join(f"第 {i} 张图　{line}" for i, line in enumerate(items, 1))
        + "\n最后一张图　"
        + p["outcome"]
        + "\n"
        + note,
        "短视频脚本": "0–5 秒　镜头对准资料夹，旁白提问「"
        + question
        + "？」\n5–20 秒　逐项展示空白页签，旁白说「先准备"
        + "、".join(items)
        + "。」\n20–30 秒　画面切换到交付清单，旁白说「"
        + p["outcome"]
        + "。」\n片尾字幕　"
        + note,
    }
    for kind, body in snippets.items():
        check_copy(heading + body)
        yield {
            "kind": kind,
            "title": heading,
            "body": body,
            "basis": "常见问题「" + question + "」及演练套餐 " + p["sku"],
            "template": "demo-copy-1",
        }
