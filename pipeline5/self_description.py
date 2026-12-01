"""[2D-4: DE-PRIORITIZE MODE -- no sentence's flag is dropped, see decide_priority/apply_filter.]
A filter for SENTENCES DESCRIBING THE ESSAY'S OWN SYSTEM -- version 2D-2 (eval/guidelines/content_labeling.md version 2D-2).

Three rules:
  (a) a NEUTRAL description of the essay's system (structure, functions, design choices, design pros/cons)
      -> NO source needed -> flag dropped;
  (b) a self-assessment of the system's quality: has an EVALUATIVE / ABSOLUTE / COMPARATIVE word -> flag STILL kept;
  (c) a claim about technology / the industry / the outside world, INCLUDING in the reasons for choosing a technology
      -> flag STILL kept.

The FLAG-KEEPING rules are DETERMINISTIC, every list is in pipeline5/self_description_config.json:
  - (b) evaluative / absolute / comparative keywords;
  - (c-deterministic) a technology-choice reason naming an external technology/product: 1 name in technology_names
    (case-sensitive, so lowercase 'express'/'spring'/'swift' don't match) AND 1 pattern in choice_reason_patterns.
The ONLY non-deterministic input is the LLM's own_system/external/unclear scope classification (kept from 2D-1,
CLAIM_SCOPE_PROMPT, cached): it can ONLY KEEP a flag (external/unclear -> kept), never drop one by itself. The flag is
dropped if and only if: a non-exempt type, no (b) match, no (c-deterministic) match, and the LLM classifies it own_system."""

import json
import re
from functools import lru_cache
from pathlib import Path

from .audit_core import _extract_json_array_of_objects
from .cache import _cached_llm_call

CONFIG_PATH = Path(__file__).with_name("self_description_config.json")
SCOPE_OWN, SCOPE_EXTERNAL, SCOPE_UNCLEAR = "own_system", "external", "unclear"
EXCLUDE_REASON = ("mô tả trung tính về hệ thống của chính bài — không có từ đánh giá/tuyệt đối/so sánh hơn, không phải lý do chọn "
                  "công nghệ bên ngoài (quy tắc a — không cần nguồn)")

CLAIM_SCOPE_PROMPT = """You are reading an excerpt from a student's software project report and a numbered list of
sentences (claims) taken from it. For EACH claim decide what it is ABOUT.

  "own_system" -- the claim only describes the DESIGN, FUNCTION, STRUCTURE, BEHAVIOUR or a DESIGN DECISION of the
     system/project the authors built IN THIS REPORT (its own tables, collections, modules, APIs, screens, workflows,
     schema, configuration, the choices they made and what those parts are meant to do). Whether it is true depends
     only on how the authors built their own system. Examples: "The Orders table stores one row per purchase",
     "The notification module sends an e-mail after each booking", "We chose a REST API for the mobile client".
  "external" -- the claim asserts something about the WORLD OUTSIDE the report: a property of a third-party
     technology or product (a database, framework, cloud service, language), an industry or field, users or
     companies in general, or a general technical fact that could be checked in an outside source -- EVEN IF it is
     given as the reason for the authors' own choice. Examples: "PostgreSQL handles concurrent writes better than
     SQLite", "Most banks now offer mobile apps", "Redis keeps all data in memory".
  "unclear" -- you cannot tell from the excerpt.

Return ONLY a JSON array, one object per claim, same order, no explanation, no markdown fence:
[{{"i": 1, "scope": "own_system|external|unclear"}}]

--- Excerpt ---
Section title: "{section_title}"
\"\"\"
{excerpt}
\"\"\"

--- Claims ---
{claims_block}
"""


@lru_cache(maxsize=1)
def load_config(path: str | None = None) -> dict:
    return json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))


def _kw_regex(phrase: str) -> re.Pattern:
    esc = re.escape(phrase).replace(r"\ ", r"\s+")
    return re.compile(rf"(?<!\w){esc}(?!\w)", re.I)


@lru_cache(maxsize=1)
def _compiled():
    cfg = load_config()
    words = (cfg.get("evaluative_keywords_en", []) + cfg["absolute_keywords_en"] + cfg["comparative_keywords_en"]
             + cfg.get("evaluative_keywords_vi", []) + cfg["absolute_keywords_vi"])
    pats = [_kw_regex(k) for k in words]
    pats += [re.compile(p, re.I) for p in cfg["comparative_patterns_en"] + cfg["comparative_patterns_vi"]]
    tech = [re.compile(rf"(?<![\w.]){re.escape(t).replace(chr(92) + ' ', chr(92) + 's+')}(?![\w])") for t in cfg.get("technology_names", [])]
    choice = [re.compile(p, re.I) for p in cfg.get("choice_reason_patterns", [])]
    return pats, tech, choice


@lru_cache(maxsize=1)
def _compiled_2d4():
    cfg = load_config()
    prop = [re.compile(p, re.I) for p in cfg.get("technology_property_patterns", [])]
    modal = [re.compile(p, re.I) for p in cfg.get("requirement_modal_patterns", [])]
    spec = [re.compile(p, re.I) for p in cfg.get("requirement_spec_patterns", [])]
    return prop, modal, spec


def _first(pats, text):
    return next((m.group(0) for p in pats for m in [p.search(text or "")] if m), None)


def config_hash(path: str | None = None) -> str:
    """The sha256 hash (16 hex) of the filter config file -- for freezing (eval/frozen/2d_filter.json)."""
    import hashlib
    return hashlib.sha256(Path(path or CONFIG_PATH).read_bytes()).hexdigest()[:16]


def absolute_or_comparative(text: str) -> str | None:
    """Rule (b), DETERMINISTIC: returns the first matching string (evaluative / absolute / comparative word) or None."""
    for p in _compiled()[0]:
        m = p.search(text or "")
        if m:
            return m.group(0)
    return None


def tech_name(text: str) -> str | None:
    """The first external technology/product name (technology_names, case-sensitive) appearing in the sentence, or None."""
    return next((m.group(0) for p in _compiled()[1] for m in [p.search(text or "")] if m), None)


def tech_choice(text: str) -> str | None:
    """Deterministic rule (c): a technology-choice reason naming an external technology/product -> 'name | reason pattern' or None."""
    _, tech, choice = _compiled()
    t = next((m.group(0) for p in tech for m in [p.search(text or "")] if m), None)
    if not t:
        return None
    c = next((m.group(0) for p in choice for m in [p.search(text or "")] if m), None)
    return f"{t} | {c}" if c else None


def classify_scopes(chunk_text: str, section_title: str, claims: list[str], llm_call_fn, use_cache=True, stats=None) -> list[str]:
    """1 LLM call per chunk -> the scope of each claim (in the same order). Error / broken JSON / missing -> 'unclear'."""
    if not claims:
        return []
    block = "\n".join(f"{i}. {c}" for i, c in enumerate(claims, 1))
    prompt = CLAIM_SCOPE_PROMPT.format(section_title=section_title, excerpt=chunk_text, claims_block=block)
    out = [SCOPE_UNCLEAR] * len(claims)
    try:
        raw = _cached_llm_call(llm_call_fn, "scope", prompt, use_cache, stats, label=section_title)
        items = _extract_json_array_of_objects(raw)
    except Exception:
        return out
    for pos, it in enumerate(items if isinstance(items, list) else []):
        if not isinstance(it, dict):
            continue
        try:
            i = int(it.get("i", pos + 1)) - 1
        except (TypeError, ValueError):
            continue
        s = str(it.get("scope", "")).strip().lower()
        if 0 <= i < len(claims) and s in (SCOPE_OWN, SCOPE_EXTERNAL, SCOPE_UNCLEAR):
            out[i] = s
    return out


def requirement(text: str) -> str | None:
    """A SYSTEM-REQUIREMENT sentence (rule a v3): one requirement_modal_patterns pattern AND one requirement_spec_patterns
    pattern (specs, time, thresholds). -> 'modal | spec' or None."""
    _, modal, spec = _compiled_2d4()
    m, sp = _first(modal, text), _first(spec, text)
    return f"{m} | {sp}" if m and sp else None


def tech_claim(text: str) -> str | None:
    """Rule (c) 2D-4: an external technology/product name WITH a reason for choosing it OR its properties/capabilities/performance/cost."""
    t = tech_name(text)
    if not t:
        return None
    prop, _, _ = _compiled_2d4()
    c = _first(_compiled()[2], text) or _first(prop, text)
    return f"{t} | {c}" if c else None


PRIORITY_HIGH, PRIORITY_LOW = "cao", "thấp"
LOW_LABEL = "Ưu tiên thấp — mô tả trung tính về hệ thống của bài (quy tắc a): có thể không cần nguồn, vẫn nên xem lại"


def decide_priority(claim: str, claim_type: str, scope: str) -> tuple[str, str]:
    """-> (priority 'cao'|'thấp', rule). Order (2D-4):
      1. an always-high type (always_high_claim_types) -> cao 'mien_tru:<loai>';
      2. a system-requirement sentence -> thấp 'a-yeu-cau:<modal | spec>' (including unverified_statistic);
      3. the remaining exempt type (unverified_statistic) -> cao 'mien_tru:<loai>';
      4. (b) an evaluative/result/absolute/comparative word -> cao 'b:<word>';
      5. (c) an external technology name + a choice reason or a property -> cao 'c:<name | pattern>';
      6. the LLM doesn't classify it own_system -> cao 'pham_vi:<scope>';
      7. otherwise -> thấp 'a'."""
    cfg = load_config()
    if claim_type in cfg.get("always_high_claim_types", []):
        return PRIORITY_HIGH, f"mien_tru:{claim_type}"
    rq = requirement(claim)
    if rq:
        return PRIORITY_LOW, f"a-yeu-cau:{rq}"
    if claim_type in cfg["exempt_claim_types"]:
        return PRIORITY_HIGH, f"mien_tru:{claim_type}"
    kw = absolute_or_comparative(claim)
    if kw:
        return PRIORITY_HIGH, f"b:{kw}"
    tc = tech_claim(claim)
    if tc:
        return PRIORITY_HIGH, f"c:{tc}"
    if scope != SCOPE_OWN:
        return PRIORITY_HIGH, f"pham_vi:{scope}"
    return PRIORITY_LOW, "a"


def decide_rule(claim: str, claim_type: str, scope: str) -> tuple[bool, str]:
    """The 2D-2 interface (kept for old tools): -> (is_a, rule). Since 2D-4 the filter does NOT drop flags — see decide_priority."""
    pr, rule = decide_priority(claim, claim_type, scope)
    return pr == PRIORITY_LOW, rule


def decide(claim: str, claim_type: str, scope: str) -> tuple[bool, str | None]:
    """Keeps the old interface: -> (is_a, b_keyword)."""
    low, _ = decide_rule(claim, claim_type, scope)
    return low, absolute_or_comparative(claim)


def apply_filter(kept: list[dict], chunk_text_of, llm_call_fn, use_cache=True, stats=None):
    """DE-PRIORITIZE MODE (2D-4): NO sentence's flag is dropped. Each claim gets 'priority' ('cao'|'thấp'), 'priority_rule',
    'scope', 'abs_keyword'; low-priority sentences are sorted LAST (keeping relative order). Returns (new_kept — the same number
    of sentences, new_excluded — always empty, stats). chunk_text_of(claim) -> (section_title, chunk_text). Calls the scope LLM
    exactly as in 2D-2 (the same prompt, the same chunk grouping) -> taken from the cache."""
    cfg = load_config()
    groups = {}
    for idx, c in enumerate(kept):
        if c.get("claim_type") in cfg["exempt_claim_types"]:
            continue
        st, txt = chunk_text_of(c)
        groups.setdefault((st, txt), []).append(idx)
    scopes = {}
    for (st, txt), idxs in groups.items():
        for idx, s in zip(idxs, classify_scopes(txt, st, [kept[i]["claim"] for i in idxs], llm_call_fn, use_cache, stats)):
            scopes[idx] = s
    high, low = [], []
    for idx, c in enumerate(kept):
        scope = scopes.get(idx)
        pr, rule = decide_priority(c["claim"], c.get("claim_type", ""), scope or SCOPE_UNCLEAR)
        if scope is not None:
            c["scope"] = scope
        c["abs_keyword"] = absolute_or_comparative(c["claim"])
        c["priority"], c["priority_rule"] = pr, rule
        c["filter_rule"] = rule
        if pr == PRIORITY_LOW:
            c["priority_label"] = LOW_LABEL
            low.append(c)
        else:
            high.append(c)
    stats_out = {"scope_counts": {s: sum(1 for v in scopes.values() if v == s) for s in (SCOPE_OWN, SCOPE_EXTERNAL, SCOPE_UNCLEAR)},
                 "high": len(high), "low": len(low), "dropped": 0, "mode": "hạ ưu tiên (2D-4)"}
    return high + low, [], stats_out
