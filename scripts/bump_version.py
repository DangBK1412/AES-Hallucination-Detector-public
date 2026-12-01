# -*- coding: utf-8 -*-
"""Bump the version: VERSION is the SINGLE SOURCE; this script copies its value into the places Docker needs it
hard-coded (the Dockerfile's ARG VERSION, args.VERSION and the image tag in both compose files).
tests/test_version.py checks that they all match.
    python scripts/bump_version.py 1.0.1      # write VERSION, then sync
    python scripts/bump_version.py            # just sync from the current VERSION"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
TARGETS = {
    "Dockerfile": [(r"^ARG VERSION=.*$", "ARG VERSION={v}")],
    "docker-compose.yml": [(r'^(\s+VERSION: )"[^"]*"$', r'\g<1>"{v}"'), (r"^(\s+image: citation-checker:).*$", r"\g<1>{v}")],
    "docker-compose.image.yml": [(r"^(\s+image: citation-checker:).*$", r"\g<1>{v}")],
}


def sync(v):
    for name, rules in TARGETS.items():
        p = ROOT / name
        s = p.read_text(encoding="utf-8")
        for pat, rep in rules:
            s, n = re.subn(pat, rep.replace("{v}", v), s, flags=re.M)
            if n == 0:
                raise SystemExit(f"{name}: version marker not found ({pat})")
        p.write_text(s, encoding="utf-8")


def main(argv):
    if argv:
        if not SEMVER.match(argv[0]):
            raise SystemExit(f"version must look like X.Y.Z, got {argv[0]!r}")
        (ROOT / "VERSION").write_text(argv[0] + "\n", encoding="utf-8")
    v = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    sync(v)
    print(f"version {v}: synced {', '.join(TARGETS)}")


if __name__ == "__main__":
    main(sys.argv[1:])
