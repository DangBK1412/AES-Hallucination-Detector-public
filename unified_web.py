# -*- coding: utf-8 -*-
"""
3B-4: THE UNIFIED UI — the upload page (GET /), running it (POST /run), the waiting/result page (GET /r/<job>),
progress (GET /r/<job>/status), downloading the result (GET /r/<job>.json). Runs checker/unified_run.run_unified on
a background thread; progress comes from its progress parameter.

- A PDF is required, a rubric is optional (PDF/XLSX/DOCX). No rubric -> only the citation score, no LLM call.
- Online lookup is ON by default (only sends title, author, DOI); "Use external AI service" still can't be turned on
  from here (3B-6).
- Each job gets its own folder <upload_folder>/unified/<job>/: state.json (status + progress, re-readable on page
  reload / application restart) and result.json. The uploaded file is DELETED as soon as the run finishes
  (success or failure).
- 3B-5: the ANNOTATED PDF (a copy of the submission, highlighted by status) is stored in the job folder
  (ANNOTATED_NAME), self-deleting after ANNOTATED_TTL_HOURS hours (cleaned up on application startup and whenever a
  new job is created). 3B-7: result.json also self-deletes after ANNOTATED_TTL_HOURS hours — the whole job folder
  (result, state, the annotated file) is deleted. Download: GET /r/<job>.pdf. The user deleting a result:
  POST /r/<job>/delete (deletes the annotated PDF + JSON + the job's state).
- 3B-6: a BACKGROUND THREAD also cleans up expired annotated files every CLEANUP_INTERVAL_S seconds (on top of the
  cleanup on startup / on a new job).
- 3B-6: "Use external AI service" — the submission is only sent to OpenAI when the form has BOTH external_ai AND
  ai_consent (checked on the server, not just in JS); missing consent -> the AI-comment step is skipped, with the
  reason "consent not confirmed".
- An offline demo: set CITATION_REPLAY=<a recorded response file> (e.g. eval/fixtures/demo_essay_responses.json) ->
  lookups return the recorded response instead of calling the network (checker/lookup_replay.replay).
The web layer ONLY calls the eval/ module (unified_run) — it never duplicates its logic.
"""
import datetime
import json
import os
import re
import shutil
import threading
import time
import traceback
import uuid

from flask import abort, flash, jsonify, redirect, render_template, request, send_file, url_for

RUBRIC_EXTENSIONS = (".pdf", ".xlsx", ".docx")
_JOB_ID = re.compile(r"^[0-9a-f]{32}$")
_STATE_LOCK = threading.Lock()
ANNOTATED_NAME = "bai_nop_danh_dau.pdf"
from checker import config as _config   # 1.0.0: 3-layer configuration
ANNOTATED_TTL_HOURS = _config.get("app.result_ttl_hours")
CLEANUP_INTERVAL_S = _config.get("app.cleanup_interval_s")
AI_TMP_PREFIX = "ai_tmp_"                                   # the AI-comment step's (checker/ai_comment) temp folder inside a job
_CLEANERS = {}                                              # upload folder -> background cleanup thread (one thread per folder)

# The steps shown on the waiting page (key = run_unified's step name; "Extract PDF" merges text_layer + extract)
# English UI: the display label is in English; the state value stored in state.json / the /status API is unchanged.
UI_STEPS = [
    ("pdf", "Extract PDF", ("text_layer", "extract")),
    ("references", "Split reference list", ("references",)),
    ("verify", "Look up sources", ("verify",)),
    ("score", "Score", ("score",)),
    ("content", "Content (rubric)", ("content",)),
    ("ai_comment", "AI comments", ("ai_comment",)),
    ("annotate", "Annotate PDF", ("annotate",)),
]
_STEP_TO_UI = {s: key for key, _label, steps in UI_STEPS for s in steps}

# the step-state CSS class (waiting page; the same map is sent to the page JS via wait_view js_ui["css"])
STATE_CSS = {"chờ": "waiting", "đang chạy": "running", "xong": "done", "bỏ qua": "skipped", "đang tắt": "off",
             "lỗi": "error"}
# the (English) display label for a step state; the key is the value stored in state.json
STATE_LABEL = {"chờ": "waiting", "đang chạy": "running", "xong": "done", "bỏ qua": "skipped", "đang tắt": "off",
               "lỗi": "error"}
# skip reasons / fixed backend messages -> English for display (the stored JSON data itself is unchanged)
_MESSAGE_EN = {
    "chưa xác nhận đồng ý": "consent not confirmed",
    "chưa cấu hình khóa dịch vụ AI": "AI service key not configured",
    "chưa bật «Dùng dịch vụ AI bên ngoài»": "«Use external AI service» is off",
    "bài nộp không đọc được — không gửi đi": "the submission could not be read — nothing was sent",
}
DETAIL_STORE_MAX = 2000             # cap on a step detail stored in state.json (display clipping: ui_view.clip_detail)
_MESSAGE_EN_RE = [
    (re.compile(r"^Không mở được tệp bài nộp: tệp PDF bị hỏng hoặc không phải PDF \((.*)\)\.$", re.S),
     r"Could not open the submission: the PDF is broken or is not a PDF (\1)."),
    (re.compile(r"^Không trích được nội dung bài nộp từ PDF \((.*)\)\.$", re.S),
     r"Could not extract the submission's content from the PDF (\1)."),
    (re.compile(r"^Lỗi khi tách danh mục tài liệu tham khảo \((.*)\)\.$", re.S), r"Error while splitting the reference list (\1)."),
    (re.compile(r"^Lỗi khi tra cứu nguồn \((.*)\)\.$", re.S), r"Error while looking up sources (\1)."),
    (re.compile(r"^Lỗi khi chấm điểm trích dẫn \((.*)\)\.$", re.S), r"Error while scoring citations (\1)."),
    (re.compile(r"^Lỗi khi tạo nhận xét AI \((.*)\)\.$", re.S), r"Error while creating AI comments (\1)."),
    (re.compile(r"^Một số nguồn tra cứu không trả lời: (.+)\. Các mục liên quan chưa được kiểm chứng\.$"),
     r"Some lookup sources did not respond: \1. The affected entries have not been verified."),
    (re.compile(r"^(\d+)/(\d+) mục không tra cứu được \(lỗi mạng hoặc dịch vụ\) — ghi là «Không kiểm được», chưa kết luận\.$"),
     r"\1/\2 entries could not be looked up (network or service error) — marked «Unverifiable», no conclusion."),
    (re.compile(r"^Nhận xét AI: (\d+)/(\d+) khối không phân tích được \((.*)\); kết quả chỉ gồm các khối còn lại\.$"),
     r"AI comments: \1/\2 chunks could not be analysed (\3); results cover the remaining chunks only."),
    (re.compile(r"^Nhận xét AI quá thời gian \((.+) giây\); (\d+)/(\d+) khối chưa phân tích được\.$"),
     r"AI comments timed out (\1 s); \2/\3 chunks were not analysed."),
    (re.compile(r"^Lỗi dịch vụ OpenAI \((.+?)\): mọi khối đều lỗi \((.*)\)\.$"),
     r"OpenAI service error (\1): every chunk failed (\2)."),
    (re.compile(r"^Không tạo được PDF có đánh dấu \((.*)\)\.$", re.S), r"Could not create the annotated PDF (\1)."),
    (re.compile(r"^Không tính được độ gần nghĩa của câu trích \((.*)\)\.$", re.S),
     r"Could not compute how close the citing sentences are to the sources (\1)."),
    (re.compile(r"^Lỗi khi kiểm tra: (.*)$", re.S), r"Error while checking: \1"),
    (re.compile(r"^Tệp PDF này không có lớp chữ \(text layer\): chỉ (\d+)/(\d+) trang có chữ đọc được "
                r"\(có thể là bản quét hoặc xuất dưới dạng ảnh\)\. Công cụ đọc phông chữ, lề, dãn dòng, trích dẫn… "
                r"từ lớp chữ nên KHÔNG kiểm tra được bài này\. Đây KHÔNG phải kết luận rằng bài vi phạm quy định "
                r"— hãy nộp bản PDF xuất trực tiếp từ Word\.$"),
     r"This PDF has no text layer: only \1/\2 pages have readable text (it may be a scan or exported as images). "
     r"The tool reads font, margins, line spacing, citations… from the text layer, so it CANNOT check this "
     r"submission. This is NOT a conclusion that the submission violates the regulations — please submit a PDF "
     r"exported directly from Word."),
]


def message_en(msg):
    """Fixed backend messages -> English for display; any other message is returned unchanged."""
    if not msg:
        return msg
    if msg in _MESSAGE_EN:
        return _MESSAGE_EN[msg]
    for pat, rep in _MESSAGE_EN_RE:
        if pat.match(msg):
            return pat.sub(rep, msg)
    return msg


def _job_dir(upload_folder, job_id):
    if not _JOB_ID.match(job_id or ""):
        abort(404)
    return os.path.join(upload_folder, "unified", job_id)


def _read_state(upload_folder, job_id):
    p = os.path.join(_job_dir(upload_folder, job_id), "state.json")
    if not os.path.isfile(p):
        return None
    with _STATE_LOCK, open(p, encoding="utf-8") as f:
        return json.load(f)


def _write_state(upload_folder, job_id, state):
    d = _job_dir(upload_folder, job_id)
    tmp = os.path.join(d, "state.json.tmp")
    with _STATE_LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(d, "state.json"))


def _new_state(pdf_name, rubric_name, online_lookup, external_ai=False, ai_consent=False):
    steps = {key: {"label": label, "state": "chờ"} for key, label, _ in UI_STEPS}
    if not rubric_name:
        steps["content"]["state"] = "bỏ qua"
    if not external_ai:
        steps["ai_comment"]["state"] = "đang tắt"
    return {"status": "queued", "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "files": {"pdf": pdf_name, "rubric": rubric_name}, "online_lookup": online_lookup,
            "external_ai": bool(external_ai), "ai_consent": bool(ai_consent),
            "steps": steps, "n_refs": None, "verify": {"done": 0, "total": 0}, "ai": {"done": 0, "total": 0},
            "message": None}


def _on_progress(upload_folder, job_id, ev):
    """run_unified's progress(event) -> updates state.json (re-readable on page reload)."""
    st = _read_state(upload_folder, job_id) or {}
    key = _STEP_TO_UI.get(ev.get("step"))
    if not key:
        return
    step = st["steps"][key]
    if step["state"] in ("bỏ qua", "đang tắt"):
        return
    if ev["phase"] == "start":
        step["state"] = "đang chạy"
    elif ev["phase"] == "error":                           # 3B-4d: a step failed — the other steps still run
        step["state"] = "lỗi"
        step["detail"] = str(ev.get("message") or "")[:DETAIL_STORE_MAX]    # full text: clipped only for display, after translation
    elif ev["phase"] == "skip":                            # 3B-6: a skipped step with a reason (e.g. consent not confirmed)
        step["state"] = "bỏ qua"
        step["detail"] = str(ev.get("message") or "")[:DETAIL_STORE_MAX]
    elif ev["phase"] == "end" and not (key == "pdf" and ev["step"] == "text_layer"):
        step["state"] = "xong"
    if ev["step"] == "references" and ev["phase"] == "end":
        st["n_refs"] = ev.get("n")
    if ev["step"] == "verify" and "done" in ev:
        st["verify"] = {"done": ev["done"], "total": ev["total"]}
    if ev["step"] == "ai_comment" and "done" in ev:          # 3B-6: progress by block
        st["ai"] = {"done": ev["done"], "total": ev["total"]}
    _write_state(upload_folder, job_id, st)


def _run_job(upload_folder, job_id, pdf_path, rubric_path):
    from check_web import _RUN_LOCK          # one run at a time (LLM + PyMuPDF), shared with /check
    from checker.unified_run import run_unified
    st = _read_state(upload_folder, job_id)
    d = _job_dir(upload_folder, job_id)
    try:
        with _RUN_LOCK:
            st["status"] = "running"
            _write_state(upload_folder, job_id, st)
            replay_path = _config.get("lookup.replay_file")   # the CITATION_REPLAY environment variable
            if replay_path and st["online_lookup"]:
                from checker import lookup_replay
                ctx_mgr = lookup_replay.replay(replay_path)
            else:
                import contextlib
                ctx_mgr = contextlib.nullcontext()
            with ctx_mgr:
                res = run_unified(pdf_path, rubric_path, online_lookup=st["online_lookup"],
                                  external_ai=bool(st.get("external_ai")), ai_consent=bool(st.get("ai_consent")),
                                  progress=lambda ev: _on_progress(upload_folder, job_id, ev),
                                  annotated_pdf=os.path.join(d, ANNOTATED_NAME), job_dir=d)
        # the user's uploaded filename (not the internal storage name) in run.files
        res["run"]["files"] = {"pdf": st["files"]["pdf"], "rubric": st["files"]["rubric"]}
        with open(os.path.join(d, "result.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        st = _read_state(upload_folder, job_id)
        st["status"] = "done"
        st["finished"] = datetime.datetime.now().isoformat(timespec="seconds")
    except Exception as e:
        st = _read_state(upload_folder, job_id) or st
        st["status"] = "error"
        st["message"] = f"Lỗi khi kiểm tra: {type(e).__name__}: {str(e)[:200]}"   # 3B-4d: a specific reason, not a generic one
        st["detail"] = traceback.format_exc()[-2000:]
    finally:
        for p in (pdf_path, rubric_path):                   # deletes the uploaded files when done (keeping the state/result JSON)
            if p and os.path.isfile(p):
                os.remove(p)
    _write_state(upload_folder, job_id, st)


def cleanup_expired(upload_folder, now=None, ttl_hours=ANNOTATED_TTL_HOURS):
    """3B-5 task 2: delete an annotated PDF older than ttl_hours (by the file's write time) -> count of files/folders deleted.
    3B-7 task 1: result.json older than ttl_hours -> delete the WHOLE job folder (result.json, state.json, the
    annotated file); a job with no result.json (failed partway through) whose state.json is expired is deleted too.
    A still-running job always has a freshly-written state.json."""
    root = os.path.join(upload_folder, "unified")
    if not os.path.isdir(root):
        return 0
    now = time.time() if now is None else now
    ttl = ttl_hours * 3600
    n = 0
    for job_id in os.listdir(root):
        if not _JOB_ID.match(job_id):
            continue
        jd = os.path.join(root, job_id)
        res_p, st_p = os.path.join(jd, "result.json"), os.path.join(jd, "state.json")
        anchor = res_p if os.path.isfile(res_p) else (st_p if os.path.isfile(st_p) else None)
        if anchor and now - os.path.getmtime(anchor) > ttl:
            shutil.rmtree(jd, ignore_errors=True)
            n += 1
            continue
        p = os.path.join(root, job_id, ANNOTATED_NAME)
        if os.path.isfile(p) and now - os.path.getmtime(p) > ttl_hours * 3600:
            try:
                os.remove(p)
                n += 1
            except OSError:
                pass
        # 3B-6: a leftover AI-comment-step temp folder (e.g. the app shut down partway through) -> deleted on the same expiry
        for name in os.listdir(jd) if os.path.isdir(jd) else []:
            q = os.path.join(jd, name)
            if name.startswith(AI_TMP_PREFIX) and os.path.isdir(q) and now - os.path.getmtime(q) > ttl_hours * 3600:
                shutil.rmtree(q, ignore_errors=True)
                n += 1
    return n


def _cleanup_loop(upload_folder, wait, clock=time.time, interval_s=CLEANUP_INTERVAL_S):
    """3B-6 task 0b: a background thread — cleans up once every interval_s seconds. `wait(seconds)` returns True when
    it should stop (threading.Event.wait); `clock()` gives the current time (tests pass a fake clock)."""
    while not wait(interval_s):
        try:
            cleanup_expired(upload_folder, now=clock())
        except Exception:
            pass


def start_cleanup_thread(upload_folder, interval_s=CLEANUP_INTERVAL_S):
    """Only one cleanup thread per upload folder (register() called multiple times in a test spawns no extra thread)."""
    key = os.path.abspath(upload_folder)
    if key in _CLEANERS and _CLEANERS[key][0].is_alive():
        return _CLEANERS[key]
    stop = threading.Event()
    t = threading.Thread(target=_cleanup_loop, args=(upload_folder, stop.wait), kwargs={"interval_s": interval_s},
                         name="unified-cleanup", daemon=True)
    t.start()
    _CLEANERS[key] = (t, stop)
    return _CLEANERS[key]


def _load_result(upload_folder, job_id):
    p = os.path.join(_job_dir(upload_folder, job_id), "result.json")
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def register(app, upload_folder):
    import mimetypes
    import ui_i18n
    # 3C, version 3: pdf.js is an ES module (.mjs); Windows can report .mjs as text/plain -> the browser refuses to load the module
    mimetypes.add_type("text/javascript", ".mjs")
    ui_i18n.register(app)                                   # 3C: vi/en UI text (static/i18n), chosen via ?lang=
    # 1.0.0: the version in the footer; a feature that needs a key (OPENAI_API_KEY, SERPAPI_KEY) is turned off with a reason when the key is missing
    app.context_processor(lambda: {"app_version": _config.app_version(), "feat": _config.features()})
    cleanup_expired(upload_folder)                          # 3B-5: clean up expired annotated PDFs on application startup
    start_cleanup_thread(upload_folder)                     # 3B-6: and every hour on a background thread

    @app.route("/", methods=["GET"])
    def unified_index():
        return render_template("unified_index.html", ttl_hours=ANNOTATED_TTL_HOURS)

    @app.route("/run", methods=["POST"])
    def unified_run_job():
        fp, fr = request.files.get("pdf"), request.files.get("rubric")
        if not fp or not fp.filename or os.path.splitext(fp.filename)[1].lower() != ".pdf":
            flash("flash.chon_pdf")
            return redirect(url_for("unified_index"))
        rext = os.path.splitext(fr.filename)[1].lower() if fr and fr.filename else ""
        if rext and rext not in RUBRIC_EXTENSIONS:
            flash("flash.rubric_sai")
            return redirect(url_for("unified_index"))
        cleanup_expired(upload_folder)                      # 3B-5: and whenever a new job is created
        job_id = uuid.uuid4().hex
        d = os.path.join(upload_folder, "unified", job_id)
        os.makedirs(d, exist_ok=True)
        pdf_path = os.path.join(d, "upload.pdf")
        fp.save(pdf_path)
        rubric_path = None
        if rext:
            rubric_path = os.path.join(d, f"rubric{rext}")
            fr.save(rubric_path)
        online = request.form.get("online_lookup") is not None
        # 3B-6: only sent out when BOTH the toggle and consent are present — checked on the server
        external_ai = request.form.get("external_ai") is not None
        ai_consent = external_ai and request.form.get("ai_consent") is not None
        _write_state(upload_folder, job_id, _new_state(fp.filename, fr.filename if rext else None, online,
                                                       external_ai=external_ai, ai_consent=ai_consent))
        threading.Thread(target=_run_job, args=(upload_folder, job_id, pdf_path, rubric_path), daemon=True).start()
        return redirect(url_for("unified_view", job_id=job_id))

    @app.route("/r/<job_id>/status", methods=["GET"])
    def unified_status(job_id):
        st = _read_state(upload_folder, job_id)
        if st is None:
            return jsonify({"status": "unknown"}), 404
        import ui_view
        out = {k: st.get(k) for k in ("status", "steps", "n_refs", "verify", "ai", "message")}
        # English UI: adds English labels/reasons/messages, the original fields are unchanged
        out["steps"] = {k: dict(v, state_en=STATE_LABEL.get(v.get("state"), v.get("state")),
                                detail=ui_view.clip_detail(v.get("detail")),
                                detail_en=ui_view.clip_detail(message_en(v.get("detail"))))
                        for k, v in (st.get("steps") or {}).items()}
        out["message_en"] = message_en(st.get("message"))
        return jsonify(out)

    @app.route("/r/<job_id>.json", methods=["GET"])
    def unified_json(job_id):
        p = os.path.join(_job_dir(upload_folder, job_id), "result.json")
        if not os.path.isfile(p):
            abort(404)
        return send_file(p, mimetype="application/json", as_attachment=True, download_name=f"ket_qua_{job_id[:8]}.json")

    @app.route("/r/<job_id>.pdf", methods=["GET"])
    def unified_pdf(job_id):
        p = os.path.join(_job_dir(upload_folder, job_id), ANNOTATED_NAME)
        if not os.path.isfile(p):
            abort(404)
        return send_file(p, mimetype="application/pdf", as_attachment=True,
                         download_name=f"danh_dau_{job_id[:8]}.pdf")

    @app.route("/r/<job_id>/xem.pdf", methods=["GET"])
    def unified_pdf_view(job_id):
        """3C: the same annotated PDF file, opened directly in the browser's PDF viewer (an iframe on the result page, #page=N).
        Creates no new file: it's the one in the job folder, self-deleting with the job after ANNOTATED_TTL_HOURS hours."""
        p = os.path.join(_job_dir(upload_folder, job_id), ANNOTATED_NAME)
        if not os.path.isfile(p):
            abort(404)
        resp = send_file(p, mimetype="application/pdf", as_attachment=False, download_name=f"danh_dau_{job_id[:8]}.pdf")
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.route("/r/<job_id>/delete", methods=["POST"])
    def unified_delete(job_id):
        st = _read_state(upload_folder, job_id)
        if st is None:
            flash("flash.khong_thay")
            return redirect(url_for("unified_index"))
        if st.get("status") not in ("done", "error"):
            flash("flash.dang_chay")
            return redirect(url_for("unified_view", job_id=job_id))
        remove_job(upload_folder, job_id)
        flash("flash.da_xoa")
        return redirect(url_for("unified_index"))

    @app.route("/r/<job_id>", methods=["GET"])
    def unified_view(job_id):
        st = _read_state(upload_folder, job_id)
        if st is None:
            flash("flash.khong_thay")
            return redirect(url_for("unified_index"))
        if st["status"] != "done":
            import ui_i18n
            import ui_view
            wv = ui_view.wait_view(st, UI_STEPS, STATE_CSS, message_en, ui_i18n.current_lang())
            wv["js_ui"]["status_url"] = url_for("unified_status", job_id=job_id)
            return render_template("unified_wait.html", job_id=job_id, st=st, **wv)
        res = _load_result(upload_folder, job_id)
        import ui_i18n
        import ui_view
        d = _job_dir(upload_folder, job_id)
        has_pdf = os.path.isfile(os.path.join(d, ANNOTATED_NAME))
        online = bool((res.get("run") or {}).get("online_lookup"))
        expires = datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(d, "result.json"))
                                                  + ANNOTATED_TTL_HOURS * 3600).strftime("%H:%M, %d/%m/%Y")
        return render_template("unified_result.html", job_id=job_id, st=st, res=res, has_pdf=has_pdf, online=online,
                               ann=(res.get("run") or {}).get("annotation") or {}, ttl_hours=ANNOTATED_TTL_HOURS,
                               expires=expires, message_en=message_en,
                               rv=ui_view.panel_view(res, online, ui_i18n.current_lang(), message_en))


def remove_job(upload_folder, job_id):
    """Permanently delete a job's folder: the annotated PDF, result.json, state.json (the "Delete this result" button; also used in tests)."""
    shutil.rmtree(_job_dir(upload_folder, job_id), ignore_errors=True)
