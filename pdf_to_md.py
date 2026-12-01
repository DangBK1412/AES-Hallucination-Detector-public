"""
Converts PDF to Markdown, keeping the exact positions of text / tables / images (placeholders, no real images needed).

Usage:
    python pdf_to_md.py input.pdf output.md
"""

import os
import subprocess
import sys
from pathlib import Path


def pdf_to_markdown(pdf_path: str, output_path: str) -> None:
    """Converts PDF -> Markdown IN A CHILD PROCESS (round 23). Reason: `import pymupdf4llm` changes PyMuPDF's PROCESS-WIDE state
    (enabling pymupdf.TOOLS.unset_quad_corrections, loading pymupdf.layout…), making the results of compliance checks run in the
    SAME web process drift from the eval script (measured: baocao2 TABFIG-CAPTION-POS 32 captions paired in the script, 29-30 on
    the web). Moving pymupdf4llm into a child process means the web process NEVER imports it, the web's compliance results = the
    script's, and PDF conversion doesn't share MuPDF with other threads. Trade-off: ~2-3 seconds of startup per conversion."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(pdf_path), str(output_path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"pdf_to_markdown failed (exit code {r.returncode}): {(r.stderr or r.stdout)[-800:]}")
    if r.stdout.strip():
        print(r.stdout.strip().splitlines()[-1])
    _annotate_formula_images(pdf_path, output_path)


def _annotate_formula_images(pdf_path: str, output_path: str) -> None:
    """After the markdown exists (round 27, task 4): inserts placeholders for IMAGE FORMULAS (measured: pymupdf4llm completely
    loses formula images AND their numbers, see eval/formula_scan_2026-09-30.md). Runs in THIS PROCESS (not the child process)
    with plain fitz, under pymupdf_session(False) -- THE SAME conditions as the compliance checks -- so as not to create a
    web/script drift like the one fixed in round 23. NO OCR, NO changes to the rest of the markdown other than inserting the
    placeholder blocks."""
    from pymupdf_lock import pymupdf_session
    with pymupdf_session(False):
        from checker import formula_scan
        text = Path(output_path).read_text(encoding="utf-8")
        new_text = formula_scan.annotate(pdf_path, text)
        if new_text != text:
            Path(output_path).write_text(new_text, encoding="utf-8")


def _convert(pdf_path: str, output_path: str) -> None:
    import pymupdf4llm   # only imported here (the child process)

    # write_images=False -> only inserts placeholders/image names, no real images extracted
    # page_chunks=True   -> gets per-page info so we can insert page numbers ourselves
    pages = pymupdf4llm.to_markdown(
        pdf_path,
        write_images=False,
        page_chunks=True,
    )

    md_parts = []
    for i, page in enumerate(pages, start=1):
        md_parts.append(f"\n\n<!-- Trang {i} -->\n\n")
        md_parts.append(page["text"])

    full_md = "".join(md_parts)

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(full_md)

    print(f"Wrote: {output_path} ({len(pages)} pages)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python pdf_to_md.py input.pdf output.md")
        sys.exit(1)

    _convert(sys.argv[1], sys.argv[2])