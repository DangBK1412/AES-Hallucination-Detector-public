# -*- coding: utf-8 -*-
"""3B-7 task 3: eval/check_staged_private.py — the pre-commit check. A TEMPORARY git repo, FAKE "real-essay" sentences
(self-authored), no network.
    python eval/test_check_staged_private.py
  a. a clean staged file -> exit 0; a staged file containing a sample sentence -> exit 1, prints the path + the sentence
     count, NEVER the content
  b. a sentence inside a JSON string with escaped quotes -> still caught
  c. scans the STAGED version: the on-disk version has a sample sentence but the staged version is clean -> exit 0;
     the reverse -> exit 1
  d. a sample sentence whose hash is on the public list (--allow) -> skipped; the list only holds hashes, no text
  e. no sample-sentence file yet -> a warning, exit 0; --strict -> exit 2
  f. --build builds sample sentences from a source (every sentence ≥ 70 characters, dropping sentences with a URL)
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import check_staged_private as csp  # noqa: E402

# FAKE "real-essay" sentences: self-authored, ≥ 70 characters long
FAKE_PRIVATE = [
    "The orchard monitoring service collects humidity readings from every greenhouse sensor once per minute.",
    'Our team named the scheduler "Lantern" because it lights up idle worker nodes before each nightly batch run.',
]
CLEAN = "This file only contains self-written demo text that never appeared in any student report at all."


def _repo():
    d = Path(tempfile.mkdtemp(prefix="test_check_staged_"))
    for args in (["init", "-q"], ["config", "user.email", "t@example.invalid"], ["config", "user.name", "test"]):
        subprocess.run(["git", *args], cwd=d, check=True)
    src = d / "private_source.md"
    src.write_text("\n".join(FAKE_PRIVATE + ["Short line.", "See https://example.org/a-very-long-link-sentence-that-"
                                                          "should-be-skipped-by-the-builder for details please."]),
                   encoding="utf-8")
    probes = d / "probes.local.json"
    csp.build([str(src)], out=probes, root=d)
    return d, probes, d / "allow.json"


def _run(d, probes, allow, *extra):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = csp.main(["--repo", str(d), "--probes", str(probes), "--allow-file", str(allow), *extra])
    return rc, buf.getvalue()


def _stage(d, name, text):
    (d / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", name], cwd=d, check=True)


def test_a_clean_and_hit():
    d, probes, allow = _repo()
    _stage(d, "clean.txt", CLEAN)
    rc, out = _run(d, probes, allow)
    assert rc == 0 and out.startswith("ok: 1 tệp stage"), out
    _stage(d, "notes.md", "Intro.\n" + FAKE_PRIVATE[0] + "\nEnd.")
    rc, out = _run(d, probes, allow)
    assert rc == 1 and "notes.md | 1 câu" in out and "clean.txt" not in out, out
    assert "orchard" not in out and "humidity" not in out, out                   # the content isn't printed
    print("a. clean -> 0; has a sample sentence -> 1, only prints «notes.md | 1 câu» (no content) -- pass")


def test_b_json_escaped():
    d, probes, allow = _repo()
    _stage(d, "labels.json", json.dumps({"claims": [{"claim": FAKE_PRIVATE[1]}]}))     # has \" inside the JSON string
    rc, out = _run(d, probes, allow)
    assert rc == 1 and "labels.json | 1 câu" in out, out
    print("b. a sentence with escaped quotes inside JSON -> still caught -- pass")


def test_c_checks_staged_version():
    d, probes, allow = _repo()
    _stage(d, "a.txt", CLEAN)
    (d / "a.txt").write_text(FAKE_PRIVATE[0], encoding="utf-8")                 # only on disk, not staged
    rc, out = _run(d, probes, allow)
    assert rc == 0, out
    subprocess.run(["git", "add", "a.txt"], cwd=d, check=True)
    rc, out = _run(d, probes, allow)
    assert rc == 1 and "a.txt | 1 câu" in out, out
    print("c. scans the STAGED version: on disk but the stage is clean -> 0; in the stage -> 1 -- pass")


def test_d_public_allowlist():
    d, probes, allow = _repo()
    pub = d / "public_refs.txt"
    pub.write_text(FAKE_PRIVATE[0], encoding="utf-8")
    rc, out = _run(d, probes, allow, "--allow", str(pub))
    assert rc == 0 and "1 băm" in out, out
    raw = allow.read_text(encoding="utf-8")
    assert "orchard" not in raw and len(json.loads(raw)["sha256"]) == 1, raw      # hashes only, no text
    _stage(d, "x.md", FAKE_PRIVATE[0] + "\n" + FAKE_PRIVATE[1])
    rc, out = _run(d, probes, allow)
    assert rc == 1 and "x.md | 1 câu" in out, out                                 # the public sentence is skipped, the other is still caught
    print("d. a sentence whose hash is on the public list -> skipped; the list only holds hashes -- pass")


def test_e_missing_probes():
    d, _probes, allow = _repo()
    rc, out = _run(d, d / "khong_co.json", allow)
    assert rc == 0 and out.startswith("CẢNH BÁO"), out
    rc, out = _run(d, d / "khong_co.json", allow, "--strict")
    assert rc == 2, out
    print("e. missing sample-sentence file -> a warning, exit 0; --strict -> exit 2 -- pass")


def test_f_build():
    d, probes, _allow = _repo()
    p = json.loads(probes.read_text(encoding="utf-8"))["probes"]
    assert sorted(p) == sorted(s[:70] for s in FAKE_PRIVATE), list(p)              # drops short sentences + sentences with a URL
    print(f"f. --build: {len(p)} sample sentences (short ones and ones with a URL dropped) -- pass")


if __name__ == "__main__":
    test_a_clean_and_hit()
    test_b_json_escaped()
    test_c_checks_staged_version()
    test_d_public_allowlist()
    test_e_missing_probes()
    test_f_build()
    print("ALL PASS")
