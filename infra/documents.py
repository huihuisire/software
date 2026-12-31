"""Re-render the committed synthetic documentation cases with an independent office engine."""

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

from PIL import ImageStat

from infra import samples
from infra.pdf_checks import checked_pdf
from infra.verify import OUT, save
from infra.visual import grid
from services.catalog import validate_fields
from services.config import ROOT, Settings
from services.db import sha
from services.production.acceptance import produce
from services.production.manual import produce as produce_manual
from services.production.types import Job
from services.references import snapshot

FOLDER = OUT / "office"
PDF = FOLDER / "pdf"


def office_env(profile: Path):
    """Give headless macOS builds a Chinese fallback without changing user settings."""
    env = os.environ.copy()
    font = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
    if sys.platform == "darwin" and font.is_file() and not env.get("FONTCONFIG_FILE"):
        folder = profile / "cjk"
        folder.mkdir()
        (folder / font.name).symlink_to(font)
        config = profile / "fonts.conf"
        config.write_text(
            f"<fontconfig><dir>{escape(str(folder))}</dir>"
            f"<cachedir>{escape(str(profile / 'cache'))}</cachedir>"
            "<alias><family>Microsoft YaHei</family>"
            "<prefer><family>Hiragino Sans GB</family></prefer></alias></fontconfig>",
            encoding="utf8",
        )
        env.update(FONTCONFIG_FILE=str(config), SAL_FONTPATH=str(folder))
    return env


def long_manual():
    """A full upload order with long labels, reordered images and little footer space."""
    order = ["6", "8", "5", "7", "1", "3", "4", "2"]
    fields = {
        "title": "跨地区经营管理与项目协作平台工作任务分派统计及团队绩效分析系统",
        "version": "V2.1.0 DEMO Test Version",
        "role": "跨地区项目协作负责人及所属事业部项目统计管理专员",
        "source": "上传截图",
        "preparation": "请核对浏览器、当前账号、所属部门以及项目权限。" * 4,
        "recovery": "如遇异常，请记录操作时间和错误信息，停止重复提交。" * 4,
        "stepOrder": order,
    }
    files, names, expected = {}, {}, []
    for i, key in enumerate(order, 1):
        heading = "查看部门员工的项目管理信息页面" + key
        fields["heading" + key] = heading
        fields["step" + key] = (
            "选择工作台左侧的项目管理，进入部门视图，确认页面顶部的月份和当前团队。"
            "打开对应项目，选择任务分派，按名称查询需要调整的记录，点击负责人栏右侧的编辑按钮。"
            "选中新的负责人，检查任务名称和截止日期，确认后保存。"
            "返回项目列表，按刚才使用的名称重新搜索，核实变更后的负责人和当前状态。"
        )
        fields["expected" + key] = (
            "页面显示已保存的负责人，任务列表对应行的更新时间同步变化，其他任务的负责人、截止日期和状态保持原值。"
        )
        files["screen" + key] = samples.picture(int(key))
        names["screen" + key] = f"部门{key}.png"
        expected.append(
            [fields["title"], f"{i:02} {heading}", f"图 {i} {heading}的操作界面", "状态保持原值"]
        )
    fields["consent"] = True
    validate_fields("manual", fields, final=True)
    job = Job(
        "UPLOAD",
        "manual",
        1,
        fields,
        {"template": "page-1", "reference": snapshot("manual")},
        files,
        names,
        Settings.site,
    )
    for output in produce_manual(job).outputs:
        (FOLDER / ("UPLOAD." + output.kind)).write_bytes(output.data)
    return [
        [
            fields["title"],
            "开始之前",
            fields["preparation"],
            "操作目录",
            *[f"{i:02} {fields['heading' + key]}第 {i + 1} 页" for i, key in enumerate(order, 1)],
            "遇到问题",
            fields["recovery"],
        ],
        *expected,
    ]


def prepare():
    expected = json.loads((ROOT / "tests/fixtures/baseline.json").read_text("utf8"))
    PDF.mkdir(exist_ok=True, parents=True)
    items = {}
    for i, title in enumerate(expected["sampleTitles"], 1):
        stem = f"BENCH-{i:02}"
        original = OUT / "benchmark" / (stem + ".docx")
        shutil.copyfile(original, FOLDER / original.name)
        items[stem] = [
            [
                title,
                "开始之前",
                "项目管理员",
                "操作目录",
                *[f"{i:02} {name}第 {i + 1} 页" for i, name in enumerate(expected["manualPaths"], 1)],
                "遇到问题",
            ]
        ] + [
            [title, f"{n:02d} {name}", f"图 {n} {name}的操作界面", "核对结果"]
            for n, name in enumerate(expected["manualPaths"], 1)
        ]
    items["UPLOAD"] = long_manual()
    fields, files = samples.acceptance()
    job = Job(
        "DOC-QA",
        "acceptance",
        1,
        fields,
        {"reference": snapshot("acceptance")},
        {k: pair[1] for k, pair in files.items()},
        {k: pair[0] for k, pair in files.items()},
        Settings.site,
    )
    data = produce(job).outputs[0].data
    with ZipFile(io.BytesIO(data)) as z:
        for i, chapter in enumerate(fields["chapters"], 1):
            stem = f"CHAPTER-{i:02}"
            (FOLDER / (stem + ".docx")).write_bytes(z.read(f"{i:02}-{chapter}.docx"))
            items[stem] = [[fields["title"], chapter + "文档", fields["version"]]]
            items[stem][0].extend(["DEMO-P01", "DEMO-C01"])
            if chapter in ("测试", "验收"):
                items[stem][0].extend(["未验证", "合同第 3 行", "据记录通过", "T01"])
            if chapter == "测试":
                items[stem][0].extend(["环境", "输入", "预期", "观察", "测试基线"])
            if chapter == "验收":
                items[stem][0].extend(["待核对条款 C2", "合同双方在正式验收时确认"])
    return items


def check(items, office):
    cases = []
    sheets = {"manual": [], "chapters": [], "native": [], "uploadWord": [], "uploadPdf": []}
    folder = FOLDER / "renders"
    folder.mkdir(exist_ok=True)
    for stem, expected in items.items():
        manual = stem.startswith("BENCH")
        doc = FOLDER / (stem + ".docx")
        case = {"sample": stem, "docx": sha(doc.read_bytes())}
        files = [("manual" if manual else "chapters", PDF / (stem + ".pdf"))]
        if manual:
            files.append(("native", OUT / "benchmark" / (stem + ".pdf")))
        elif stem == "UPLOAD":
            files = [("uploadWord", PDF / "UPLOAD.pdf"), ("uploadPdf", FOLDER / "UPLOAD.pdf")]
        for kind, path in files:
            with checked_pdf(
                path, expected, f"{stem} {kind}", word_toc=kind in ("manual", "uploadWord")
            ) as rendered:
                for i in range(len(rendered)):
                    with closing(rendered[i]) as page, closing(page.render(scale=1.25)) as bitmap:
                        picture = bitmap.to_pil()
                        assert max(ImageStat.Stat(picture).stddev) > 5, (stem, kind, i)
                        file = folder / f"{kind}-{stem}-{i + 1}.png"
                        picture.save(file)
                        sheets[kind].append(file)
            case[kind] = {"pages": len(expected), "sha256": sha(path.read_bytes())}
        cases.append(case)
    for kind, files in sheets.items():
        if kind in ("chapters", "uploadWord", "uploadPdf"):
            grid(files, FOLDER / (kind + ".jpg"), w=425, h=615, cols=4)
        else:
            grid(files[:4], FOLDER / (kind + ".jpg"), w=435, h=626, cols=4)
            for n in range(4):
                grid(files[n * 20 : (n + 1) * 20], FOLDER / f"{kind}-{n + 1}.jpg", w=295, h=426, cols=5)
    info = {
        "renderer": office,
        "scope": "合成说明书与八章节验收文档，校验页数、文字、非空画面和摘要",
        "docxCount": len(items),
        "pages": {k: len(v) for k, v in sheets.items()},
        "results": cases,
    }
    print(save("office/report.json", info))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "check", "all"], default="all", nargs="?")
    parser.add_argument("--renderer", default="LibreOffice")
    args = parser.parse_args()
    if args.action != "check":
        items = prepare()
        save("office/expected.json", items)
    else:
        items = json.loads((FOLDER / "expected.json").read_text("utf8"))
    if args.action == "prepare":
        return
    if args.action == "all":
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(
                [
                    "soffice",
                    "-env:UserInstallation=" + Path(temp).resolve().as_uri(),
                    "--headless",
                    "--norestore",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(PDF),
                    *[str(FOLDER / (n + ".docx")) for n in items],
                ],
                timeout=180,
                check=True,
                env=office_env(Path(temp)),
            )
        args.renderer = subprocess.check_output(["soffice", "--version"], text=True).strip()
    check(items, args.renderer)


if __name__ == "__main__":
    main()
