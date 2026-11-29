#!/usr/bin/env python3
"""Getting started, step 2: save every PDF in <workspace>/docs as Markdown text next to it.

    python job/scripts/docs_to_md.py <workspace_dir> [--force]

docs/Resume.pdf -> docs/Resume.md (one section per page). Agents read the .md files to fill
profile.md and rules.json; the PDF itself is only uploaded. Up-to-date .md files are skipped.
"""

from __future__ import annotations

import sys
from pathlib import Path


def convert(pdf: Path) -> Path:
    import fitz  # pymupdf, installed by `render.py preflight --fix`

    with fitz.open(pdf) as doc:
        pages = [page.get_text("text").strip() for page in doc]
    body = "\n\n".join(f"## Page {n}\n\n{text}" for n, text in enumerate(pages, 1) if text)
    if not body:
        body = "_No text found: this PDF may be a scan. Read its pages as images instead._"
    out = pdf.with_suffix(".md")
    out.write_text(f"# {pdf.stem}\n\n> Text of `{pdf.name}`. Read this file; upload the PDF.\n\n{body}\n",
                   encoding="utf-8")
    return out


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--force"]
    workspace = Path(args[0] if args else "workspace")
    pdfs = sorted((workspace / "docs").glob("*.pdf"))
    if not pdfs:
        print(f"No PDFs in {workspace / 'docs'}")
        return 1
    for pdf in pdfs:
        md = pdf.with_suffix(".md")
        if "--force" not in argv and md.is_file() and md.stat().st_mtime >= pdf.stat().st_mtime:
            print(f"up to date  {md}")
            continue
        print(f"saved       {convert(pdf)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
