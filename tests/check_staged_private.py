# -*- coding: utf-8 -*-
"""3B-7 task 3: PRE-COMMIT CHECK — blocks files that contain sentences from real essays (student theses / reports).

    python eval/check_staged_private.py --build [source ...]   # build a LOCAL probe-sentence file from real essays on this machine (one-time)
    python eval/check_staged_private.py                        # scan the STAGED files; a match -> print path + sentence count, exit code 1
    python eval/check_staged_private.py --allow <file ...>     # mark probe sentences matched in these files as PUBLIC text

Probe sentences: every sentence of length >= 70 characters (skipping sentences with a URL / ellipsis) from the source
essays, keeping the first 70 characters — the same sentence-splitting used in 3A-2 / 3B-7 (which sampled 1 in 7
sentences; here we take EVERY sentence). The probe sentences ARE the real essay text, so they only ever live on this
machine: PROBES_PATH is .gitignore'd and never committed. Default sources for --build: eval_scratch/judge*/docs/*.txt,
eval_scratch/baocao2.md (both .gitignore'd), plus any extra .txt / .md files passed in (e.g. the Markdown version of
another real essay).

Scans the STAGED content (git show :path), not the on-disk version; JSON files are also scanned via their decoded
strings (to catch sentences with escaped quotes). Binary files are skipped. Does NOT print matched content, only the
path + sentence count.
If there is no probe file (different machine, --build not run yet): prints a warning, exit code 0 (--strict: exit code 2).

ALLOW_PATH (committed) only contains the SHA-256 hashes of probe sentences that are PUBLIC text coinciding with a real
essay — reference-list entries of a published work, boilerplate sentences from formatting rules (declaration of
authorship) — it never contains the actual text; probe sentences whose hash is listed there are skipped.

To install as a git pre-commit hook: see README, "Privacy" section.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBES_PATH = ROOT / "tests" / "private_probes.local.json"
ALLOW_PATH = ROOT / "tests" / "private_probes_allow.json"
DEFAULT_SOURCES = ("eval_scratch/judge*/docs/*.txt", "eval_scratch/baocao2.md")
PROBE_LEN = 70
BINARY_EXT = (".pdf", ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".gif", ".pyc", ".bin", ".pt", ".safetensors", ".zip",
              ".ico", ".woff", ".woff2", ".ttf")


def sentences(text):
    out = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", text or "")]
    return [s for s in out if len(s) >= PROBE_LEN and not re.search(r"https?://|\.{4,}", s)]


def probe_hash(probe):
    return hashlib.sha256(probe.encode("utf-8")).hexdigest()


def build(sources, out=PROBES_PATH, root=ROOT):
    paths = []
    for pat in sources:
        p = Path(pat)
        paths += sorted(glob.glob(str(p if p.is_absolute() else Path(root) / pat)))
    probes = {}
    for p in paths:
        for s in sentences(open(p, encoding="utf-8", errors="ignore").read()):
            probes.setdefault(s[:PROBE_LEN], os.path.basename(p))
    Path(out).write_text(json.dumps({"_ghi_chu": "LOCAL — real essay text, do NOT commit (.gitignored).",
                                     "probes": probes}, ensure_ascii=False), encoding="utf-8")
    return len(probes), len(paths)


def load_probes(path=PROBES_PATH, allow_path=ALLOW_PATH):
    probes = json.load(open(path, encoding="utf-8"))["probes"]
    allow = set(json.load(open(allow_path, encoding="utf-8"))["sha256"]) if os.path.isfile(allow_path) else set()
    return {k: v for k, v in probes.items() if probe_hash(k) not in allow}


def _json_strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from _json_strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _json_strings(v)


def haystacks(path, text):
    """Text to scan: the file verbatim; JSON files also add their decoded strings."""
    hay = [text]
    if path.lower().endswith(".json"):
        try:
            hay.append("\n".join(_json_strings(json.loads(text))))
        except ValueError:
            pass
    return hay


def matches(path, text, probes):
    hay = haystacks(path, text)
    return [k for k in probes if any(k in h for h in hay)]


def staged_files(repo):
    out = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"], cwd=repo,
                         capture_output=True, check=True).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p]


def staged_text(repo, path):
    data = subprocess.run(["git", "show", f":{path}"], cwd=repo, capture_output=True, check=True).stdout
    if b"\0" in data[:8000]:
        return None
    return data.decode("utf-8", errors="ignore")


def scan(repo, probes):
    """-> [(path, number of matched sentences)] for the staged files."""
    hits = []
    for path in staged_files(repo):
        if path.lower().endswith(BINARY_EXT):
            continue
        text = staged_text(repo, path)
        if text is None:
            continue
        n = len(matches(path, text, probes))
        if n:
            hits.append((path, n))
    return hits


def add_allow(files, probes_path=PROBES_PATH, allow_path=ALLOW_PATH):
    allow = json.load(open(allow_path, encoding="utf-8")) if os.path.isfile(allow_path) else {
        "_ghi_chu": "SHA-256 hashes of probe sentences that are PUBLIC text coinciding with a real essay (reference entries of "
                    "published works, boilerplate sentences from the formatting rules) — contains NO text. See eval/check_staged_private.py.",
        "sha256": []}
    probes = json.load(open(probes_path, encoding="utf-8"))["probes"]
    have = set(allow["sha256"])
    for f in files:
        have |= {probe_hash(k) for k in matches(f, open(f, encoding="utf-8", errors="ignore").read(), probes)}
    allow["sha256"] = sorted(have)
    Path(allow_path).write_text(json.dumps(allow, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(have)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Block committing files that contain sentences from real essays")
    ap.add_argument("--build", nargs="*", metavar="SOURCE", help="build the local probe-sentence file (add .txt/.md sources if needed)")
    ap.add_argument("--allow", nargs="+", metavar="FILE",
                    help="add the hashes of every probe sentence matched in these files (ONLY after confirming it is public text)")
    ap.add_argument("--probes", default=str(PROBES_PATH), help="probe-sentence file (default eval/private_probes.local.json)")
    ap.add_argument("--allow-file", default=str(ALLOW_PATH))
    ap.add_argument("--repo", default=str(ROOT))
    ap.add_argument("--strict", action="store_true", help="missing probe file -> exit code 2 instead of only a warning")
    a = ap.parse_args(argv)
    if a.build is not None:
        n, k = build(list(DEFAULT_SOURCES) + a.build, out=a.probes, root=a.repo)
        print(f"built {n} probe sentences from {k} source files -> {a.probes} (local, not committed)")
        return 0
    if not os.path.isfile(a.probes):
        print(f"CẢNH BÁO: chưa có tệp câu mẫu ({a.probes}) — chưa kiểm được tệp stage có chứa bài thật không. "
              "Chạy: python eval/check_staged_private.py --build")
        return 2 if a.strict else 0
    if a.allow:
        print(f"{add_allow(a.allow, a.probes, a.allow_file)} băm trong {a.allow_file}")
        return 0
    probes = load_probes(a.probes, a.allow_file)
    hits = scan(a.repo, probes)
    if hits:
        print("ERROR: staged files contain sentences from real essays (content not printed):")
        for p, n in hits:
            print(f"  {p} | {n} câu")
        print("Unstage the file (git restore --staged <file>) or replace it with self-authored data, then commit again.")
        return 1
    print(f"ok: {len(staged_files(a.repo))} tệp stage, không khớp câu mẫu nào ({len(probes)} câu mẫu).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
