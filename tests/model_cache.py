# -*- coding: utf-8 -*-
"""Model weights are NOT in the repo (MiniCheck roberta-large > 1 GB, downloaded into hallucination_checker/ckpts/ on the
first run with network access). Tests that need the model call minicheck_available(); if unavailable -> print "SKIPPED" with
the reason and exit 0 (net_guard below prevents the download)."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MINICHECK_DIR = os.path.join(ROOT, "hallucination_checker", "ckpts", "models--lytang--MiniCheck-RoBERTa-Large")


def minicheck_available():
    return os.path.isdir(MINICHECK_DIR)


def skip_without_minicheck(name):
    if not minicheck_available():
        print(f"{name}: SKIPPED - MiniCheck weights not found ({os.path.relpath(MINICHECK_DIR, ROOT)}); "
              "run the app once with network access to download them, then rerun the test.")
        raise SystemExit(0)
