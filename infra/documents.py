"""Re-render the committed synthetic documentation cases with an independent office engine."""

import argparse
import io
import json
import shutil
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

import pypdfium2 as pdfium
from PIL import ImageStat
from pypdf import PdfReader

from infra import samples
from infra.verify import OUT, save
from infra.visual import grid
from services.config import ROOT, Settings
from services.db import sha
from services.production.acceptance import produce
from services.production.types import Job

FOLDER = OUT / "office"
PDF = FOLDER / "pdf"


def prepare():
    expected = json.loads((ROOT / "tests/fixtures/baseline.json").read_text("utf8"))
    PDF.mkdir(exist_ok=True, parents=True)
    items = {}
    for i, title in enumerate(expected["sampleTitles"], 1):
        stem = f"BENCH-{i:02}"
        original = OUT / "benchmark" / (stem + ".docx")
        shutil.copyfile(original, FOLDER / original.name)
        items[stem] = [[title, name, "核对结果"] for name in expected["manualPaths"]]
    fields, files = samples.acceptance()
    job = Job(
        "DOC-QA",
        "acceptance",
        1,
        fields,
        {},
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
            if chapter in ("测试", "验收"):
                items[stem][0].append("未验证")
    return items


def check(items, office):
    cases = []
    sheets = {"manual": [], "chapters": [], "native": []}
    folder = FOLDER / "renders"
    folder.mkdir(exist_ok=True)
    for stem, expected in items.items():
        manual = stem.startswith("BENCH")
        doc = FOLDER / (stem + ".docx")
        case = {"sample": stem, "docx": sha(doc.read_bytes())}
        files = [("manual" if manual else "chapters", PDF / (stem + ".pdf"))]
        if manual:
            files.append(("native", OUT / "benchmark" / (stem + ".pdf")))
        for kind, path in files:
            pages = PdfReader(path).pages
            assert len(pages) == len(expected), (stem, kind, len(pages))
            with pdfium.PdfDocument(path) as rendered:
                for i, words in enumerate(expected):
                    text = "".join(pages[i].extract_text().split())
                    assert all("".join(w.split()) in text for w in words), (stem, kind, i, words)
                    with closing(rendered[i]) as page:
                        bitmap = page.render(scale=1.25)
                        picture = bitmap.to_pil()
                        assert max(ImageStat.Stat(picture).stddev) > 5, (stem, kind, i)
                        file = folder / f"{kind}-{stem}-{i + 1}.png"
                        picture.save(file)
                        sheets[kind].append(file)
                        bitmap.close()
            case[kind] = {"pages": len(pages), "sha256": sha(path.read_bytes())}
        cases.append(case)
    for kind, files in sheets.items():
        if kind == "chapters":
            grid(files, FOLDER / "chapters.jpg", w=425, h=615, cols=4)
        else:
            grid(files[:3], FOLDER / (kind + ".jpg"), w=500, h=720, cols=3)
            for n in range(4):
                grid(files[n * 15 : (n + 1) * 15], FOLDER / f"{kind}-{n + 1}.jpg", w=295, h=426, cols=5)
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
            )
        args.renderer = subprocess.check_output(["soffice", "--version"], text=True).strip()
    check(items, args.renderer)


if __name__ == "__main__":
    main()
