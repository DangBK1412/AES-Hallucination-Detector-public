# -*- coding: utf-8 -*-
"""
test_batch_pdf.py
------------------
Runs the whole Neuro-Symbolic Logic Checker pipeline over MANY real PDF files
in a single folder, used to demo for lecturers or to measure detection accuracy.

Pipeline per file:
    PDF -> extract text (pdfplumber)
        -> parse out citations (citation_extractor.py)
        -> verify each citation (verifier.py, using TextSimilarityChecker)
        -> write results to CSV + print a summary

How to run:
    python test_batch_pdf.py /path/to/folder_with_pdfs
    python test_batch_pdf.py /path/to/folder_with_pdfs --output results.csv
    python test_batch_pdf.py /path/to/one_file.pdf          # run a single file

Install requirements:
    pip install pdfplumber sentence-transformers rapidfuzz requests
"""

import argparse
import csv
import sys
import time
from pathlib import Path
import re
import pymupdf4llm

import pdfplumber

from citation_extractor import parse_references
from text_similarity import TextSimilarityChecker
from verifier import verify_all


def _strip_markdown_syntax(md_text: str) -> str:
    """
    Strips out markdown characters (#, **, *, |...) so they don't break the
    regexes in citation_extractor.py, which were written for plain text.
    """
    text = md_text

    # Heading: "## References" -> "References"
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)

    # Bold/italic: "**Smith**" -> "Smith", "*Smith*" -> "Smith"
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)

    # Table pipes: "| a | b |" -> "a | b" (keep the content, drop the leading/trailing |)
    text = re.sub(r"^\|\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s*\|$", "", text, flags=re.MULTILINE)

    # Table separator rows like "| --- | --- |"
    text = re.sub(r"^[\s|:-]+$", "", text, flags=re.MULTILINE)

    return text


def extract_text_from_pdf(pdf_path: Path) -> str:
    """Extracts all text from a PDF using pymupdf4llm (instead of pdfplumber)."""
    md_text = pymupdf4llm.to_markdown(str(pdf_path))
    return _strip_markdown_syntax(md_text)


def find_pdf_files(input_path: Path) -> list:
    """Takes a PDF file or a folder -> returns the list of .pdf files to process."""
    if input_path.is_file() and input_path.suffix.lower() == ".pdf":
        return [input_path]
    if input_path.is_dir():
        return sorted(input_path.glob("*.pdf"))
    return []


def process_one_pdf(pdf_path: Path, checker: TextSimilarityChecker) -> list:
    """Runs the full pipeline for one PDF file. Returns a list of result dicts (1 row / citation)."""
    print(f"\n{'='*70}")
    print(f"Processing: {pdf_path.name}")
    print(f"{'='*70}")

    try:
        full_text = extract_text_from_pdf(pdf_path)
    except Exception as e:
        print(f"  [ERROR] Could not read PDF: {e}")
        return [{
            "file": pdf_path.name, "citation_id": "-", "title": "-",
            "status": "ERROR", "explanation": f"Could not read PDF file: {e}",
        }]

    if not full_text.strip():
        print("  [WARNING] No text could be extracted (may be a scanned/image PDF).")
        return [{
            "file": pdf_path.name, "citation_id": "-", "title": "-",
            "status": "ERROR", "explanation": "PDF has no text layer (may be a scanned copy).",
        }]

    citations = parse_references(full_text)
    print(f"  Found {len(citations)} citation(s).")

    if not citations:
        return [{
            "file": pdf_path.name, "citation_id": "-", "title": "-",
            "status": "NO_CITATIONS", "explanation": "No reference list entries found.",
        }]

    results = verify_all(citations, checker)

    rows = []
    for r in results:
        status = r.get("status", "UNKNOWN")
        icon = {"VERIFIED": "✅", "SUSPICIOUS": "🟡", "HALLUCINATED": "🔴"}.get(status, "❓")
        print(f"  {icon} [{r.get('id','-')}] {status}: {r.get('title','')[:70]}")
        rows.append({
            "file": pdf_path.name,
            "citation_id": r.get("id", "-"),
            "title": r.get("title", ""),
            "year": r.get("year", ""),
            "status": status,
            "similarity": r.get("similarity", ""),
            "semantic_score": r.get("semantic_score", ""),
            "link_ok": r.get("link_ok", ""),
            "explanation": r.get("explanation", ""),
        })
    return rows


def print_summary(all_rows: list):
    """Prints a summary table of detection rates by label."""
    total = len(all_rows)
    if total == 0:
        print("\nNo citations were processed.")
        return

    counts = {}
    for row in all_rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1

    print(f"\n{'='*70}")
    print("RESULTS SUMMARY")
    print(f"{'='*70}")
    print(f"Total citations scanned: {total}")
    for status, count in sorted(counts.items(), key=lambda x: -x[1]):
        pct = count / total * 100
        print(f"  {status:15s}: {count:4d}  ({pct:.1f}%)")


def main():
    parser = argparse.ArgumentParser(
        description="Runs the Neuro-Symbolic Logic Checker over multiple real PDF files."
    )
    parser.add_argument("input_path", help="A PDF file or a folder containing multiple PDF files")
    parser.add_argument(
        "--output", "-o", default="ket_qua_kiem_tra.csv",
        help="Path to the output results CSV file (default: ket_qua_kiem_tra.csv)"
    )
    args = parser.parse_args()

    input_path = Path(args.input_path)
    pdf_files = find_pdf_files(input_path)

    if not pdf_files:
        print(f"No PDF files found at: {input_path}")
        sys.exit(1)

    print(f"Found {len(pdf_files)} PDF file(s) to process:")
    for f in pdf_files:
        print(f"  - {f.name}")

    # Load the SBERT model once only, shared across the whole batch
    # (avoids reloading the model for every file -> would be very slow)
    print("\nLoading NLP model (SBERT)...")
    checker = TextSimilarityChecker()
    print("Ready.")

    all_rows = []
    start_time = time.time()
    for pdf_path in pdf_files:
        rows = process_one_pdf(pdf_path, checker)
        all_rows.extend(rows)

    elapsed = time.time() - start_time
    print(f"\nTotal processing time: {elapsed:.1f} seconds ({len(pdf_files)} file(s))")

    # Write CSV
    output_path = Path(args.output)
    fieldnames = ["file", "citation_id", "title", "year", "status",
                  "similarity", "semantic_score", "link_ok", "explanation"]
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"Detailed results saved to: {output_path}")

    print_summary(all_rows)


if __name__ == "__main__":
    if len(sys.argv) < 2:   # 2F-2 item 0b
        print("test_batch_pdf.py: SKIPPED -- this is a command-line tool, it needs an input_path argument "
              "(a PDF file or folder); e.g.: python test_batch_pdf.py duong/dan/thu_muc_pdf")
        sys.exit(0)
    main()