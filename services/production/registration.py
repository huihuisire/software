"""Read-only collation of supplied files. No generation or external submission."""

import io
import re
from collections import deque
from itertools import batched
from pathlib import PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.oxml.ns import qn

from services.catalog import FILING_COLLATIONS, LIVE_COLLATION, PREVIOUS_COLLATION, SOFTWARE_COLLATION
from services.db import pack, sha
from services.production import filing
from services.production.reflow import Reflow
from services.production.types import Job, Missing, Output, Product, Review
from services.references import requires_filing, stamp
from services.security import sensitive
from services.storage import IMAGE, extension, members

# Paragraph text cannot reproduce these elements. Keep the original for review.
COMPLEX_WORD = {
    qn("w:" + name)
    for name in (
        "tbl",
        "drawing",
        "pict",
        "object",
        "headerReference",
        "footerReference",
        "footnoteReference",
        "endnoteReference",
        "commentReference",
        "altChunk",
        "ins",
        "del",
        "moveFrom",
        "moveTo",
        "fldSimple",
        "fldChar",
        "sdt",
        "vanish",
        "numPr",
        "pageBreakBefore",
    )
}


def original_lines(text):
    """Match str.splitlines without allocating a list for every row of a large archive."""
    start = 0
    for br in re.finditer(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", text):
        yield text[start : br.start()]
        start = br.end()
    if start < len(text):
        yield text[start:]


def paginate(lines, per_page, *, trial=None):
    """演练版普通交存。仅选择已有行，不补行、不改写。"""
    if per_page < 1:
        raise Review("缺少可分页内容")
    first, last = [], deque(maxlen=30)
    for i, batch in enumerate(batched(lines, per_page)):
        if trial is not None:
            trial.observe(batch)
        page = {
            "page": i + 1,
            "from": i * per_page + 1,
            "to": i * per_page + len(batch),
            "text": "\n".join(batch),
        }
        (first if i < 30 else last).append(page)
    if not first:
        raise Review("缺少可分页内容")
    return [*first, *last]


def match(text, fields, required=(), *, agreement=False, proof=False, source=False):
    names = {
        "名称": "title",
        "软件全称": "title",
        "标题": "title",
        "版本": "version",
        "权利人": "owner",
        "作者": "author",
        "署名": "author",
    }
    if agreement:
        names.update(
            作品名称="title",
            作者署名="author",
            原作来源="origin",
            创作方式="creation",
            授权范围="authorization",
        )
    if source:
        names.update(软件名称="title", 版本号="version", 软件简称="alias")
    if proof:
        names.update(
            作品名称="title",
            软件名称="title",
            软件简称="alias",
            版本号="version",
            作者署名="author",
            原作品权利人="originOwner",
            原作来源="origin",
            授权范围="authorization",
            开发方式="development",
            创作方式="creation",
            权利取得方式="acquisition",
            权利范围="rightsScope",
            具体权项="rightsItems",
            完成日期="finished",
            开发完成日期="finished",
            创作完成地点="creationPlace",
            发表情况="published",
            首次发表日期="publishDate",
            首次发表地点="publishPlace",
        )
    found = set()
    labels = "|".join(names)
    marker = r"(?:(?://|#|--|\*)[^\S\r\n]*)?" if source else ""
    for pair in re.finditer(rf"(?m)^[^\S\r\n]*{marker}({labels})[^\S\r\n]*[:：]([^\r\n]*)", text):
        label, value = pair.groups()
        key = names[label]
        found.add(key)
        if (
            proof
            and key in ("publishDate", "publishPlace")
            and fields.get("published") == "尚未发表"
            and value.strip()
        ):
            raise Review("发表情况与证明不符，需核对原件")
        if key in fields and value.strip() != fields[key]:
            raise Review(label + "与本单不符，需核对原件")
    if sensitive(text) or re.search("涉密|内部机密|绝密", text):
        raise Review("存在敏感信息或保密标识，请核实交存方式")
    if set(required) - found:
        raise Review("原件缺少关键字段，无法核对归属，请人工确认")
    return found


def check_rights(job, *, filing_required):
    fields = job.fields
    if fields["ai"] != "未使用" or fields["truthful"] != "可以":
        raise Review("需人工核实实际开发、AI 参与和签署条件")
    if fields.get("creation") == "改编" and not fields.get("origin", "").strip():
        raise Review("缺少改编原作来源")
    if fields.get("creation", "独创") != "独创" and not job.files.get("agreement"):
        raise Missing("agreement")
    # These labels only identify a text original for collation. A human still checks
    # the legal scope, author signatures and authenticity before a receipt is recorded.
    required = {"rights": ("owner",), "draft": (), "agreement": ("title", "owner", "author")}
    if filing_required and job.service == "software":
        if fields["development"] in ("合作开发", "委托开发", "下达任务开发"):
            required["developmentProof"] = ("title", "owner", "development")
        if fields.get("softwareNature") == "修改他人软件":
            required["license"] = ("title", "owner")
        if fields.get("acquisition") in ("受让", "继承", "承受"):
            required["succession"] = ("title", "owner", "acquisition")
    if fields.get("creation") == "改编":
        required["agreement"] += ("origin",)
    for key in required:
        if key in ("developmentProof", "license", "succession") and not job.files.get(key):
            raise Missing(key)
        if key in job.files and extension(job.names[key]) == "txt":
            match(
                job.files[key].decode("utf-8-sig"),
                fields,
                required[key],
                agreement=key == "agreement",
                proof=filing_required and key != "draft",
            )
        elif key in job.files and key != "draft":
            raise Review("非文本权属文件，请人工核对原件与授权")


def program_lines(job, mapping, *, trial=None):
    raw = job.files["program"]
    source = (
        list(members(raw)) if extension(job.names["program"]) == "zip" else [(job.names["program"], raw)]
    )
    count = 0
    labels = set()
    for name, content in sorted(source, key=lambda x: x[0].casefold()):
        if extension(name) in IMAGE:
            raise Review("程序包含非文本文件，请核对文件范围")
        text = content.decode("utf-8-sig")
        if trial is not None:
            trial.check_text(text)
        labels.update(match(text, job.fields, source=job.policy.get("collation") in FILING_COLLATIONS))
        begin = count + 1
        for line in original_lines(text):
            count += 1
            yield line
        mapping.append({"file": name, "digest": sha(content), "from": begin, "to": count})
    if not {"title", "version"} <= labels:
        raise Review("程序缺少名称或版本，请核对原件")


def software(job, archive, *, filing_required):
    profile = job.policy.get("collation")
    if profile not in (None, PREVIOUS_COLLATION, *FILING_COLLATIONS):
        raise Review("未识别的登记排版规则，请核实原版本")
    if (profile in FILING_COLLATIONS) != filing_required:
        raise Review("登记排版规则与文档依据版本不一致")
    mapping = []
    trials = (
        {"程序": Reflow(50), "文档": Reflow(30)}
        if profile in (SOFTWARE_COLLATION, LIVE_COLLATION)
        else {}
    )
    trial = trials.get("程序")
    program = paginate(program_lines(job, mapping, trial=trial), 50, trial=trial)
    document = job.files["document"]
    if extension(job.names["document"]) == "docx":
        doc = Document(io.BytesIO(document))
        if doc.core_properties.author == "页舟":
            raise Review("不能使用平台生成的说明书进行登记")
        if any(
            node.tag in COMPLEX_WORD
            or (node.tag == qn("w:br") and node.get(qn("w:type")) in ("page", "column"))
            for node in doc.element.body.iter()
        ):
            raise Review("原始文档含图表、修订或复杂排版，请人工按原件核对")
        text = "\n".join(p.text for p in doc.paragraphs)
    else:
        text = document.decode("utf-8-sig")
    match(text, job.fields, ("title", "version", "owner"))
    result = {"sourceIndex": mapping, "inputVersion": job.version}
    offset = 0
    if trials:
        trials["文档"].check_text(text)
    if profile in FILING_COLLATIONS:
        text, result["documentStart"] = filing.from_contents(text, archive)
        offset = result["documentStart"]["start"] - 1
    if trials:
        trial = trials["文档"]
        trial.offset = offset
        if extension(job.names["document"]) == "docx":
            trial.reason = "Word 文档须核对原件的打印分页。"
        elif not result["documentStart"]["contents"]:
            trial.reason = "目录起点尚未确认，请先核对原件。"
    selections = []
    for key, pages, per_page in (
        ("程序", program, 50),
        ("文档", paginate(original_lines(text), 30, trial=trials.get("文档")), 30),
    ):
        selections.append((key, pages[-1]["to"], per_page, pages))
        result[key] = []
        for page in pages:
            if key == "文档":
                page["from"] += offset
                page["to"] += offset
            data = page["text"].encode("utf8")
            archive.writestr(f"{key}/{page['page']:04d}.txt", data)
            result[key].append(
                {"page": page["page"], "from": page["from"], "to": page["to"], "digest": sha(data)}
            )
    if profile:
        from services.production.collation import print_copies

        result["collation"] = print_copies(job, archive, selections, trials=trials)
    return result


def works(job, archive):
    f = job.fields
    typ = f["category"]
    count = int(f["count"])
    data = job.files["original"]
    ext = extension(job.names["original"])
    inventory = []
    if typ == "美术":
        originals = list(members(data)) if ext == "zip" else [(job.names["original"], data)]
        if len(originals) != count:
            raise Review("图集数量不符或缺页")
        pages = []
        for filename, image in originals:
            if extension(filename) not in IMAGE:
                raise Review("图集仅支持静态原图")
            stem = PurePosixPath(filename).stem
            found = re.fullmatch(r"(\d+)[-_](.+)", stem)
            if not found:
                raise Review("请按序号与作者署名核对图集")
            if found[2] != f["author"]:
                raise Review("图集署名冲突")
            index = int(found[1])
            pages.append((index, filename, image))
        if sorted(p[0] for p in pages) != list(range(1, count + 1)):
            raise Review("图集缺页或重复编号")
        for n, name, image in sorted(pages):
            archive.writestr(f"原图/{n:03d}.{extension(name)}", image)
            inventory.append({"page": n, "name": name, "digest": sha(image)})
        if len({r["digest"] for r in inventory}) != count:
            raise Review("图集存在重复原图")
    else:
        if ext != "txt":
            raise Review("章节或场次须使用可核对的文本原件")
        text = data.decode("utf-8-sig")
        match(text, f, ("title", "version", "author"))
        unit = "章" if typ == "小说" else "场"
        headers = list(re.finditer(r"(?m)^第\s*(\d+)\s*" + unit + r"[^\n]*", text))
        if [int(h[1]) for h in headers] != list(range(1, count + 1)):
            raise Review("章节或场次缺失、重复或顺序有误")
        for i, h in enumerate(headers):
            part = text[h.end() : headers[i + 1].start() if i + 1 < len(headers) else len(text)]
            if not part.strip():
                raise Review("章节或场次正文缺失")
            inventory.append(
                {"name": h[0], "characters": len(re.sub(r"\s", "", part)), "digest": sha(part.encode())}
            )
        archive.writestr("原作.txt", data)
    return {"category": typ, "inventory": inventory}


def checklist(job, index):
    reference = job.policy["reference"]
    checks = [
        "按实际办理机构当日指南确认适用表格、签署人和代理权限。",
        "核实申请主体、权利人、身份证明原件与本次授权范围，区分代领和本人领取。",
        "按原件核对完成及首次发表情况，涉及许可、转让或继承时核对证明文件。",
    ]
    if job.service == "software":
        checks.extend(
            [
                "按统一中文申请表核对申请人、软件名称、版本和签章，外文证明另核中文译本。",
                "核实开发方式、共同权利人、归属合同或任务书、修改原软件的许可与实际改进。",
                "确认普通交存适用。遇特殊情况、例外交存、涉密或封存要求暂停，交专人处理。",
                "逐页复核源程序与一种文档的 A4 版面。原页按输入文字换行分组，空白行不视为有效内容，不增补、不推定尾页例外。",
            ]
        )
        for doc in index["collation"]["documents"]:
            if extra := doc.get("reflow"):
                if "name" in extra:
                    checks.append(
                        f"{doc['kind']}另附非空行试排稿，按原行顺序排为 {extra['total']} 页，选取 {extra['selected']} 页。"
                        "保留空行和原行号。请核对原始分页、实际内容和适用要求，试排不能消除原稿待核项。"
                    )
                else:
                    checks.append(f"{doc['kind']}未另行试排。{extra['reason']}")
            for page in doc["attention"]:
                checks.append(
                    f"{doc['kind']}原页 {page['page']} 共 {page['lines']} 行，非空 {page['nonempty']} 行，低于通常每页 {doc['perPage']} 行的核对值。请核对原件与适用情形。"
                )
    else:
        checks.extend(
            [
                "核对登记表、作者本名与作品署名、权利归属、创作说明及署名日期，查验原作与过程证据。",
                {
                    "美术": "核对原图数量、顺序与署名，确认表现形式和独创部分。",
                    "小说": "逐章核对标题、正文和字数，查验手稿或历次创作记录。",
                    "剧本": "逐场核对场次和正文，查验剧本版本与创作记录。",
                }[job.fields["category"]],
            ]
        )
        if job.fields["creation"] != "独创":
            checks.append("核对共同作者、委托或职务关系及签署原件。改编另核原作来源和授权链。")
    data = [
        "登记材料内部核对清单　·　仅供演练"
        if job.policy.get("test", True)
        else "登记材料内部核对清单　·　办理前复核",
        "依据版本　" + reference["version"] + "　　核对日　" + reference["checked"],
        "下列项目均待复核。本包不代替正式表格、签署或登记结论。",
        "",
    ]
    data += ["□　" + line for line in checks]
    data += [
        "",
        "本单参考资料",
        *[entry["type"] + "　" + entry["name"] for entry in reference["sources"].values()],
    ]
    return "\n".join(data) + "\n"


def produce(job: Job):
    reference = stamp(job.service, job.policy)
    filing_required = requires_filing(reference)
    check_rights(job, filing_required=filing_required)
    index = {
        "rule": job.policy["rule"]["id"],
        "source": "委托人提供，办理前复核原件与授权",
        "digests": {k: sha(v) for k, v in job.files.items()},
        "checks": [
            "程序与文档字段" if job.service == "software" else "页序与署名",
            "原件摘要",
            "授权范围",
        ],
    }
    dest = io.BytesIO()
    with ZipFile(dest, "w", ZIP_DEFLATED) as archive:
        if job.service == "software":
            index.update(software(job, archive, filing_required=filing_required))
        else:
            index.update(works(job, archive))
        if "collation" in index:
            index["checks"].extend(["原文页序与行号", "核对稿正文回读", "标题版本与版心"])
        if reference is not None:
            index["reference"] = reference
            if filing_required:
                index["inputVersion"] = job.version
                index["filing"] = filing.review(job, index, archive)
            notes = checklist(job, index).encode("utf8")
            index["reviewChecklist"] = {"name": "内部核对清单.txt", "digest": sha(notes)}
            archive.writestr("内部核对清单.txt", notes)
        archive.writestr("对照索引.json", pack(index))
    packet = dest.getvalue()
    if "filing" in index:
        index["packetDigest"] = sha(packet)
    return Product([], index, [Output("内部登记核对.zip", "collation", packet)], steps=5)
