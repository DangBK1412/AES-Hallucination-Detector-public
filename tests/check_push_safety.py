# -*- coding: utf-8 -*-
"""Checks a branch's / commit's file tree BEFORE PUSHING (1.0.0). Blocks:
  - .env (in any folder), config/local.json (a machine's own layer-2 config), any file under uploads/;
  - API-key-shaped strings in any text file: sk-… (OpenAI), a 64-hex SerpApi key, a MONGODB_URI with a password;
  - in a .json file: key/value pairs like "api_key" | "secret" | "token" | "password": "<long string>".
Option --probes <a local sample-sentence file>: also scans for real-essay sentences (see tests/check_staged_private.py).
    python tests/check_push_safety.py [ref]            # defaults to HEAD; exit code 1 if there's a problem
NEVER prints the matched value — only the path and the kind of problem."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # run directly: makes the tests package importable

BLOCKED_PATHS = (re.compile(r"(^|/)\.env$"), re.compile(r"^config/local\.json$"), re.compile(r"^uploads/"))
KEY_PATTERNS = {
    "OpenAI key (sk-…)": re.compile(rb"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    "SerpApi key (64 hex)": re.compile(rb"(?i)serpapi[_a-z]*['\"]?\s*[=:]\s*['\"]?[0-9a-f]{64}"),
    "MONGODB_URI with a password": re.compile(rb"mongodb(?:\+srv)?://[^:/\s'\"]+:[^@\s'\"]+@"),
}
JSON_SECRET = re.compile(rb"(?i)\"[a-z_\-]*(api[_\-]?key|secret|token|password)[a-z_\-]*\"\s*:\s*\"[^\"\s]{8,}\"")
BINARY_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".woff", ".woff2", ".ttf", ".ico", ".xlsx", ".docx", ".bcmap", ".pfb", ".icc", ".wasm",
              ".tar", ".gz", ".zip")


def _git(repo, *a):
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, check=True).stdout


def scan(ref="HEAD", repo=".", probes=None):
    """-> [(path, problem)]."""
    files = [f for f in _git(repo, "ls-tree", "-r", "--name-only", "-z", ref).decode("utf-8").split("\0") if f]
    problems = []
    for f in files:
        for rx in BLOCKED_PATHS:
            if rx.search(f):
                problems.append((f, "file must not be pushed"))
        if f.lower().endswith(BINARY_EXT):
            continue
        b = _git(repo, "cat-file", "-p", f"{ref}:{f}")
        for name, rx in KEY_PATTERNS.items():
            if rx.search(b):
                problems.append((f, name))
        if f.lower().endswith(".json") and JSON_SECRET.search(b):
            problems.append((f, "JSON contains a key / password value"))
        if probes:
            t = b.decode("utf-8", errors="ignore")
            n = sum(1 for p in probes if p in t)
            if n:
                problems.append((f, f"{n} real-essay sentences"))
    return files, problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check the file tree before pushing")
    ap.add_argument("ref", nargs="?", default="HEAD")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--probes", help="a local sample-sentence file (tests/check_staged_private.py --build)")
    a = ap.parse_args(argv)
    probes = None
    if a.probes:   # also applies the approved PUBLIC-text list (tests/private_probes_allow.json), like check_staged_private
        from tests import check_staged_private as csp
        probes = list(csp.load_probes(a.probes, csp.ALLOW_PATH))
    files, problems = scan(a.ref, a.repo, probes)
    for f, why in problems:
        print(f"BLOCKED: {f} — {why}")
    print(f"{a.ref}: {len(files)} files, {len(problems)} problems" + (f", checked against {len(probes)} sample sentences" if probes else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
