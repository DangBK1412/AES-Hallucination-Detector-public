# -*- coding: utf-8 -*-
"""
text_similarity.py
===================
NLP Text Similarity module used by the Neuro-Symbolic Logic Checker system.

Main functionality:
1. Match the cited paper's TITLE against the real title retrieved from arXiv/Semantic Scholar
   (using fuzzy string matching - fast, no GPU needed).
2. Match the SEMANTIC content between the citation sentence in the essay and the original
   paper's abstract (using sentence embeddings - catches the "cited the right source but
   misrepresented it" error).

Required library installation:
    pip install sentence-transformers rapidfuzz numpy

CHANGELOG (fixes already applied -- see explanation in chat):
  - Removed the verify_citation() function from this module because it was a NAME
    COLLISION and DEAD CODE: verifier.py does not call this function; it rewrites the
    entire title-match + semantic-match + status logic itself inside its own
    module-level verify_citation(). Keeping two parallel versions makes it very easy
    for the logic to drift when one is edited and the other is forgotten. If you need
    a quick fuzzy+semantic two-step without going through the full verifier.py
    (link check, API calls...), call fuzzy_match_title() then semantic_match()
    directly in that order -- see the example at the end of the file.
  - Added an epsilon to guard against division by zero in _cosine_similarity when
    one of the two sentences/embeddings is empty / near the zero vector.
"""

import re
from dataclasses import dataclass
from typing import List

import numpy as np
from rapidfuzz import fuzz
from sentence_transformers import SentenceTransformer


# ---------------------------------------------------------------------------
# Result data structure
# ---------------------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(À-Ỹ])")


def _split_sentences(text: str) -> list:
    """3B-4c: split the abstract into sentences (. ! ? + whitespace + uppercase/digit/bracket); merge
    fragments < 20 characters into the previous sentence so we don't match against scraps like
    "et al." or "Fig. 2"."""
    out = []
    for part in _SENTENCE_END.split(re.sub(r"\s+", " ", text or "").strip()):
        part = part.strip()
        if not part:
            continue
        if out and len(part) < 20:
            out[-1] = out[-1] + " " + part
        else:
            out.append(part)
    return out


def _norm_title(s: str) -> str:
    """Normalize a title for an "exact match" comparison: lowercase, strip markdown characters _ * `,
    strip "(3rd ed.)", keep only letters and digits."""
    s = re.sub(r"[_*`]", "", (s or "").lower())
    s = re.sub(r"\(\s*\d+(?:st|nd|rd|th)?\s*ed(?:ition)?\.?\s*\)", " ", s)
    return re.sub(r"[^\w]+", " ", s).strip()


def _main_title(s: str) -> str:
    """The MAIN title (subtitle stripped): the part before the first ":" / "—" / "–" / " - " / ". ",
    already normalized."""
    return _norm_title(re.split(r"\s*[:\u2014\u2013]\s*|\s+-\s+|\.\s", s or "", maxsplit=1)[0])


@dataclass
class SimilarityResult:
    score: float          # score 0.0 - 1.0
    is_match: bool         # whether it exceeds the threshold
    method: str            # "fuzzy" or "semantic"
    detail: str            # short explanation to display in the UI
    # FIX bug S: after fixing bug N, the "score" above (used for the 60%
    # needs_verification_threshold) may have been LOOSENED by partial_ratio(),
    # which DIFFERS from the number that ACTUALLY decides is_match (the 85%
    # threshold -- still based purely on token_sort_ratio, unchanged). These
    # two numbers USED TO be conflated when displayed (see
    # verifier.py::verify_citation() -> result["similarity"]), causing a real
    # display contradiction: "Similarity: 100%" next to a status that is NOT
    # VERIFIED. strict_score exposes the pure token_sort_ratio number
    # SEPARATELY (the actual basis for is_match) so the display can always
    # show the number that DECIDED the status, without mixing it up with the
    # loosened number used only for the 60% threshold. None for
    # semantic_match() (there is no "strict vs loose" concept at that step).
    strict_score: float = None
    # 3B-4c item 1: semantic matching -> the abstract sentence that matches best against the
    # citation sentence (None if the abstract has only 1 sentence)
    best_sentence: str = None


# ---------------------------------------------------------------------------
# Main module
# ---------------------------------------------------------------------------

def _load_local_only(model_name):
    """Loads SBERT ONLY from the local cache, sending no request to the HuggingFace Hub. `local_files_only` alone isn't enough:
    huggingface_hub still downloads the «agent harnesses registry» by itself (at most once per 24 hours) — only skipped when
    constants.HF_HUB_OFFLINE is on, so that flag is set while loading and restored afterwards. No local model -> raises (the
    caller downloads it as before)."""
    import huggingface_hub.constants as hc
    old = hc.HF_HUB_OFFLINE
    hc.HF_HUB_OFFLINE = True
    try:
        return SentenceTransformer(model_name, local_files_only=True)
    finally:
        hc.HF_HUB_OFFLINE = old


class TextSimilarityChecker:
    """
    Wraps 2 text-matching techniques: fuzzy matching (cheap, fast) and
    semantic embedding (more accurate, more resource-hungry).

    1. fuzzy_match_title() is used first to quickly filter whether the cited title
        matches any paper returned by the search APIs.
    2. If in doubt (a low score or more certainty needed),
        semantic_match() compares the citing sentence's meaning with the abstract.

    NOTE: the full procedure (including the API calls, link validation, and combining the 2
    steps above into 1 VERIFIED/SUSPICIOUS/HALLUCINATED status) lives in
    verify_citation() in verifier.py, NOT in this class.
    """

    def __init__(
        self,
        model_name: str = None,
        fuzzy_threshold: float = None,
        semantic_threshold: float = None,
        needs_verification_threshold: float = None,
    ):
        """1.0.0: parameters left as None -> taken from the config (checker.config: sbert.model, verdict_rules.*); the default
        values are unchanged (all-MiniLM-L6-v2, 85, 0.55, 60).

        model_name: the SBERT model - "all-MiniLM-L6-v2"

        fuzzy_threshold: the % similarity threshold (0-100) for treating a title as matched
        with enough confidence (automatically VERIFIED).
        semantic_threshold: the cosine-similarity threshold (0-1) for treating the meaning as matched.
        needs_verification_threshold: the lower % threshold (0-100, < fuzzy_threshold)
        -- a score between this threshold and fuzzy_threshold is labelled "needs manual
        verification" (NEEDS_VERIFICATION) instead of "fabricated" (HALLUCINATED) right
        away, since pure fuzzy string matching very easily over-penalizes
        small differences (a missing subtitle, a missing author...) that don't
        amount to fabrication -- only a score BELOW this threshold is confident enough to
        assign HALLUCINATED automatically. Used in verifier.py::verify_citation().

        WARNING: the thresholds above are estimated DEFAULT values, not yet calibrated
        with real data. Before using the figures for a thesis, run them
        on 1 hand-labelled (right/wrong) citation set to find the best separating
        threshold, instead of keeping these defaults.
        """
        # 2F-1 task 3: model already on the machine -> loaded OFFLINE (no contact with the HuggingFace Hub); only downloaded if missing.
        from checker import config as _cfg
        model_name = model_name or _cfg.get("sbert.model")
        fuzzy_threshold = _cfg.get("verdict_rules.fuzzy_threshold") if fuzzy_threshold is None else fuzzy_threshold
        semantic_threshold = _cfg.get("verdict_rules.semantic_threshold") if semantic_threshold is None else semantic_threshold
        needs_verification_threshold = (_cfg.get("verdict_rules.needs_verification_threshold")
                                        if needs_verification_threshold is None else needs_verification_threshold)
        try:
            self.model = _load_local_only(model_name)
        except Exception:
            self.model = SentenceTransformer(model_name)
        self.fuzzy_threshold = fuzzy_threshold
        self.semantic_threshold = semantic_threshold
        self.needs_verification_threshold = needs_verification_threshold

    # -------------------------------------------------------------------
    # 1. Fuzzy matching for the TITLE
    # -------------------------------------------------------------------
    # FIX bug N: token_sort_ratio() (Levenshtein-ratio-style, measured over the WHOLE
    # of both strings) heavily penalizes the case where one side is the FULL title (with a long subtitle)
    # and the other is a SHORTENED title (CrossRef/arXiv/Scholar candidates often
    # only return the main book name, dropping the subtitle) -- even though it's CERTAINLY the same
    # source. Real evidence: [63] McElreath "Statistical rethinking: A
    # Bayesian course with examples in R and Stan" vs the CrossRef candidate
    # "Statistical Rethinking" (a real DOI confirms the right book) -> only 34.4%.
    #
    # A rapidfuzz SURVEY: partial_ratio() (finds the best matching SUBSTRING between
    # 2 strings, not requiring the WHOLE length to match) gives 100.0% for the case above (the
    # shortened title fits neatly as the semantic PREFIX of the full title) -- the right direction.
    # token_set_ratio() does NOT rescue this case (tested directly, still
    # 34.4%, exactly like token_sort -- these 2 strings share fewer tokens in the set sense
    # than expected). WRatio() (combining several rapidfuzz heuristics)
    # also rescues the real case (85-90%), BUT both partial_ratio() AND
    # WRatio() cause serious FALSE POSITIVES if used as the main measure:
    # a self-built "negative" control set (2 REALLY DIFFERENT sources, sharing only a few
    # opening words/phrases) found: the pair "Statistical Rethinking: A Comprehensive
    # Survey of Modern Cryptographic Protocols" (synthetic, illustrating the risk)
    # vs "Statistical Rethinking" (the real book) -> partial_ratio=100%,
    # WRatio=90% -- ABOVE fuzzy_threshold=85% even though they're 2 COMPLETELY
    # DIFFERENT sources, sharing only an opening phrase. The pair "Introduction to Algorithms and
    # Data Structures for Competitive Programming" vs "Introduction to the
    # Theory of Computation" (2 real textbooks with entirely different content) also
    # gives WRatio=85.5% -- the same problem.
    #
    # DECISION (exactly per requirement 7 -- NOT forcing a high-risk solution
    # when a real false positive is found): token_sort_ratio is NOT replaced
    # as the basis for is_match (the 85% VERIFIED threshold -- the "trust automatically,
    # no human review needed" threshold -- is KEPT, perfectly safe,
    # behavior unchanged). partial_ratio() is ONLY used as an AUXILIARY
    # signal, which can RAISE the reported .score (affecting the
    # needs_verification_threshold=60% in verifier.py -- the boundary "needs
    # human review" vs "automatically labelled Fabricated", NOT the automatic
    # acceptance boundary), NEVER used to decide is_match. For the 2
    # negative cases above: token_sort_ratio is still only 43.1%/52.2% (is_match=False,
    # unchanged) -- the .score may be raised (43.1->100%,
    # 52.2->60.3%), putting them in NEEDS_VERIFICATION instead of
    # HALLUCINATED -- AN ACCEPTABLE TRADE-OFF (a reviewer would see right away that the 2
    # sources are unrelated within seconds, very different from the risk of automatically
    # VERIFYING a fabricated source by mistake).
    #
    # partial_ratio() is ONLY applied when the 2 strings' LENGTHS differ by > 40% (requirement
    # 4 -- narrowing the scope of impact) -- titles of nearly equal length
    # (the normal case, the majority) keep the OLD behavior 100%, with no
    # partial_ratio computed at all (see the negative test "Deep Learning..." of nearly
    # equal length, len_ratio=1.00 -> the gate is NOT triggered, the score is
    # unchanged).
    _LENGTH_RATIO_GATE = 1 / 1.4  # min(len)/max(len) < ~0.714 <=> 1 ben dai hon ben kia >40%

    def fuzzy_match_title(self, cited_title: str, candidate_titles: List[str]) -> SimilarityResult:
        """
        Matches the cited title against the list of titles returned by the APIs
        (arXiv / Semantic Scholar / Crossref / Google Scholar) to find the best-matching
        paper. token_sort_ratio is the MAIN basis (unaffected by word
        order) -- see FIX bug N above for why partial_ratio is added as an auxiliary
        signal that ONLY affects the reported .score, NOT
        is_match (the VERIFIED threshold).
        """
        best_strict_score = 0.0   # used ONLY for is_match -- NOT changed
        best_reported_score = 0.0  # may be "loosened" by partial_ratio
        best_title = ""
        for candidate in candidate_titles:
            a, b = cited_title.lower(), candidate.lower()
            strict_score = fuzz.token_sort_ratio(a, b)
            reported_score = strict_score

            len_a, len_b = len(a), len(b)
            if len_a and len_b:
                length_ratio = min(len_a, len_b) / max(len_a, len_b)
                # 3B-4b task 3: ONLY loosened when the CITED title is shorter than the candidate title (the citation is cut /
                # missing a subtitle), OR the cited title is longer but its MAIN title (before ":"/"."/"—", minus "(3rd ed.)",
                # markdown characters) EXACTLY EQUALS the candidate title (a book with a subtitle the database doesn't record).
                # A cited title that's longer because it has EXTRA other words (e.g. a fabricated title containing a whole
                # shorter real title) -> token_sort only, no loosening.
                if length_ratio < self._LENGTH_RATIO_GATE and (len_a < len_b or _main_title(a) == _norm_title(b)):
                    reported_score = max(reported_score, fuzz.partial_ratio(a, b))

            if strict_score > best_strict_score:
                best_strict_score = strict_score
            if reported_score > best_reported_score:
                best_reported_score = reported_score
                best_title = candidate

        is_match = best_strict_score >= self.fuzzy_threshold
        return SimilarityResult(
            score=round(best_reported_score / 100, 3),
            is_match=is_match,
            method="fuzzy",
            detail=f"Khớp gần nhất: '{best_title}' ({best_reported_score:.1f}%)",
            strict_score=round(best_strict_score / 100, 3),
        )

    # -------------------------------------------------------------------
    # 2. Semantic matching for the CONTENT (citing sentence vs abstract)
    # -------------------------------------------------------------------
    def semantic_match(self, cited_sentence: str, source_abstract: str) -> SimilarityResult:
        """
        Checks whether the essay's citing sentence is really related in
        meaning to the source's abstract.

        NOTE: this function does NOT check for an empty source_abstract itself -- the caller
        (verifier.py) guards with "if abstract:" before calling. If this
        function is used standalone elsewhere, check beforehand, since matching against
        an empty string still runs (thanks to the epsilon in _cosine_similarity) but
        gives a meaningless result.
        """
        # 3B-4c task 1: a multi-sentence abstract -> cosine between the citing sentence and EACH abstract sentence, taking the MAX
        # (a citing sentence usually rephrases one idea of the source; comparing with the whole long abstract dilutes the score).
        # A 1-sentence abstract -> as before.
        sentences = _split_sentences(source_abstract)
        best_sentence = None
        if len(sentences) > 1:
            embeddings = self.model.encode([cited_sentence] + sentences)
            scores = [self._cosine_similarity(embeddings[0], e) for e in embeddings[1:]]
            k = int(np.argmax(scores))
            score, best_sentence = scores[k], sentences[k]
        else:
            embeddings = self.model.encode([cited_sentence, source_abstract])
            score = self._cosine_similarity(embeddings[0], embeddings[1])

        is_match = score >= self.semantic_threshold
        detail = (
            "Nội dung trích dẫn phù hợp với nguồn"
            if is_match
            else "Nội dung trích dẫn KHÔNG khớp ngữ nghĩa với nguồn — nghi ngờ diễn giải sai hoặc bịa"
        )
        return SimilarityResult(
            score=round(float(score), 3),
            is_match=is_match,
            method="semantic",
            detail=detail,
            best_sentence=best_sentence,
        )

    @staticmethod
    def _cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
        # FIX: an epsilon against division by 0 if one of the 2 embeddings is close to the 0-vector
        # (may happen when encoding an empty string, depending on the model).
        denom = np.linalg.norm(vec_a) * np.linalg.norm(vec_b)
        return float(np.dot(vec_a, vec_b) / (denom + 1e-8))


# ---------------------------------------------------------------------------
# Example -- calls the 2 steps fuzzy + semantic directly WITHOUT the full verifier.py
# (no link check, no API call to find candidates -- candidate_titles and
# source_abstract must be supplied)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    checker = TextSimilarityChecker()

    candidate_titles_from_api = [
        "Attention Is All You Need",
        "BERT: Pre-training of Deep Bidirectional Transformers",
    ]
    cited_title = "Attention is all you need"
    cited_sentence = "Cơ chế self-attention giúp mô hình xử lý song song toàn bộ chuỗi đầu vào."
    source_abstract = (
        "We propose the Transformer, a model architecture relying entirely on "
        "an attention mechanism to draw global dependencies between input and output."
    )

    title_result = checker.fuzzy_match_title(cited_title, candidate_titles_from_api)
    print(f"[fuzzy] score={title_result.score} match={title_result.is_match} -> {title_result.detail}")

    if title_result.is_match:
        semantic_result = checker.semantic_match(cited_sentence, source_abstract)
        print(f"[semantic] score={semantic_result.score} match={semantic_result.is_match} -> {semantic_result.detail}")