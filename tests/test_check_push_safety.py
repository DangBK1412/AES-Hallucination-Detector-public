# -*- coding: utf-8 -*-
"""1.0.0: tests/check_push_safety.py blocks exactly what it should on a TEMPORARY git repo (fake keys, no real values).
    python tests/run_all.py tests/test_check_push_safety.py"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import check_push_safety as cps  # noqa: E402

FILES = {
    "README.md": "sạch",
    "config/default.json": '{"app": {"host": "127.0.0.1"}, "_note": "không có khóa"}',
    "config/local.json": '{"app": {"host": "0.0.0.0"}}',
    "sub/.env": "OPENAI_API_KEY=x",
    "uploads/bai.pdf": "%PDF-1.4",
    # FAKE keys assembled at runtime, so this test file itself isn't blocked by the scan
    "a.py": 'KEY = "' + "sk" + '-test-KHONGPHAIKHOATHAT0123456789"',
    "b.txt": "MONGODB_URI=mongodb" + "://nguoi:matkhaugia" + "@db:27017",
    "c.json": '{"serpapi_key": "' + "ab" * 32 + '"}',
    "d.json": '{"api_key": "gia-tri-gia-12345"}',
    "e.json": '{"api_key": ""}',
}


def main():
    with tempfile.TemporaryDirectory() as d:
        for name, text in FILES.items():
            p = Path(d) / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        for cmd in (["init", "-q"], ["add", "-A", "-f"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "t"]):
            subprocess.run(["git", *cmd], cwd=d, check=True, capture_output=True)
        files, problems = cps.scan("HEAD", d)
    hit = {f for f, _ in problems}
    assert hit == {"config/local.json", "sub/.env", "uploads/bai.pdf", "a.py", "b.txt", "c.json", "d.json"}, sorted(problems)
    assert "README.md" not in hit and "config/default.json" not in hit and "e.json" not in hit
    print(f"test_check_push_safety: {len(problems)} problems in the right places (local.json, .env, uploads/, sk-, MONGODB_URI "
          "with a password, keys in JSON); clean files not blocked -- pass")


if __name__ == "__main__":
    main()
