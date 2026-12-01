# -*- coding: utf-8 -*-
"""1.0.0: the VERSION file is the single source of the version — the Dockerfile (ARG VERSION -> the
org.opencontainers.image.version label) and both compose files (args.VERSION, the image tag) must match; the app reads
VERSION (footer, result JSON: run.app_version).
    python tests/run_all.py tests/test_version.py"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import config  # noqa: E402


def main():
    v = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", v), v
    assert config.app_version() == v
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(rf"^ARG VERSION={re.escape(v)}$", df, re.M), "Dockerfile: ARG VERSION khác tệp VERSION (chạy scripts/bump_version.py)"
    assert 'org.opencontainers.image.version="${VERSION}"' in df
    c1 = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert re.search(rf'^\s+VERSION: "{re.escape(v)}"$', c1, re.M) and f"image: citation-checker:{v}" in c1
    c2 = (ROOT / "docker-compose.image.yml").read_text(encoding="utf-8")
    assert f"image: citation-checker:{v}" in c2 and "build:" not in c2, "bản image không được có khối build"
    print(f"test_version: VERSION {v} matches Dockerfile, docker-compose.yml, docker-compose.image.yml; app_version {v} -- pass")


if __name__ == "__main__":
    main()
