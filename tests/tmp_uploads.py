# -*- coding: utf-8 -*-
"""2026-11-06 bug fix: web tests use a TEMPORARY upload folder instead of the real uploads/. Call use_tmp_uploads()
BEFORE `import app`: it points CITATION_UPLOAD_DIR (read by app.py at import time) at a fresh temp folder and deletes
that folder when the process exits."""
import atexit
import os
import shutil
import tempfile


def use_tmp_uploads(prefix="test_uploads_"):
    d = tempfile.mkdtemp(prefix=prefix)
    os.environ["CITATION_UPLOAD_DIR"] = d
    atexit.register(shutil.rmtree, d, True)
    return d
