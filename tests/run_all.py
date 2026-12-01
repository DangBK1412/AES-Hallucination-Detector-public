# -*- coding: utf-8 -*-
"""Runs EVERY test file (tests/test_*.py), one process per file, under tests/net_guard.block_external(): blocks
every outbound connection (only 127.0.0.1 / localhost is allowed). The working directory and PYTHONPATH are the repo root.
    python tests/run_all.py                       # runs everything, prints one line per file + a summary; exit code 1 if any file failed
    python tests/run_all.py --out results.txt     # also write the results to a file
    python tests/run_all.py tests/test_verifier.py tests/test_unified_web.py   # only run the selected files
Each line: <file> | exit=<0|1> blocked=<number of blocked connections> hosts=[...] err=<short error> | <the test's last printed line>
("blocked" > 0 means the test tried to reach the network and was blocked; the test must still pass.)"""
import argparse
import glob
import os
import runpy
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_one(path):
    """Run a single test file like `python <file>` (__name__ == "__main__") under net_guard. Prints a final @@RESULT line ..."""
    sys.path.insert(0, ROOT)
    os.chdir(ROOT)
    from tests import net_guard
    sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
    sys.argv = [path]
    code, err = 0, ""
    with net_guard.block_external() as attempts:
        try:
            runpy.run_path(path, run_name="__main__")
        except SystemExit as e:
            code = 0 if e.code in (None, 0) else 1
            if code:
                err = f"SystemExit({e.code})"
        except BaseException as e:                  # noqa: BLE001
            code = 1
            traceback.print_exc()
            err = f"{type(e).__name__}: {str(e)[:200]}"
    hosts = sorted({a[1] for a in attempts})
    print(f"@@RESULT exit={code} blocked={len(attempts)} hosts={hosts} err={err}", flush=True)
    sys.exit(code)


def _utf8_stdout():
    """The result lines carry Vietnamese text; on a Windows console or a redirected stdout (cp1252) printing them raised
    UnicodeEncodeError and stopped the run part-way (2026-11-24). The child processes already get PYTHONIOENCODING=utf-8
    (see `env` in main); this does the same for this process, without the caller setting anything."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):       # not a TextIOWrapper (e.g. captured by a harness) -> leave it
            pass


def main(argv=None):
    _utf8_stdout()
    ap = argparse.ArgumentParser(description="Run the whole test suite under net_guard")
    ap.add_argument("tests", nargs="*", help="test files (default: tests/test_*.py)")
    ap.add_argument("--out", help="write the results to a file")
    ap.add_argument("--one", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.one:
        run_one(a.one)
    tests = [os.path.abspath(t) for t in a.tests] or sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py")))
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=ROOT + os.pathsep + os.environ.get("PYTHONPATH", ""))
    out = open(a.out, "w", encoding="utf-8") if a.out else None
    n_fail, t0 = 0, time.time()
    for t in tests:
        rel = os.path.relpath(t, ROOT).replace("\\", "/")
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--one", t], cwd=ROOT, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=3600)
        lines = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.strip() and "Loading weights" not in ln]
        res = next((ln for ln in reversed(lines) if ln.startswith("@@RESULT")), f"@@RESULT exit=? (process {p.returncode})")
        last = next((ln for ln in reversed(lines) if not ln.startswith("@@RESULT")), "")
        ok = "exit=0" in res
        n_fail += not ok
        line = f"{rel} | {res[len('@@RESULT '):]} | {last[:160]}"
        print(line, flush=True)
        if out:
            out.write(line + "\n")
            out.flush()
        if not ok:
            print("\n".join(lines[-25:]), flush=True)
    summary = f"TOTAL: {len(tests) - n_fail}/{len(tests)} files passed, {time.time() - t0:.0f} seconds"
    print(summary)
    if out:
        out.write(summary + "\n")
        out.close()
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
