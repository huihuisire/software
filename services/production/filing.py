"""Internal comparison only. Never draw an official form or its signature page."""

import re
from itertools import islice

from services.catalog import active
from services.db import sha

# No cover stripping based on a filename or page count. Only an unambiguous,
# standalone table of contents after a short block of labelled metadata can
# set the first numbered line. Preserve that block verbatim for the reviewer.
CONTENTS = re.compile(r"(?m)^[ \t　]*目[ \t　]*录[ \t　]*\r?$")
LABEL = re.compile(r"(?:名称|软件全称|版本|权利人)[ \t　]*[:：].+")


def from_contents(text, archive):
    matches = list(islice(CONTENTS.finditer(text), 2))
    if len(matches) != 1 or matches[0].start() > 4096:
        return text, {"start": 1, "contents": False}
    prefix = text[: matches[0].start()]
    lines = prefix.splitlines()
    if any(line.strip() and not LABEL.fullmatch(line.strip()) for line in lines):
        return text, {"start": 1, "contents": False}
    position = {"start": len(lines) + 1, "contents": True}
    if prefix:
        raw = prefix.encode("utf8")
        name = "文档/目录前文字.txt"
        archive.writestr(name, raw)
        position["prefix"] = {"name": name, "digest": sha(raw)}
    return text[len(prefix) :], position


def review(job, index, archive):
    """Use only explicit draft values. The evidence carries labels, never the values."""
    software = job.service == "software"
    f = job.fields
    notes = []
    if f.get("published") == "已发表" and f["publishDate"] < f["finished"]:
        notes.append("首次发表早于完成日期，须核对是否为同一版本和同一作品。")
    if software:
        info = index["documentStart"]
        if info["contents"]:
            notes.append(f"文档从原文第 {info['start']} 行的目录起编，请核对目录与正文。")
        else:
            notes.append("无法唯一确认目录起点，完整保留输入并从首行核对。请核实目录和原始分页。")
        lines = index["collation"]["documents"][0]["lines"]
        if f.get("sourceSize") and int(f["sourceSize"]) != lines:
            notes.append("申报总行数与本次输入行数不同，核对完整源程序及统计范围。")
        if f.get("previousRegistration"):
            notes.append("已填前期版本原登记号，须核对原登记证书及变更、补充证明。")
        if f.get("development") == "其他":
            notes.append("开发方式待明确，核对实际开发事实与归属文件。")
        mandatory = [
            "核对官网最新申请表及其签章页。保持打印比例和版式，按要求签章并上传 PDF 扫描件。",
            "程序从正文起编，文档从目录起编。核对页眉、右上角页码与原始文件标识。",
            "以中心消息和正式补正通知为准。按发出日期核对期限，保留与首次申请一致的副本。",
            "核发后核对官方 PDF 原件、电子签章与文件完整性。内部记录不能代替验签。",
        ]
    else:
        mandatory = [
            "按受理机关核对本人身份、创作性质和权属类别，区分作者真实姓名与作品署名。",
            "按版权中心路径核对作品样本、官方模板签章承诺书、代理委托书和代理人身份证明。",
            "实物样本须另核展示授权。按实际接到的补正通知核实期限和要求。",
        ]
    if f.get("acquisition") in ("受让", "继承", "承受"):
        notes.append("继受取得需核对权利来源、原始证明和转移范围。")
    if f.get("rightsScope") == "部分权利":
        notes.append("仅有部分权利，核对具体权项与本次委托范围。")

    # All values are visibly indented to prevent a multiline statement from
    # looking like a field or a verified system conclusion.
    rows, missing = [], []
    for field in active(job.service, "fields", f):
        key, label = field["key"], field["label"]
        value = str(f.get(key, "")).strip()
        if not value and key in ("alias", "previousRegistration"):
            continue
        if not value:
            missing.append(label)
        rows.extend([label, *("    " + line for line in (value or "未提供，待核实").splitlines())])
    title = "软件登记" if software else "作品登记"
    body = [
        f"{title}内部填表对照　·　仅供演练"
        if job.policy.get("test", True)
        else f"{title}内部填表对照　·　办理前复核",
        "以下为客户填写值，未经机构确认。不得作为申请表、承诺书或签章页。",
        "依据版本　" + job.policy["reference"]["version"],
        "",
        "一　按订单核对",
        *rows,
        "",
        "二　复核事项",
        *("□　" + message for message in notes + mandatory),
    ]
    raw = ("\n".join(body) + "\n").encode("utf8")
    name = "内部填表对照.txt"
    archive.writestr(name, raw)
    return {"name": name, "digest": sha(raw), "missing": missing, "notes": notes, "checks": mandatory}
