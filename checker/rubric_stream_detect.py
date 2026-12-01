# -*- coding: utf-8 -*-
"""
Stream detection FROM THE RUBRIC (round 33 "2A-2", task 2) -- UNLIKE `checker/doc_type_detect.py` (detecting the SUBMISSION type
from its cover). Output: ONE of the 3 stream names (`checker.stream_profile_loader.NAME_TO_FILE`) or "chưa rõ" (unclear), with
signals (each signal has a verbatim sentence + page in the rubric).

Tier 1 (deterministic): weighted keywords, configured in `eval/rubric_stream_keywords_2026-10-04.json` (edit the file, not the
code). Tier 2 (a local LLM, only used when Tier 1 does NOT have enough margin): Ollama qwen3:4b-instruct, temperature=0 -- it MUST
quote a verbatim sentence as evidence AND that sentence must be found (after whitespace normalization) in the rubric text,
otherwise it counts as NO tier-2 signal (no fabricated sentences). The two tiers contradicting or below threshold -> "chưa rõ".

The stream is decided by the RUBRIC (not the submission) -- the submission's doc_type_detect result (if any) is only used to WARN
about a mismatch elsewhere, it doesn't affect this function.
"""
import json
import re
from pathlib import Path

from checker import ollama_local as ol
from checker import rubric_pdf_reader as rpr

KEYWORDS_PATH = Path(__file__).resolve().parent / "rubric_stream_keywords_2026-10-04.json"
UNCLEAR = "chưa rõ"
STREAMS = ("khóa luận/đồ án tốt nghiệp (QĐ 2020)", "báo cáo/đồ án môn học", "paper CNTT")
# Tier 2 threshold: a margin >=TIER2_MARGIN between top-1 and top-2 is needed to count as "enough margin" (not falling back to
# "chưa rõ"). A parameter, recorded in the changes file.
TIER2_MARGIN = 1


def _fold(t):
    return re.sub(r"\s+", " ", t).strip().lower()


def _load_keywords():
    d = json.loads(KEYWORDS_PATH.read_text(encoding="utf-8"))
    return d["ambiguous_margin"], d["streams"]


def tier1_scores(extracted):
    """-> {stream: {'score': int, 'signals': [{'text','page'}]}}. Uses rpr.locate() to get the first matching page."""
    margin, keywords = _load_keywords()
    out = {}
    for stream, kws in keywords.items():
        signals, score = [], 0
        for kw in kws:
            page = rpr.locate(extracted, kw["text"])
            if page is not None:
                score += kw["weight"]
                signals.append({"text": kw["text"], "page": page, "tier": 1})
        out[stream] = {"score": score, "signals": signals}
    return margin, out


def _tier2_prompt(text_excerpt):
    return f"""Bạn là công cụ phân loại luồng quy định trình bày (rubric) cho hệ thống kiểm tra tuân thủ. Có 3 luồng:
1. "khóa luận/đồ án tốt nghiệp (QĐ 2020)" -- quy định khóa luận/đồ án tốt nghiệp đại học.
2. "báo cáo/đồ án môn học" -- quy định báo cáo cuối kỳ/giữa kỳ, đồ án môn học (không phải tốt nghiệp).
3. "paper CNTT" -- hướng dẫn viết bài báo khoa học/hội nghị/tạp chí (paper, manuscript).

Đọc đoạn văn bản rubric dưới đây và trả về CHÍNH XÁC một đối tượng JSON:
{{"stream": "<một trong 3 tên trên, hoặc \\"chưa rõ\\" nếu không đủ căn cứ>",
 "evidence_quote": "<MỘT câu NGUYÊN VĂN (copy chính xác, không diễn giải) từ đoạn văn bản dưới đây làm bằng chứng — BẮT BUỘC phải là câu có trong văn bản, không được tự viết>"}}

KHÔNG thêm giải thích, KHÔNG thêm markdown, CHỈ JSON.

Văn bản rubric:
\"\"\"
{text_excerpt[:4000]}
\"\"\""""


def tier2_llm(extracted):
    """-> {'stream', 'evidence': {'text','page'}} or None if the LLM is unavailable/couldn't quote a real sentence.
    NEVER fabricates a sentence: the evidence_quote returned by the LLM MUST be found (after whitespace normalization) in the
    rubric, otherwise it counts as no tier-2 signal (returns None), not an error."""
    if not ol.is_server_reachable():
        return {"error": "Ollama không chạy/không tới được"}
    text = rpr.full_text(extracted)
    try:
        raw = ol.call(_tier2_prompt(text))
        obj = ol.extract_json(raw)
    except ol.OllamaUnavailable as e:
        return {"error": f"Ollama lỗi: {str(e)[:200]}"}   # 2C-4: an infrastructure error, DIFFERENT from "no tier-2 signal"
    except ValueError:
        return None
    stream = obj.get("stream")
    quote = obj.get("evidence_quote", "")
    if stream not in STREAMS:
        return None  # "chưa rõ" from the LLM or an unknown value -- not counted as a directional tier-2 signal
    page = rpr.locate(extracted, quote)
    if page is None:
        return None  # the sentence isn't really in the rubric -- DROPPED, not used as evidence (anti-fabrication)
    return {"stream": stream, "evidence": {"text": quote, "page": page, "tier": 2}}


def detect_stream(extracted):
    """-> {'stream': <1 of the 3 names, or 'chưa rõ'>, 'signals': [...], 'tier_used': 1|2|None, 'note': str}."""
    margin, scores = tier1_scores(extracted)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1]["score"])
    top_stream, top = ranked[0]
    second_score = ranked[1][1]["score"] if len(ranked) > 1 else 0
    if top["score"] > 0 and (top["score"] - second_score) >= margin:
        return {"stream": top_stream, "signals": top["signals"], "tier_used": 1,
                "note": f"Tầng 1 đủ chênh lệch (điểm {top['score']} vs {second_score}, ngưỡng {margin})."}
    # Tang 1 khong du chenh lech -> thu Tang 2
    t2 = tier2_llm(extracted)
    if t2 is not None and t2.get("error"):
        # 2C-4: an LLM/Ollama ERROR -- "chưa rõ" here is due to the ERROR, not the rubric lacking signals; reported clearly, the user chooses
        return {"stream": UNCLEAR, "signals": top["signals"], "tier_used": None, "llm_error": t2["error"],
                "note": f"Tầng 1 không đủ chênh lệch (điểm {top['score']} vs {second_score}, ngưỡng {margin}); "
                        f"Tầng 2 LỖI LLM/Ollama ({t2['error']}) — 'chưa rõ' do lỗi, không phải do rubric; hãy chọn luồng."}
    if t2 is None:
        return {"stream": UNCLEAR, "signals": top["signals"], "tier_used": None,
                "note": f"Tầng 1 không đủ chênh lệch (điểm {top['score']} vs {second_score}, ngưỡng {margin}); "
                       f"Tầng 2 không khả dụng hoặc không trích được câu có thật trong rubric."}
    # Tier 2 has a signal -- checked against Tier 1 (if Tier 1 has a clear direction, even below the margin threshold, but contradicts Tier 2 -> "chưa rõ")
    if top["score"] > 0 and t2["stream"] != top_stream:
        return {"stream": UNCLEAR, "signals": top["signals"] + [t2["evidence"]], "tier_used": None,
                "note": f"Tầng 1 nghiêng về {top_stream!r} (điểm {top['score']}), Tầng 2 nghiêng về {t2['stream']!r} — mâu thuẫn, không đoán."}
    return {"stream": t2["stream"], "signals": scores[t2["stream"]]["signals"] + [t2["evidence"]], "tier_used": 2,
            "note": "Tầng 1 không đủ chênh lệch, dùng Tầng 2 (LLM cục bộ) làm quyết định."}
