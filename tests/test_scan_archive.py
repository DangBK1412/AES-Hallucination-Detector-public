# -*- coding: utf-8 -*-
"""3B-7 task 4: /scan (the old LAB page) only saves the Markdown + split sections to output/ when EXPLICITLY
enabled (CITATION_LAB=1 AND CITATION_SCAN_ARCHIVE=1). The output/, logs/, uploads/ folders are all TEMPORARY;
lookup is off; under net_guard.
    python eval/test_scan_archive.py
  a. CITATION_LAB=1, CITATION_SCAN_ARCHIVE not set -> /scan finishes, output/ is EMPTY, no temp Markdown file left behind
  b. CITATION_LAB=1 + CITATION_SCAN_ARCHIVE=1 -> output/ has <date>_<name>.md and <date>_<name>_sections.json
  c. user mode: /scan is 404, even with CITATION_SCAN_ARCHIVE=1
"""
import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/
from tests import net_guard  # noqa: E402
from tests.test_unified_run import _default_scan_form, _patched  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"


@contextlib.contextmanager
def _env(**kv):
    old = {k: os.environ.get(k) for k in kv}
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _scan(**env):
    import app as app_module
    out, logs, up = (tempfile.mkdtemp(prefix=f"test_scan_archive_{n}_") for n in ("out", "logs", "up"))
    tmp_before = set(os.listdir(tempfile.gettempdir()))
    with contextlib.ExitStack() as st:
        st.enter_context(_env(**env))
        st.enter_context(_patched(app_module, "OUTPUT_FOLDER", out))
        st.enter_context(_patched(app_module, "LOG_FOLDER", logs))
        st.enter_context(_patched(app_module, "render_template", lambda name, **kw: "ok"))
        st.enter_context(net_guard.block_external())
        st.enter_context(contextlib.redirect_stdout(io.StringIO()))
        old_up = app_module.app.config["UPLOAD_FOLDER"]
        app_module.app.config["UPLOAD_FOLDER"] = up
        try:
            data = dict(_default_scan_form(), file=(open(PDF, "rb"), PDF.name), disable_crossref="1")
            r = app_module.app.test_client().post("/scan", data=data, content_type="multipart/form-data")
            data["file"][0].close()
        finally:
            app_module.app.config["UPLOAD_FOLDER"] = old_up
    new_tmp = [n for n in set(os.listdir(tempfile.gettempdir())) - tmp_before if n.startswith("scan_") and n.endswith(".md")]
    return r.status_code, sorted(os.listdir(out)), new_tmp


def test_a_lab_default_no_archive():
    code, files, tmp_md = _scan(CITATION_LAB="1", CITATION_SCAN_ARCHIVE=None)
    assert code == 200 and files == [] and tmp_md == [], (code, files, tmp_md)
    print("a. LAB, không bật lưu: /scan chạy xong, output/ rỗng, không còn tệp Markdown tạm -- pass")


def test_b_lab_archive_on():
    code, files, _ = _scan(CITATION_LAB="1", CITATION_SCAN_ARCHIVE="1")
    assert code == 200 and len(files) == 2, (code, files)
    assert files[0].endswith("_golden_thesis_2026-09-24.md") and files[1].endswith("_golden_thesis_2026-09-24_sections.json")
    print(f"b. LAB + CITATION_SCAN_ARCHIVE=1: output/ có {files} -- pass")


def test_c_user_mode_404():
    code, files, _ = _scan(CITATION_LAB=None, CITATION_SCAN_ARCHIVE="1")
    assert code == 404 and files == [], (code, files)
    print("c. chế độ người dùng: /scan 404 (dù đặt CITATION_SCAN_ARCHIVE=1), output/ rỗng -- pass")


if __name__ == "__main__":
    test_a_lab_default_no_archive()
    test_b_lab_archive_on()
    test_c_user_mode_404()
    print("ALL PASS")
