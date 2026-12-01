# -*- coding: utf-8 -*-
"""
Loads + validates a rubric file (round 32, tasks 2/3). The full schema is in `eval/rubric_schema_2026-10-02.md`.

ONLY loads and checks — NO guessing of intent, NO self-repair. `load_rubric()` returns (rubric, errors); when `errors` is
non-empty, `rubric` must NOT be used (the return value when there are errors is `None`).

The parameterization scope of round 32 is DELIBERATELY NARROW (see `eval/rubric_params_registry.json` and the round 32
report): only 9 functions/11 Group A parameters were taken out of the hard-coded values in this pass, not all 53 clauses.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY_PATH = Path(__file__).resolve().parent / "rubric_params_registry.json"
KINDS = ("tất định", "nội dung", "không kiểm được")


def _load_registry():
    d = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    d.pop("_readme", None)
    return d


def _load_capability_registry():
    """A separate registry for the parameters of CAPABILITIES (CAP-*) — different from the check-function registry: CAP-* aren't
    criteria (round 33, task 1), their parameters (if any) are declared in the rubric's TOP-LEVEL 'capabilities' field, not in 'criteria'."""
    d = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return d.get("_capabilities", {})


def content_hash(rubric_dict):
    """A hash of the rubric's CONTENT (every field EXCEPT content_hash itself) -- used as the key attached to labels (Task 4). Computed automatically, never hand-written."""
    d = {k: v for k, v in rubric_dict.items() if k != "content_hash"}
    j = json.dumps(d, ensure_ascii=False, sort_keys=True)
    return "sha256:" + hashlib.sha256(j.encode("utf-8")).hexdigest()[:16]


def _check_type(value, spec, where):
    t = spec.get("type")
    if t == "number":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return [f"{where}: phải là số, nhận {value!r} ({type(value).__name__})"]
        if "min" in spec and value < spec["min"]:
            return [f"{where}: {value} < tối thiểu cho phép {spec['min']}"]
        if "max" in spec and value > spec["max"]:
            return [f"{where}: {value} > tối đa cho phép {spec['max']}"]
        return []
    if t == "string":
        return [] if isinstance(value, str) else [f"{where}: phải là chuỗi, nhận {value!r}"]
    if t == "list[string]":
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            return [f"{where}: phải là danh sách chuỗi, nhận {value!r}"]
        return []
    if t == "list[number]":
        if not isinstance(value, list) or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value):
            return [f"{where}: phải là danh sách số, nhận {value!r}"]
        return []
    if t == "list[dict]":
        if not isinstance(value, list):
            return [f"{where}: phải là danh sách object/dict, nhận {value!r}"]
        errs = []
        item_keys = spec.get("item_keys", [])
        for i, item in enumerate(value):
            if not isinstance(item, dict):
                errs.append(f"{where}[{i}]: phải là object/dict, nhận {item!r}")
                continue
            for k in item_keys:
                if k not in item:
                    errs.append(f"{where}[{i}].{k}: thiếu khóa bắt buộc")
                elif not isinstance(item[k], str):
                    errs.append(f"{where}[{i}].{k}: phải là chuỗi, nhận {item[k]!r}")
        return errs
    if t == "dict":
        if not isinstance(value, dict):
            return [f"{where}: phải là object/dict, nhận {value!r}"]
        errs = []
        vtype = spec.get("value_type")
        for k in spec.get("keys", []):
            if k not in value:
                errs.append(f"{where}.{k}: thiếu khóa bắt buộc")
                continue
            v = value[k]
            if vtype == "number" and not isinstance(v, (int, float)):
                errs.append(f"{where}.{k}: phải là số, nhận {v!r}")
            elif vtype == "string" and not isinstance(v, str):
                errs.append(f"{where}.{k}: phải là chuỗi, nhận {v!r}")
            elif vtype == "list[string]" and (not isinstance(v, list) or not all(isinstance(x, str) for x in v)):
                errs.append(f"{where}.{k}: phải là danh sách chuỗi, nhận {v!r}")
            elif vtype == "list[dict]":
                errs.extend(_check_type(v, {"type": "list[dict]", "item_keys": spec.get("item_keys", [])}, f"{where}.{k}"))
        return errs
    return [f"{where}: registry khai báo kiểu lạ {t!r} (lỗi ở registry, không phải rubric)"]


def _check_review_fields(c, where0):
    """OPTIONAL fields added in the 2026-10-09h save fix (rubrics saved via /rubric): criterion_id, linked_criteria,
    unsupported_reason, unsupported_reason_detail, questions. Old rubrics WITHOUT these fields are still valid (they aren't
    required); if present they must have the right type. See eval/rubric_schema_2026-10-02.md, the "review result fields" section."""
    errs = []
    if "criterion_id" in c and not (isinstance(c["criterion_id"], str) and c["criterion_id"]):
        errs.append(f"{where0}: criterion_id phải là chuỗi khác rỗng, nhận {c['criterion_id']!r}")
    for f in ("unsupported_reason", "unsupported_reason_detail"):
        if f in c and c[f] is not None and not isinstance(c[f], str):
            errs.append(f"{where0}: {f} phải là chuỗi hoặc null, nhận {c[f]!r}")
    if "questions" in c and not (isinstance(c["questions"], list) and all(isinstance(q, str) for q in c["questions"])):
        errs.append(f"{where0}: questions phải là danh sách chuỗi, nhận {c['questions']!r}")
    if "linked_criteria" in c:
        lcs = c["linked_criteria"]
        if not isinstance(lcs, list):
            errs.append(f"{where0}: linked_criteria phải là danh sách, nhận {lcs!r}")
        else:
            for j, lc in enumerate(lcs):
                w = f"{where0}: linked_criteria[{j}]"
                if not isinstance(lc, dict):
                    errs.append(f"{w}: phải là object/dict, nhận {lc!r}")
                    continue
                for k in ("rubric_hash", "id"):
                    if not isinstance(lc.get(k), str) or not lc.get(k):
                        errs.append(f"{w}.{k}: phải là chuỗi khác rỗng, nhận {lc.get(k)!r}")
                for k in ("sub", "rubric_name"):
                    if lc.get(k) is not None and not isinstance(lc[k], str):
                        errs.append(f"{w}.{k}: phải là chuỗi hoặc null, nhận {lc[k]!r}")
    return errs


def load_rubric(path):
    """-> (rubric_dict_with_content_hash, errors). errors empty <=> the rubric is valid and usable."""
    path = Path(path)
    errors = []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return None, [f"file không phải JSON hợp lệ: {e}"]
    except FileNotFoundError:
        return None, [f"không tìm thấy file rubric: {path}"]

    for field in ("name", "version", "stream", "criteria"):
        if field not in raw:
            errors.append(f"rubric: thiếu trường bắt buộc '{field}'")
    if "criteria" not in raw or not isinstance(raw.get("criteria"), list):
        errors.append("rubric.criteria: phải là danh sách")
        return None, errors

    registry = _load_registry()
    seen_entry_keys = set()
    for i, c in enumerate(raw["criteria"]):
        where0 = f"criteria[{i}] (id={c.get('id', '?')!r}, sub={c.get('sub', None)!r})"
        for field in ("id", "kind"):
            if field not in c:
                errors.append(f"{where0}: thiếu trường bắt buộc '{field}'")
        errors.extend(_check_review_fields(c, where0))
        if c.get("criterion_id") is not None:
            ek = (c["criterion_id"], c.get("id"), c.get("sub"))
            if ek in seen_entry_keys:
                errors.append(f"{where0}: trùng (criterion_id, id, sub) = {ek!r} với 1 mục trước đó")
            seen_entry_keys.add(ek)
        kind = c.get("kind")
        if kind is not None and kind not in KINDS:
            errors.append(f"{where0}: kind={kind!r} không hợp lệ (phải là {KINDS})")
        if kind == "tất định":
            if "check" not in c or not isinstance(c["check"], dict) or "function" not in c["check"]:
                errors.append(f"{where0}: kind='tất định' phải có 'check.function'")
                continue
            fn = c["check"]["function"]
            if fn not in registry:
                errors.append(f"{where0}: check.function={fn!r} không có trong registry tham số "
                              f"(hàm không tồn tại, hoặc CHƯA được khai báo cho phép tham số hóa — xem eval/rubric_params_registry.json)")
                continue
            params = c["check"].get("params", {})
            if not isinstance(params, dict):
                errors.append(f"{where0}: check.params phải là object/dict")
                continue
            spec = registry[fn]
            for pname, pval in params.items():
                if pname not in spec:
                    errors.append(f"{where0}: tham số '{pname}' không được khai báo cho hàm {fn!r} trong registry")
                    continue
                errors.extend(f"{where0}: check.params.{e}" for e in _check_type(pval, spec[pname], pname))

    if "capabilities" in raw:
        caps = raw["capabilities"]
        if not isinstance(caps, dict):
            errors.append("rubric.capabilities: phải là object/dict")
        else:
            cap_registry = _load_capability_registry()
            for cap_id, cap_params in caps.items():
                where0 = f"capabilities[{cap_id!r}]"
                if cap_id not in cap_registry:
                    errors.append(f"{where0}: CAP-* không có trong registry năng lực (không tồn tại, hoặc CHƯA khai báo cho phép "
                                  f"tham số hóa — xem eval/rubric_params_registry.json._capabilities)")
                    continue
                if not isinstance(cap_params, dict):
                    errors.append(f"{where0}: phải là object/dict tham số")
                    continue
                spec = cap_registry[cap_id]
                for pname, pval in cap_params.items():
                    if pname not in spec:
                        errors.append(f"{where0}: tham số '{pname}' không được khai báo cho {cap_id!r} trong registry")
                        continue
                    errors.extend(f"{where0}: capabilities.{cap_id}.{e}" for e in _check_type(pval, spec[pname], pname))
    if errors:
        return None, errors
    raw["content_hash"] = content_hash(raw)
    return raw, []


def params_for(rubric, function_name):
    """-> a dict of parameters MERGED from EVERY criterion calling `function_name` in the rubric (a function may be referenced by
    several clause_ids, each clause_id only declaring the parameters relevant to it — e.g. check_abbreviations: ABBR-LIST-01 declares
    acronym_threshold, ABBR-USAGE-01 declares min_uses). {} if no criterion calls that function. On a parameter-name clash between
    criteria (which shouldn't happen) the criterion APPEARING LATER in the rubric wins — no contradiction check (a valid rubric
    shouldn't have 2 different values for the same parameter)."""
    out = {}
    for c in rubric.get("criteria", []):
        if c.get("kind") == "tất định" and c.get("check", {}).get("function") == function_name:
            out.update(c["check"].get("params", {}))
    return out


def missing_required_params(rubric, function_name):
    """-> the list of parameter NAMES the registry declares for `function_name` that the rubric does NOT fully provide (round 33
    "2A-2b", task 1) -- [] if the function needs no parameters (the registry declares {}) or the rubric gives them all. NO default
    value is inferred -- the caller (compliance_checks_v1._run_all_extras) must treat this function as NOT RUNNABLE when this
    list is non-empty, avoiding silently using the current global value (possibly a value FROM the QĐ 2020 RUBRIC run earlier)."""
    registry = _load_registry()
    spec = registry.get(function_name, {})
    if not spec:
        return []
    given = params_for(rubric, function_name)
    return [p for p in spec if p not in given]


def capability_params(rubric, cap_id):
    """-> the parameter dict of a CAP-* (round 33, task 1) -- {} if the rubric doesn't declare 'capabilities' or that cap_id
    (the caller decides its own default when empty, like params_for())."""
    return rubric.get("capabilities", {}).get(cap_id, {})


DEFAULT_RUBRIC_PATH = Path(__file__).resolve().parent / "rubrics" / "qd2020_khoaluan.json"
