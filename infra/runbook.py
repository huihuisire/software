"""Create the offline guide and check the operations navigation and API contracts."""

import json

from services.api.app import ROUTERS
from services.catalog import ACCOUNTS
from services.config import ROOT

TARGET = ROOT / "docs/05-运营处理指引.md"


def render():
    api = {
        method + " " + route.path
        for module in ROUTERS
        for route in module.router.routes
        for method in route.methods
    }
    location = ROOT / "apps/ops"
    ui = "\n".join(p.read_text("utf8") for p in location.glob("*.tsx") if p.name != "Handbook.tsx")
    navigation = (location / "Workspace.tsx").read_text("utf8")
    guides = json.loads((ROOT / "packages/contracts/runbook.json").read_text("utf8"))
    lines = [
        "# 页舟运营处理指引",
        "",
        "登录运营台后打开「处理指引」。管理员可以查看全部八类操作，其他岗位只显示职责范围内的指引。每次敏感操作需核实对象、影响并填原因，避免在原因中填写口令或客户材料。",
        "",
        "内容来自 `packages/contracts/runbook.json`。运行 `uv run python -m infra.runbook` 检查页面入口、动作名称和接口后生成此文件。",
        "",
    ]
    for item in guides:
        if item["action"] not in ui or item["place"] not in navigation or item["route"] not in api:
            raise RuntimeError("运营指引与代码不一致 " + item["title"])
        roles = "、".join(
            account for account, role in ACCOUNTS.items() if role in item["roles"] or role == "admin"
        )
        lines.extend(
            [
                "## " + item["title"],
                "",
                roles + "可在「" + item["place"] + "」办理。入口 `/ops/" + item["path"] + "`。",
                "",
            ]
        )
        for number, step in enumerate(item["steps"], 1):
            lines.append(f"{number}. {step}")
        route = item["route"].replace(" /", " /api/")
        lines.extend(["", "> " + item["stop"], "", f"关键接口 `{route}`。", ""])
    return "\n".join(lines)


if __name__ == "__main__":
    TARGET.write_text(render(), encoding="utf8", newline="\n")
