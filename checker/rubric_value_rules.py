# -*- coding: utf-8 -*-
"""
DETERMINISTIC rules extracting numeric values from one text unit (round "2A-2b", task 4) — applied BEFORE asking the LLM, so it
no longer depends on whether the LLM fills the {value, param_source} shape correctly (the main cause of all 49/49 parameters
dropped in the previous measurement round, see eval/changes/*). The LLM is ONLY asked when the rules extract nothing — and a
value the LLM proposes STILL has to pass exactly the old source check (checker/rubric_llm_extract.py:_verify_params).

Each rule takes `text` (1 unit, numbered by checker/rubric_unit_split.py) -> a parameter dict -> value + source excerpt
(the `text` ITSELF, so it ALWAYS passes the "the source excerpt really exists in the text" check -- the source excerpt is the
original text). NO guessing/inferring values when a rule doesn't clearly match — returns {} (nothing), NO approximations.
"""
import re

_NUM = r"(\d+(?:[.,]\d+)?)"


def _num(s):
    return float(s.replace(",", "."))


def _rule_font(text):
    out = {}
    m = re.search(_NUM + r"\s*pt\b", text, re.I) or re.search(r"c[ỡơ]\D{0,3}" + _NUM + r"\b", text, re.I)
    if m:
        out["font_size_pt"] = _num(m.group(1))
    if re.search(r"times\s*new\s*roman", text, re.I):
        out["font_name"] = "Times New Roman"
    return out


def _rule_margins(text):
    out = {}
    sides = {"left": r"lề\s*trái", "right": r"lề\s*phải", "top": r"lề\s*trên", "bottom": r"lề\s*dưới"}
    vals = {}
    for key, pat in sides.items():
        m = re.search(pat + r"\D{0,6}?" + _NUM + r"\s*cm", text, re.I)
        if m:
            vals[key] = _num(m.group(1))
    if len(vals) == 4:
        out["margin_spec_cm"] = vals
    return out


def _rule_content_pages(text):
    out = {}
    m = re.search(r"(?:tối thiểu|ít nhất|không (?:dưới|ít hơn))\D{0,15}?" + _NUM + r"\s*trang", text, re.I)
    if m:
        out["min_pages"] = int(_num(m.group(1)))
    return out


def _rule_line_spacing(text):
    out = {}
    m = re.search(_NUM + r"\s*(?:lines?|dòng)", text, re.I)
    if m:
        out["line_spacing_multiple"] = _num(m.group(1))
    return out


def _rule_first_line_indent(text):
    out = {}
    m = re.search(r"(\d+)\s*tab\b", text, re.I)
    if m and int(m.group(1)) == 1:
        out["first_line_indent_pt"] = 36.0  # 1 tab mac dinh Word = 0.5 inch = 36pt (quy uoc da co trong du an)
        return out
    m = re.search(_NUM + r"\s*pt\b.*(?:lùi|indent)", text, re.I) or re.search(r"(?:lùi|indent).{0,15}?" + _NUM + r"\s*pt\b", text, re.I)
    if m:
        out["first_line_indent_pt"] = _num(m.group(1))
    return out


def _rule_subsection_depth(text):
    out = {}
    m = re.search(r"(?:tối đa|không quá)\D{0,10}?" + _NUM + r"\s*cấp", text, re.I)
    if m:
        out["max_depth"] = int(_num(m.group(1)))
    return out


def _rule_page_size(text):
    out = {}
    if re.search(r"\bkhổ\s*(?:giấy\s*)?a4\b", text, re.I) or re.search(r"\ba4\b", text, re.I):
        out["page_size_pt"] = {"width": 595.276, "height": 841.89}
    return out


RULES = {
    "check_font": _rule_font,
    "check_margins": _rule_margins,
    "check_content_pages": _rule_content_pages,
    "check_line_spacing": _rule_line_spacing,
    "check_first_line_indent": _rule_first_line_indent,
    "check_subsection_depth": _rule_subsection_depth,
    "check_page_size": _rule_page_size,
}


def extract_deterministic(function, text):
    """-> a dict of parameters extracted deterministically from `text` (possibly empty {}) -- only for the functions with rules
    above; other functions return {} (no rule yet, left for the LLM's proposal + the old source check, NO guessing)."""
    rule = RULES.get(function)
    return rule(text) if rule else {}
