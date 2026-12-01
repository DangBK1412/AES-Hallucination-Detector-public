# -*- coding: utf-8 -*-
"""
User LABEL store (BLIND / NORMAL mode) — the single source for measuring the system's TRUE accuracy later on.

Why blind mode exists: if a user sees the machine's verdict before clicking True/False, they anchor on that verdict
and the label set only measures AGREEMENT TENDENCY (acceptance level), not accuracy. BLIND mode: the human judges
BEFORE seeing what the machine says; it's only revealed after they click. BOTH verdicts are recorded.
The `mode` field distinguishes 'mù' (blind) and 'thường' (normal). ALL accuracy/agreement numbers are computed ONLY
from blind-mode labels (eval/measure_agreement.py).

Record model (JSON Lines, feedback/labels.jsonl). APPEND ONLY, NEVER EDITED:
  - the file is opened in 'a' mode; there is no edit/delete function; changing one's mind = writing a NEW line with
    `supersedes` pointing to the old line's id, the old line is KEPT UNCHANGED;
  - each line carries `prev` = sha256 of the immediately preceding line (a hash chain) so edits/deletions/insertions
    in the middle of the file are detected by verify_chain().
    (The older feedback store checker/feedback_store.py is also append-only but has NO hash chain, so it cannot
    detect manual edits made outside the tool; the new store can.)
Critical fields:
  code_version  = the code's commit hash at run time (+ '+dirty' if the working tree has uncommitted changes) —
                  without it, a label becomes meaningless as soon as the check logic changes;
  mode          = 'mù' (blind) | 'thường' (normal);
  holdout       = True/False decided RIGHT AT WRITE TIME (not split later): all labels for the SAME thesis go to the
                  same side (to avoid leakage between findings of one report); >= 1/3 of theses go into the holdout
                  set. The holdout set is NEVER used for tuning, only for measurement;
  machine       = the machine's verdict (always recorded, even in blind mode: it's only recorded, never displayed
                  before the human clicks);
  human         = 'có vấn đề' (has an issue) | 'không có vấn đề' (no issue) | 'không xác định được' (cannot determine);
  disagreement  = agree | báo nhầm (false positive) | bỏ sót (missed) | thiếu lực (lacks power) | lệch áp dụng
                  (applicability mismatch) (derived from machine x human, see classify()).
The 'free_issue' label (a free-text box per report: an issue the human sees that the system doesn't flag) is a
separate record kind.
DATA POLICY: only stores the file/finding hash + the EXACT related sentence (<=400) + a note (<=500) + the
reviewer's name; NEVER the thesis's full text.
"""
import datetime
import re
import hashlib
import json
import subprocess
import threading
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STORE_DIR = REPO / "feedback"
LABELS = STORE_DIR / "labels.jsonl"
MAX_SENTENCE, MAX_NOTE, MAX_NAME = 400, 500, 60
MODES = ("mù", "thường", "agent-judge")   # 2E-0: "agent-judge" = label from an agent acting as judge (only reads the grading packet, never sees the machine)
HUMAN = ("có vấn đề", "không có vấn đề", "không xác định được", "không áp dụng", "đúng loại", "sai loại",
         "có", "không có",   # 2C-5: rubric content question (the report does / doesn't have a passage that directly answers it)
         "trả lời trực tiếp", "một phần", "không trả lời")   # 2E-1 /verify2e: whether the judge's excerpt answers the question
HOLDOUT_MOD = 3            # 1/3 of theses go into the holdout set
_LOCK = threading.Lock()


def code_version():
    """The code's commit hash at run time (+dirty if there are uncommitted changes). No git -> 'unknown'."""
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO, capture_output=True, text=True, timeout=20).stdout.strip()
        return (h or "unknown") + ("+dirty" if dirty else "")
    except Exception:
        return "unknown"


def is_holdout(report_key):
    """Holdout decision based on the THESIS's hash: stable, decided right at write time, ~1/3."""
    return int(hashlib.sha256(("holdout|" + report_key).encode()).hexdigest(), 16) % HOLDOUT_MOD == 0


NOTE_MIN = 15


def note_required(human):
    """A note (>= NOTE_MIN characters) is required for EVERY answer other than «no issue», REGARDLESS of what the
    machine says. Deliberately takes ONLY `human`: if the note requirement depended on the machine's verdict (only
    requiring a note on disagreement), being forced to write a note would itself reveal that the machine said the
    opposite — breaking blind mode. The function has no machine parameter, so it cannot leak."""
    return human != "không có vấn đề"


def page_required(human):
    """The «Pages seen» field is required for EVERY answer (including «no issue» — a false positive without a note
    means the pages are the only evidence). Like note_required, deliberately takes ONLY `human`: not depending on
    the machine's verdict means it can't leak in blind mode."""
    return True


_PAGES_RE = re.compile(r"^\s*(\d{1,4})\s*(?:[-–]\s*(\d{1,4}))?\s*$")


def parse_pages(text, n_pages=None):
    """'90' or '14-89' -> (a, b); wrong format / outside 1..n_pages / a > b -> None."""
    m = _PAGES_RE.match(text or "")
    if not m:
        return None
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else a
    if a < 1 or b < a or (n_pages is not None and b > n_pages):
        return None
    return a, b


def note_ok(human, note):
    return (not note_required(human)) or len((note or "").strip()) >= NOTE_MIN


def _qd2020_hash():
    """content_hash of the QD 2020 (default) rubric — computed once, cached. Used as the 'missing rubric_hash = QD 2020' convention (round 32, task 4)."""
    if "h" not in _QD2020_HASH_CACHE:
        from checker import rubric_loader as rl
        rubric, errors = rl.load_rubric(rl.DEFAULT_RUBRIC_PATH)
        _QD2020_HASH_CACHE["h"] = rubric["content_hash"] if not errors else "sha256:qd2020-loi-nap"
    return _QD2020_HASH_CACHE["h"]


_QD2020_HASH_CACHE = {}


def rubric_hash_of(rec):
    """content_hash of the rubric that label `rec` belongs to. Convention: a missing 'rubric_hash' field (every label
    written BEFORE round 32) = QD 2020, the only rubric that existed at the time. NO guessing for the 'content' lane
    (it doesn't use a rubric) -- returns the value as-is if present, and otherwise also defaults to QD 2020 (a
    harmless value, only used to group labels by rubric)."""
    return rec.get("rubric_hash") or _qd2020_hash()


def classify(machine, human):
    """Three disagreement types + agreement. machine: 'không đạt' (fail) | 'đạt' (pass) | 'không áp dụng' (n/a) |
    'không kiểm được' (unknown) | 'có phát hiện' (has a finding, content lane)."""
    if human == "không xác định được":
        return "không xác định được"
    if human in ("có", "không có") or machine == "—":   # 2C-5 / 2E-0: comparison is done SEPARATELY by the measurement script (the machine's side isn't recorded in the label)
        return "đo riêng"
    if human in ("đúng loại", "sai loại"):     # a CLASSIFICATION question (content lane): the machine always says 'có phát hiện' with a specific type
        return "agree" if human == "đúng loại" else "báo nhầm"
    if human == "không áp dụng":   # the human judges: the clause does NOT apply to this report (round 24, task 2)
        if machine == "không áp dụng":
            return "agree"
        if machine in ("không đạt", "có phát hiện"):
            return "báo nhầm"        # the machine claims a violation of a clause that doesn't apply
        if machine == "không kiểm được":
            return "thiếu lực"
        return "lệch áp dụng"        # the machine says pass (proves compliance) while the clause doesn't apply: a wrong-premise claim, not a missed error
    prob = human == "có vấn đề"
    if machine in ("không đạt", "có phát hiện"):
        return "agree" if prob else "báo nhầm"
    if machine == "không kiểm được":
        return "thiếu lực"          # the machine says '?' but the human could determine it
    # the machine says pass or n/a. CONVENTION (round 24): machine "–" (n/a) + human "no violation" = agree (neither
    # reports a violation) BUT this is a WEAK agreement: it doesn't confirm the machine's "n/a" verdict.
    # measure_agreement reports weak-agreement counts separately; only machine "–" + human "n/a" is a STRONG
    # agreement on applicability.
    return "bỏ sót" if prob else "agree"


def _last_line(path):
    if not path.exists() or path.stat().st_size == 0:
        return None
    with open(path, "rb") as f:
        lines = f.read().splitlines()
    return lines[-1].decode("utf-8") if lines else None


def _append(rec, path=None):
    path = Path(path) if path else LABELS
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        last = _last_line(path)
        rec["id"] = uuid.uuid4().hex[:12]
        rec["prev"] = hashlib.sha256(last.encode("utf-8")).hexdigest()[:16] if last else "GENESIS"
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def _base(kind, mode, report_key, reviewer, version):
    reviewer = (reviewer or "").strip()[:MAX_NAME]
    if not reviewer:
        raise ValueError("cần tên người phán (nhãn phải có danh tính)")
    if mode not in MODES:
        raise ValueError(f"chế độ không hợp lệ: {mode!r}")
    return {"kind": kind, "ts": datetime.datetime.now().isoformat(timespec="seconds"), "mode": mode, "report_key": report_key,
            "holdout": is_holdout(report_key), "reviewer": reviewer, "code_version": version or code_version()}


ENTERED_BY = ("human", "agent")
MAX_BASIS = 300
FULL_TEXT_EXTRA = ("quote",)   # 2C-6: an extra field kept verbatim


def add_label(mode, report_key, reviewer, lane, ident, sub, sentence, machine, human, note="", supersedes=None, version=None, path=None, extra=None,
              entered_by="human", basis="", pages_seen=None, rubric_hash=None):
    """Writes a label. `machine` is ALWAYS recorded (even in blind mode: it's only revealed to the human after they
    click). Returns the record.
    entered_by: 'human' (default; label entered via the grading page) | 'agent' (an assistant enters it on the
    grader's behalf). Old labels without this field = 'human'.
    RULE (round 26): an agent may only write a label when `basis` is given (grounding that points to the grader's
    words) and ONLY in mode 'thường' (normal) — an agent always knows the machine's verdict so it can never be 'mù' (blind).
    rubric_hash (round 32, task 4): the content_hash of the rubric IN USE when the check produced this 'machine'
    verdict (meaningful only for the 'compliance' lane -- the content lane uses a prompt, not a rubric). None ->
    the field is NOT written; reading convention: a missing field = belongs to the QD 2020 rubric (see
    rubric_hash_of()), since every label written before round 32 was graded under the QD 2020 rubric (the only one
    that existed then). Old lines are NEVER edited to attach this field -- the 'missing = QD 2020' convention
    applies instead of rewriting history."""
    if human not in HUMAN:
        raise ValueError(f"phán quyết không hợp lệ: {human!r}")
    if entered_by not in ENTERED_BY:
        raise ValueError(f"entered_by không hợp lệ: {entered_by!r}")
    if entered_by == "agent":
        if not (basis or "").strip():
            raise ValueError("nhãn entered_by='agent' bắt buộc có basis trỏ về lời người chấm")
        if mode not in ("thường", "agent-judge"):
            raise ValueError("nhãn do agent ghi chỉ được ở mode 'thường' (agent đã biết phán quyết máy) hoặc 'agent-judge' "
                             "(giám khảo agent, 2E-0) — không bao giờ 'mù'")
    rec = _base("label", mode, report_key, reviewer, version)
    sentence = (sentence or "").strip()[:MAX_SENTENCE]
    rec.update({"lane": lane, "ident": ident, "sub": sub, "finding_key": hashlib.sha256(f"{lane}|{ident}|{sub}|{sentence}".encode()).hexdigest()[:16],
                "sentence": sentence, "machine": machine, "human": human, "disagreement": classify(machine, human),
                "note": (note or "").strip()[:MAX_NOTE], "supersedes": supersedes})
    rec["entered_by"] = entered_by
    if pages_seen:
        rec["pages_seen"] = str(pages_seen).strip()[:20]
    if rubric_hash:
        rec["rubric_hash"] = str(rubric_hash)
    if (basis or "").strip():   # agent: required (checked above); human: optional -- e.g. a 2D-4 re-grading label records the reason for re-grading
        rec["basis"] = basis.strip()[:MAX_BASIS]
    if extra:
        # 2C-6 task 4: 'quote' (the judge's verbatim excerpt) is not truncated; other fields keep the 120 limit
        rec["extra"] = {k: str(v) if k in FULL_TEXT_EXTRA else str(v)[:120] for k, v in extra.items()}
    return _append(rec, path)


def add_free_issue(mode, report_key, reviewer, text, version=None, path=None):
    """A free-text box per report: an issue the human sees that the system doesn't flag (a MISSED error that can't
    be detected any other way)."""
    rec = _base("free_issue", mode, report_key, reviewer, version)
    rec["text"] = (text or "").strip()[:MAX_NOTE]
    return _append(rec, path)


def read_all(path=None):
    path = Path(path) if path else LABELS
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def effective(recs):
    """Records still in effect: drops labels that were `supersedes`-ed (the old line still remains in the file)."""
    dead = {r["supersedes"] for r in recs if r.get("supersedes")}
    return [r for r in recs if r["id"] not in dead]


def verify_chain(path=None):
    """(ok, errors): checks the hash chain -- detects edits/deletions/insertions in the middle of the file."""
    path = Path(path) if path else LABELS
    if not path.exists():
        return True, []
    lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    errs, prev = [], "GENESIS"
    for i, l in enumerate(lines):
        r = json.loads(l)
        if r.get("prev") != prev:
            errs.append(f"dòng {i + 1}: prev không khớp (file bị sửa/xóa/chèn)")
        prev = hashlib.sha256(l.encode("utf-8")).hexdigest()[:16]
    return not errs, errs


def labeled_keys(report_key, reviewer, path=None):
    """Set of (lane, ident, sub, finding_key) that this person has already graded in this report (to remember
    where grading left off, so it isn't re-graded)."""
    return {r["finding_key"] for r in effective(read_all(path)) if r.get("kind") == "label" and r["report_key"] == report_key and r["reviewer"] == reviewer}
