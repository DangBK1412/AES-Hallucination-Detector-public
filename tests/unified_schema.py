# -*- coding: utf-8 -*-
"""3B-3: checks the structure of the unified flow's JSON (checker/unified_run.run_unified). No external libraries.
    validate(result) -> None if valid; raises a ValueError listing EVERY problem.
Beyond keys/types: no string in the JSON may be an absolute path (run.files only keeps file names)."""
import re

TOP_KEYS = ("run", "overview", "citations", "in_text", "content", "ai_comment", "errors")
# 3F round 1: the in-text citations block (checker/in_text_citations.json_block)
# 3F round 2: display = the UI display policy ("links_only": only citation <-> source links are shown, no flags)
IN_TEXT_KEYS = {"citations": list, "uncited": list, "counts": dict, "display": str}
IN_TEXT_DISPLAY = ("links_only",)
IN_TEXT_ITEM_KEYS = {"text": str, "item": str, "page": (int, type(None)), "sentence": (str, type(None)), "kind": str,
                     "entry_index": (int, type(None)), "reason": str, "reason_code": str, "candidates": list,
                     "raw_snippet": (str, type(None)),
                     "style": str, "pdf_boxes": list,   # 3F round 2: pdf_boxes = where the citing sentence is in the PDF
                     "support": (dict, type(None))}      # 3F round 2b: closeness to the source abstract (matched only)
SUPPORT_KEYS = {"score": (int, type(None)), "level": (str, type(None)), "basis": str, "best_span": (str, type(None)),
                "compared": bool, "reason_not_compared": (str, type(None)), "record_may_differ": bool,
                "multi_source": bool, "sentence_clean": str}
SUPPORT_LEVELS = (None, "high", "medium", "low")
SUPPORT_BASES = ("abstract", "snippet", "title", "none")
IN_TEXT_KINDS = ("matched", "mismatch", "missing_in_list", "matched_raw")   # 1e: matched_raw
STEP_NAMES = ("text_layer", "extract", "references", "verify", "score", "content", "ai_comment", "annotate")  # = unified_run.STEPS
RUN_KEYS = {"id": str, "started": str, "finished": str, "seconds": dict, "online_lookup": bool, "external_ai": bool,
            "models": dict, "code_version": str, "app_version": str, "config_hash": str, "files": dict, "annotation": dict}
# 3B-5: the annotate step's counters (file = the annotated PDF's file name, null if not saved)
ANNOTATION_KEYS = {"file": (str, type(None)), "annotations": int, "refs_annotated": int, "sentences_annotated": int,
                   "refs_not_located": int, "sentences_not_located": int, "ai_annotated": int}
PDF_BOX_KINDS = ("reference", "sentence")
OVERVIEW_KEYS = {"citation_score": (int, float, type(None)), "in_body_rate": (int, float, type(None)), "n_refs": int,
                 "status_counts": dict}
CITATION_KEYS = {"id": (str, int, type(None)), "raw": (str, type(None)), "year": (str, int, type(None)),
                 "title": (str, type(None)), "doi": (str, type(None)), "url": (str, type(None)), "status": str,
                 "score": (int, float, type(None)), "breakdown": (dict, type(None)), "reason": (str, type(None)),
                 "best_match": (dict, type(None)), "in_body": (bool, type(None)),
                 "context_sentence": (str, type(None)), "pdf_boxes": list, "author_year_match": dict}
BEST_MATCH_KEYS = ("title", "source", "similarity")
AUTHOR_YEAR_KEYS = {"author": (bool, type(None)), "year": (bool, type(None)), "candidate_author": (str, type(None)),
                    "candidate_year": (int, type(None))}
AI_KEYS = {"label": str, "enabled": bool, "model": (str, type(None)), "items": list, "note": (str, type(None)),
           "status": str, "sent_at": (str, type(None)), "usage": (dict, type(None))}
AI_STATUSES = ("off", "skipped", "done", "error")
# 3B-6: each AI-flagged sentence
AI_ITEM_KEYS = {"sentence": str, "page": (int, type(None)), "claim_type": str, "reason_vi": str, "pdf_boxes": list}
_ABS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/(?:home|Users|tmp|var|etc|mnt|c)/)")


def _check_keys(obj, spec, where, errs):
    if not isinstance(obj, dict):
        errs.append(f"{where}: phải là object, đang là {type(obj).__name__}")
        return
    for k, t in spec.items():
        if k not in obj:
            errs.append(f"{where}.{k}: thiếu")
        elif not isinstance(obj[k], t) or (t is int and isinstance(obj[k], bool)):
            errs.append(f"{where}.{k}: sai kiểu ({type(obj[k]).__name__})")


def _walk_strings(o, where, errs):
    if isinstance(o, str):
        if _ABS_PATH.match(o):
            errs.append(f"{where}: có đường dẫn tuyệt đối")
    elif isinstance(o, dict):
        for k, v in o.items():
            _walk_strings(v, f"{where}.{k}", errs)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _walk_strings(v, f"{where}[{i}]", errs)


def validate(result):
    errs = []
    if not isinstance(result, dict):
        raise ValueError("the result must be an object")
    if tuple(result) != TOP_KEYS:
        errs.append(f"khóa cấp 1 phải đúng {list(TOP_KEYS)}, đang là {list(result)}")
    run = result.get("run")
    _check_keys(run, RUN_KEYS, "run", errs)
    if isinstance(run, dict):
        models = run.get("models")
        if isinstance(models, dict):
            if set(models) != {"content", "ai_comment"}:
                errs.append("run.models: phải có đúng content, ai_comment")
            for k, v in models.items():
                if not isinstance(v, (str, type(None))):
                    errs.append(f"run.models.{k}: sai kiểu")
        files = run.get("files")
        if isinstance(files, dict):
            for k, v in files.items():
                if v is not None and (not isinstance(v, str) or "/" in v or "\\" in v):
                    errs.append(f"run.files.{k}: chỉ được là tên tệp, không kèm thư mục")
        if isinstance(run.get("seconds"), dict) and not all(isinstance(v, (int, float)) for v in run["seconds"].values()):
            errs.append("run.seconds: giá trị phải là số")
        if isinstance(run.get("annotation"), dict):
            _check_keys(run["annotation"], ANNOTATION_KEYS, "run.annotation", errs)
            f = run["annotation"].get("file")
            if isinstance(f, str) and ("/" in f or "\\" in f):
                errs.append("run.annotation.file: chỉ được là tên tệp, không kèm thư mục")
        if isinstance(run.get("seconds"), dict) and set(run["seconds"]) != set(STEP_NAMES):
            errs.append(f"run.seconds: phải có đúng các bước {list(STEP_NAMES)}, đang là {list(run['seconds'])}")
    ov = result.get("overview")
    _check_keys(ov, OVERVIEW_KEYS, "overview", errs)
    if isinstance(ov, dict) and isinstance(ov.get("status_counts"), dict):
        if not all(isinstance(v, int) for v in ov["status_counts"].values()):
            errs.append("overview.status_counts: giá trị phải là số nguyên")
    cits = result.get("citations")
    if not isinstance(cits, list):
        errs.append("citations: phải là mảng")
    else:
        for i, c in enumerate(cits):
            _check_keys(c, CITATION_KEYS, f"citations[{i}]", errs)
            bm = c.get("best_match") if isinstance(c, dict) else None
            if isinstance(bm, dict) and tuple(bm) != BEST_MATCH_KEYS:
                errs.append(f"citations[{i}].best_match: phải có đúng {list(BEST_MATCH_KEYS)}")
            for j, b in enumerate(c.get("pdf_boxes") or [] if isinstance(c, dict) else []):
                if not (isinstance(b, dict) and isinstance(b.get("page"), int) and b["page"] >= 1
                        and isinstance(b.get("bbox"), list) and len(b["bbox"]) == 4
                        and all(isinstance(v, (int, float)) for v in b["bbox"]) and b.get("kind") in PDF_BOX_KINDS):
                    errs.append(f"citations[{i}].pdf_boxes[{j}]: phải là {{page ≥ 1, bbox [x0, y0, x1, y1], kind}}")
            aym = c.get("author_year_match") if isinstance(c, dict) else None
            if isinstance(aym, dict):
                if set(aym) != set(AUTHOR_YEAR_KEYS):
                    errs.append(f"citations[{i}].author_year_match: phải có đúng {list(AUTHOR_YEAR_KEYS)}")
                else:
                    _check_keys(aym, AUTHOR_YEAR_KEYS, f"citations[{i}].author_year_match", errs)
        if isinstance(ov, dict) and isinstance(ov.get("n_refs"), int) and ov["n_refs"] != len(cits):
            errs.append(f"overview.n_refs ({ov['n_refs']}) khác số citations ({len(cits)})")
        if isinstance(ov, dict) and isinstance(ov.get("status_counts"), dict) and \
                sum(v for v in ov["status_counts"].values() if isinstance(v, int)) != len(cits):
            errs.append("overview.status_counts: tổng khác số citations")
    it_block = result.get("in_text")
    _check_keys(it_block, IN_TEXT_KEYS, "in_text", errs)
    if isinstance(it_block, dict):
        if "display" in it_block and it_block["display"] not in IN_TEXT_DISPLAY:
            errs.append(f"in_text.display: phải là một trong {list(IN_TEXT_DISPLAY)}")
        n_cits = len(cits) if isinstance(cits, list) else 0
        for i, c in enumerate(it_block.get("citations") if isinstance(it_block.get("citations"), list) else []):
            _check_keys(c, IN_TEXT_ITEM_KEYS, f"in_text.citations[{i}]", errs)
            if isinstance(c, dict):
                if c.get("kind") not in IN_TEXT_KINDS:
                    errs.append(f"in_text.citations[{i}].kind: phải là một trong {list(IN_TEXT_KINDS)}")
                ei = c.get("entry_index")
                if isinstance(ei, int) and n_cits and not 0 <= ei < n_cits:
                    errs.append(f"in_text.citations[{i}].entry_index: ngoài 0..{n_cits - 1}")
                if c.get("kind") == "matched" and ei is None:
                    errs.append(f"in_text.citations[{i}]: matched phải có entry_index")
                sup = c.get("support")
                if isinstance(sup, dict):
                    _check_keys(sup, SUPPORT_KEYS, f"in_text.citations[{i}].support", errs)
                    if sup.get("level") not in SUPPORT_LEVELS or sup.get("basis") not in SUPPORT_BASES:
                        errs.append(f"in_text.citations[{i}].support: level / basis không hợp lệ")
                    if isinstance(sup.get("score"), int) and not 0 <= sup["score"] <= 100:
                        errs.append(f"in_text.citations[{i}].support.score: ngoài 0..100")
        for ei in it_block.get("uncited") if isinstance(it_block.get("uncited"), list) else []:
            if not (isinstance(ei, int) and (not n_cits or 0 <= ei < n_cits)):
                errs.append(f"in_text.uncited: {ei!r} ngoài 0..{n_cits - 1}")
    content = result.get("content")
    if not isinstance(content, dict):
        errs.append("content: phải là object")
    else:
        if not isinstance(content.get("rubric_used"), bool):
            errs.append("content.rubric_used: thiếu hoặc sai kiểu")
        if not isinstance(content.get("rows"), list):
            errs.append("content.rows: thiếu hoặc sai kiểu")
        elif content.get("rubric_used") is False and content["rows"]:
            errs.append("content.rows: phải rỗng khi không dùng rubric")
    ai = result.get("ai_comment")
    _check_keys(ai, AI_KEYS, "ai_comment", errs)
    if isinstance(ai, dict):
        if ai.get("status") not in AI_STATUSES:
            errs.append(f"ai_comment.status: phải là một trong {list(AI_STATUSES)}")
        for i, it in enumerate(ai.get("items") if isinstance(ai.get("items"), list) else []):
            _check_keys(it, AI_ITEM_KEYS, f"ai_comment.items[{i}]", errs)
            for j, b in enumerate(it.get("pdf_boxes") or [] if isinstance(it, dict) else []):
                if not (isinstance(b, dict) and isinstance(b.get("page"), int) and isinstance(b.get("bbox"), list)
                        and len(b["bbox"]) == 4 and b.get("kind") == "ai"):
                    errs.append(f"ai_comment.items[{i}].pdf_boxes[{j}]: phải là {{page, bbox [x0, y0, x1, y1], kind ai}}")
    errors = result.get("errors")
    if not isinstance(errors, list) or not all(isinstance(e, dict) and isinstance(e.get("step"), str)
                                                and isinstance(e.get("message"), str) for e in errors):
        errs.append("errors: phải là mảng {step, message}")
    _walk_strings(result, "$", errs)
    if errs:
        raise ValueError("invalid unified-flow JSON:\n  - " + "\n  - ".join(errs))
