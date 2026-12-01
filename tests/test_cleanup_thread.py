# -*- coding: utf-8 -*-
"""3B-6 task 0b / 3B-7 task 1: cleans up jobs on a BACKGROUND THREAD every hour (unified_web._cleanup_loop /
start_cleanup_thread). A mock clock, a temp folder, no network.
    python eval/test_cleanup_thread.py
  a. the cleanup loop with a mock clock, two jobs:
     - job A (every file written at t0): intact through hours 1–24; hour 25 -> deletes the WHOLE job folder
       (result.json, state.json, the annotated file)
     - job B (the annotated file + the AI temp folder at t0, result.json at t0 + 10 hours): hour 25 -> loses the
       annotated file + the AI temp folder, the result remains; hour 35 -> loses the whole folder
     each wait is exactly 3600 seconds; the loop stops when told to stop
  b. a job that failed partway through (no result.json): state.json older than 24 hours -> the job folder is deleted
  c. start_cleanup_thread: one background (daemon) thread per upload folder — calling register() again spawns no
     extra thread; the real thread runs the cleanup loop on a short interval
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import unified_web  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="test_cleanup_thread_"))
JOB_A = "0123456789abcdef0123456789abcdef"
JOB_B = "fedcba9876543210fedcba9876543210"


def _make_job(upload, job, t_marked, t_result=None, with_result=True):
    d = Path(upload) / "unified" / job
    (d / "ai_tmp_bo_lai").mkdir(parents=True, exist_ok=True)
    (d / "ai_tmp_bo_lai" / "sections.json").write_text("[]", encoding="utf-8")
    names = [unified_web.ANNOTATED_NAME, "state.json"] + (["result.json"] if with_result else [])
    for name in names:
        (d / name).write_bytes(b"x")
    t_result = t_marked if t_result is None else t_result
    for p in (d / unified_web.ANNOTATED_NAME, d / "ai_tmp_bo_lai"):
        os.utime(p, (t_marked, t_marked))
    for p in (d / "state.json", d / "result.json"):
        if p.exists():
            os.utime(p, (t_result, t_result))
    return d


def test_a_hourly_loop_with_fake_clock():
    upload = str(TMP / "a")
    t0 = time.time() - 100 * 3600                         # every timestamp is in the real past
    a = _make_job(upload, JOB_A, t0)
    b = _make_job(upload, JOB_B, t0, t_result=t0 + 10 * 3600)
    now = {"t": t0}
    waits, seen = [], {}

    def wait(seconds):                       # mocks threading.Event.wait: each "wait" advances the fake clock by `seconds`
        waits.append(seconds)
        if len(waits) > 40:
            return True                      # signals stop after 40 loops
        now["t"] += seconds
        return False

    orig = unified_web.cleanup_expired

    def spy(upload_folder, now=None, ttl_hours=unified_web.ANNOTATED_TTL_HOURS):
        n = orig(upload_folder, now=now, ttl_hours=ttl_hours)
        seen[round((now - t0) / 3600)] = (a.exists(), (b / unified_web.ANNOTATED_NAME).exists(),
                                          (b / "result.json").exists(), b.exists())
        return n
    unified_web.cleanup_expired = spy
    try:
        unified_web._cleanup_loop(upload, wait, clock=lambda: now["t"])
    finally:
        unified_web.cleanup_expired = orig
    assert set(waits) == {3600} and len(waits) == 41, waits
    assert all(seen[h] == (True, True, True, True) for h in range(1, 25)), [seen[h] for h in range(1, 25)]
    assert seen[25] == (False, False, True, True), seen[25]           # A loses the whole job; B loses the annotated file, keeps the result
    assert not (b / "ai_tmp_bo_lai").exists()
    assert all(seen[h] == (False, False, True, True) for h in range(25, 35)), [seen[h] for h in range(25, 35)]
    assert seen[35] == (False, False, False, False), seen[35]          # B: result.json is past 24 hours -> loses the whole job
    print("a. mock clock: waits 3600 s each loop; job A survives through hour 24, hour 25 loses the whole folder; "
          "job B loses the annotated file + the AI temp folder at hour 25 (result remains), loses the whole folder "
          "at hour 35; stops when told to -- pass")


def test_b_failed_job_without_result():
    upload = str(TMP / "b")
    d = _make_job(upload, JOB_A, time.time() - 25 * 3600, with_result=False)
    assert unified_web.cleanup_expired(upload) == 1 and not d.exists()
    fresh = _make_job(upload, JOB_B, time.time() - 3600, with_result=False)
    assert unified_web.cleanup_expired(upload) == 0 and fresh.exists()
    print("b. a job with no result.json: state.json older than 24 hours -> the folder is deleted; only 1 hour old -> kept -- pass")


def test_c_one_thread_per_folder():
    upload = str(TMP / "c")
    t1, stop1 = unified_web.start_cleanup_thread(upload, interval_s=0.05)
    t2, _ = unified_web.start_cleanup_thread(upload, interval_s=0.05)
    assert t1 is t2 and t1.daemon and t1.is_alive()
    d = _make_job(upload, JOB_A, time.time() - 25 * 3600)
    t_end = time.time() + 5
    while d.exists() and time.time() < t_end:
        time.sleep(0.05)
    stop1.set()
    t1.join(2)
    assert not d.exists() and not t1.is_alive()
    print("c. one background daemon thread per folder; the real thread cleans up an expired job then stops when told to -- pass")


if __name__ == "__main__":
    test_a_hourly_loop_with_fake_clock()
    test_b_failed_job_without_result()
    test_c_one_thread_per_folder()
    print("ALL PASS")
