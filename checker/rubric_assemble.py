# -*- coding: utf-8 -*-
"""
Assembles extracted (LLM) + approved (human) criteria into 1 valid rubric for checker/rubric_loader.py (round 33
"2A-2", task 3/4).

IMPORTANT LIMITATION (measured while building this, reported honestly -- NOT hidden): a rubric criterion's
`check.function` must have an `id`/`sub` that EXACTLY MATCHES the clause_id/sub that function ACTUALLY emits at run
time (hardcoded in compliance_checks_v1.py), because `run_all(rubric_path=...)` filters findings by the exact
(id, sub) pair declared in the rubric (2A-1b). Some functions emit MULTIPLE (id,sub) pairs from a single call
(e.g. `check_required_sections` -> 8 different items, `check_reference_formats` -> 7 different source types,
DEPENDING ON THE SUBMISSION'S DATA, not on the rubric) -- for these functions, 1 criterion the LLM extracted (1
quote) CANNOT be precisely attributed to a specific (id,sub), so assembly GENERATES THE WHOLE list of that
function's possible (id,sub) pairs, sharing the SAME quote/params -- BROADER THAN REALITY (an "extra" criterion
when measured in Task 5), not a mis-assembly of one specific item. This is recorded on each criterion via the
`_fanout` field (bool) so the review screen can show a dedicated warning.
"""
import json
from pathlib import Path

RUBRIC_PATH = Path(__file__).resolve().parent / "rubrics" / "qd2020_khoaluan.json"
# 3 "dead" ids (deterministic but NEVER actually produced as a real finding by any function -- found in round 33
# "2A-1b", see eval/changes/2026-10-03_group-b-schema.md) -- excluded from the canonical mapping, no user criterion
# is ever guessed into these.
_DEAD_ALIAS_IDS = {("STRUCT13-ABBRLIST-01", None), ("STRUCT13-APPENDIX-01", None), ("STRUCT13-CONTENT-01", None)}


def _function_to_ids():
    """-> {function_name: [(id,sub), ...]} from qd2020_khoaluan.json (the 3 dead ids excluded) -- the SINGLE SOURCE
    OF TRUTH for which function emits which id/sub (not hand-typed again, to avoid drift if the registry/qd2020 changes)."""
    rub = json.loads(RUBRIC_PATH.read_text(encoding="utf-8"))
    out = {}
    for c in rub["criteria"]:
        if c["kind"] != "tất định":
            continue
        key = (c["id"], c["sub"])
        if key in _DEAD_ALIAS_IDS:
            continue
        out.setdefault(c["check"]["function"], []).append(key)
    return out


DEFAULT_SEVERITY = "bắt buộc"


def stable_criterion_id(extracted_criterion):
    """-> a UNIQUE, STABLE id for 1 criterion, derived from its SOURCE so it stays the same across every version
    (reopening + resaving):
    - a table-based criterion (xlsx): "SRC-" + the sheet!cell-range source, e.g. "SRC-Rubric!A36:E38";
    - everything else (old pdf/docx, manually added, re-added from a filtered unit): "KEY-" + criterion_key (a key
      attached at extraction/add time, copied as-is when the session is reopened).
    Previously every non-deterministic criterion carried the id "CUSTOM-01" (all identical) -- they couldn't be
    told apart, and couldn't be linked to individual criteria. The "|" character (used as the separator in link
    reference codes) is replaced with "/"."""
    src = extracted_criterion.get("source")
    if src:
        return "SRC-" + str(src).replace("|", "/")
    key = extracted_criterion.get("criterion_key")
    if key:
        return "KEY-" + str(key).replace("|", "/")
    raise ValueError(f"tiêu chí không có nguồn lẫn criterion_key -- không suy ra được id ổn định: "
                     f"{str(extracted_criterion.get('quote'))[:80]!r}")


def _review_fields(extracted_criterion):
    """The REVIEW RESULT fields written into EVERY rubric entry of a criterion (save bug-fix round 2026-10-09h):
    previously the rubric file had NO place for links / reasons / questions -- those edits only lived in the
    review session's state + log."""
    links = [{"rubric_hash": lc.get("rubric_hash"), "rubric_name": lc.get("rubric_name"), "id": lc.get("id"),
              "sub": lc.get("sub")} for lc in (extracted_criterion.get("linked_criteria") or [])]
    q = extracted_criterion.get("questions")
    return {"linked_criteria": links,
            "unsupported_reason": extracted_criterion.get("unsupported_reason"),
            "unsupported_reason_detail": extracted_criterion.get("unsupported_reason_detail"),
            "questions": list(q) if q else []}


def criterion_to_rubric_entries(extracted_criterion, default_severity=DEFAULT_SEVERITY):
    """1 extracted criterion (dict from rubric_llm_extract.py, human-reviewed) -> a LIST of rubric_loader criteria
    (1 if the function has 1 id, MULTIPLE if the function has multiple ids — see _fanout in the module docstring).
    A criterion with kind='không kiểm được' (cannot be checked) or 'nội dung' (content) stays strictly 1-to-1 (no
    fan-out issue, since there's no real check.function to look up) and uses id = its stable criterion_id.
    Every entry carries `criterion_id` (a 'tất định' (deterministic) criterion must keep `id`/`sub` = the QD 2020
    clause that the function emits, so run_all filters the right finding, which is why its stable id lives in
    `criterion_id`)."""
    kind = extracted_criterion.get("kind")
    cid = stable_criterion_id(extracted_criterion)
    base = {"quote": extracted_criterion["quote"], "location": f"trang {extracted_criterion.get('page', '?')} (rubric người dùng tải lên)",
            "severity": extracted_criterion.get("severity") or default_severity, "kind": kind, "criterion_id": cid}
    base.update(_review_fields(extracted_criterion))
    if kind != "tất định":
        entry = dict(base, id=cid, sub=None)
        if extracted_criterion.get("note"):
            entry["note"] = extracted_criterion["note"]
        return [entry]
    fn = extracted_criterion["function"]
    ids = _function_to_ids().get(fn, [])
    if not ids:
        raise ValueError(f"hàm {fn!r} không có (id,sub) nào trong qd2020_khoaluan.json — không lắp được")
    fanout = len(ids) > 1
    out = []
    for cid, sub in ids:
        entry = dict(base, id=cid, sub=sub, check={"function": fn, "params": dict(extracted_criterion.get("params") or {})})
        if fanout:
            entry["_fanout"] = True
        out.append(entry)
    return out


def assemble_rubric(name, stream, source_filename, approved_criteria, capabilities=None):
    """-> a rubric dict NOT YET passed through rubric_loader.load_rubric() (call that function afterward to
    validate + compute content_hash). `approved_criteria`: a list of extracted AND human-reviewed criteria
    (accepted/edited/manually added), NOT including criteria the human deleted (filter those out before calling
    this function)."""
    criteria = []
    for c in approved_criteria:
        criteria.extend(criterion_to_rubric_entries(c))
    return {"name": name, "version": "2026-10-04 (duyệt qua /rubric)", "stream": stream, "source": source_filename,
            "criteria": criteria}
