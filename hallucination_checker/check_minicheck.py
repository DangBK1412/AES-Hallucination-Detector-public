"""
The next step after parse_sections.py: feeds section content into MiniCheck
to check whether 1 feedback sentence (claim) is supported by the submission (document).

SETUP (needs a machine with a GPU/enough RAM, model checkpoint ~1.5GB):
    pip install "minicheck @ git+https://github.com/Liyan06/MiniCheck.git@main"

NOTE: the package named "minicheck" on PyPI is NOT this one -- it's a different
formal-model checker that happens to share the name. Install from the right GitHub repo
Liyan06/MiniCheck as above, not a bare "pip install minicheck".
"""

import json
import os
from contextlib import contextmanager
from unittest.mock import patch

import transformers
from minicheck.minicheck import MiniCheck

# FIX: cache_dir="./ckpts" (relative path) resolved against the CALLER's
# cwd, not this file's own directory. When check_feedback_against_essay()
# is invoked from run_pipeline_2.py (run from the project root), that
# pointed at a DIFFERENT, incomplete "ckpts/" checkpoint at the project
# root instead of the working one right next to this file -- causing
# "device_map had weights offloaded to disk" errors from transformers.
# Always resolve relative to THIS file so the caller's cwd can't matter.
_CKPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ckpts")


@contextmanager
def _force_cpu_device_map():
    """minicheck.inference.Inferencer hardcodes device_map="auto" (not
    something check_feedback_against_essay() can override from outside),
    which lets HF Accelerate offload layers to disk under memory pressure.
    This checkpoint isn't saved in safetensors format, so that offload path
    crashes with "device_map had weights offloaded to disk... Please
    provide an offload_folder" -- a real transformers bug for non-safetensors
    checkpoints, not something specific to our setup. The model comfortably
    fits on CPU alone (confirmed: ~1s/claim, no GPU involved even when
    loading succeeds), so force device_map="cpu" here to skip Accelerate's
    dispatch/offload logic entirely and make loading deterministic."""
    orig_seq_cls = transformers.AutoModelForSequenceClassification.from_pretrained
    orig_seq2seq = transformers.AutoModelForSeq2SeqLM.from_pretrained

    def _pin_cpu(from_pretrained_fn):
        def wrapped(*args, **kwargs):
            kwargs["device_map"] = "cpu"
            return from_pretrained_fn(*args, **kwargs)
        return wrapped

    with patch.object(transformers.AutoModelForSequenceClassification, "from_pretrained", _pin_cpu(orig_seq_cls)), \
         patch.object(transformers.AutoModelForSeq2SeqLM, "from_pretrained", _pin_cpu(orig_seq2seq)):
        yield


MINICHECK_SUPPORTED_THRESHOLD = 0.03
"""The supported/unsupported decision threshold on MiniCheck's raw probability
(replacing the library's default 0.5 threshold) -- calibrated 2026-09-22 (the
D1/D2 diagnosis report, 7th feedback round), on eval/ground_truth_claim_support_
labels_2026-09-22.json (71 hand-labelled samples: 21 group B/10 group C/2 group A/38
supported_confirmed).

WHY LOW (not 0.5): D2 (run_pipeline_3.py::
_compute_criterion_score()) is an AND over ALL claims of a chapter -- 1
claim WRONGLY scored unsupported (a group-B error) can break D2 for the WHOLE
CHAPTER, while 1 claim LENIENTLY scored supported (a group-C error) only slightly
inflates D1 (a ratio), not breaking the AND-gate. Asymmetric cost -> leaning
toward a LOW threshold rather than a neutral 0.5.

CALIBRATION FIGURES (on 69 samples, stratum A EXCLUDED -- n=2, too small to
influence the decision, see below):
    t=0.5 (old):  accuracy=69.6% (48/69)  B=0%    C=100%  supported_confirmed=100%
    t=0.10:      accuracy=82.6% (57/69)  B=52.4% C=80%   supported_confirmed=100%
    t=0.03 (CHOSEN): accuracy=88.4% (61/69) B=76.2% C=70%  supported_confirmed=100%
    t=0.02:      accuracy=88.4% (61/69)  B=85.7% C=50%   supported_confirmed=100%
Leave-one-out (the threshold chosen on the remaining folds, avoiding peeking at the answers --
a more honest estimate than full-69): accuracy=85.5%, B=76.2%, C=50%. Close to
full-69 at t=0.03 (~3 percentage points optimistic) -- no sign of heavy overfitting.

t=0.02 and t=0.03 tie on total accuracy but differ in profile (0.02 favors B, is lighter on C;
0.03 is more balanced, keeping C above coin-flip) -- NO signal strong
enough to choose 0.02 over the agreed default 0.03.

STRATUM A (real contradictions) is NOT used to choose the threshold -- n=2, 1 flipped sample
shifts the whole stratum +/-50%. Reported separately for reference: at t=0.03, A=50% (1/2); at
t=0.1, A=100% (2/2). AN INDEPENDENT FINDING (unrelated to the threshold choice): of the
31 hand-labelled "intrinsic" claims, ONLY 2/31 (6%) are real contradictions (group
A) -- internal contradiction is a RARE EVENT, while D2 uses it as a BINARY
GATE for the whole chapter. That's the argument for redesigning D2 (the next
Phase), NOT solvable just by changing the MiniCheck threshold.

RISK: calibrated on exactly 71 samples (no separate independent validation set)
-- do NOT quote the figures above as this threshold's "real accuracy"
without n=71 and the LOO caveat. See the D1/D2 diagnosis report 2026-09-22
for the whole selection process."""


def load_content_sections(json_path: str) -> list[dict]:
    """Reads the JSON file exported by parse_sections.py, taking only content sections."""
    with open(json_path, encoding="utf-8") as f:
        sections = json.load(f)
    return [s for s in sections if s["section_type"] == "content" and s["full_text"]]


def check_feedback_against_essay(
    feedback_claims: list[str],
    essay_sections: list[dict],
    evidence_docs: list[str] | None = None,
) -> list[dict]:
    """
    For each claim in the feedback, checks whether it's supported by the submission.

    evidence_docs (optional): 1 separate text passage for EACH claim (in the same
    order as feedback_claims) -- usually the top_chunk["text"] found in
    Stage 4 (Evidence Retrieval). ALWAYS pass this parameter when calling from
    the real pipeline: if omitted, the function falls back to the old behavior -- joining ALL
    of essay_sections' content as a shared premise for EVERY claim, which is only acceptable
    for short essays. For real essays (dozens/hundreds of sections), MiniCheck
    has to reprocess that whole huge text for EACH claim, making the running
    time soar (measured in practice: ~380 seconds/claim on a 121-section
    essay, vs ~1 second/claim when each claim only gets its 1 relevant
    passage) -- and it's also less accurate, since MiniCheck has to "find a needle in a haystack"
    across the whole essay instead of focusing on the right passage.

    Returns a list of results: claim, predicted label (support/unsupport), and
    probability.
    """
    with _force_cpu_device_map():
        scorer = MiniCheck(model_name="roberta-large", cache_dir=_CKPTS_DIR)

    if evidence_docs is not None:
        if len(evidence_docs) != len(feedback_claims):
            raise ValueError(
                f"evidence_docs phải cùng độ dài với feedback_claims "
                f"({len(evidence_docs)} != {len(feedback_claims)})"
            )
        docs = evidence_docs
    else:
        # The old fallback: joins the full_text of all content sections into 1
        # overall document -- only for when there are no evidence_docs from
        # Stage 4 (e.g. calling this function directly outside the main pipeline).
        full_essay_text = "\n\n".join(s["full_text"] for s in essay_sections)
        docs = [full_essay_text] * len(feedback_claims)

    _pred_label_unused, raw_prob, _, _ = scorer.score(docs=docs, claims=feedback_claims)
    # The library's pred_label is NOT used (it thresholds hard at 0.5 inside
    # minicheck.minicheck.MiniCheck._score_inferencer) -- re-thresholded
    # with MINICHECK_SUPPORTED_THRESHOLD below, see that constant's docstring
    # for the calibration reasons/figures.

    results = []
    for claim, prob in zip(feedback_claims, raw_prob):
        supported = prob >= MINICHECK_SUPPORTED_THRESHOLD
        results.append({
            "claim": claim,
            "supported": supported,          # 1 = supported, 0 = suspected hallucination
            "confidence": round(float(prob), 4),
            "flagged_for_logic_checker": not supported,  # the next step in the pipeline
        })
    return results


if __name__ == "__main__":
    # Example: suppose this is LLM-generated feedback for a submission
    example_claims = [
        "Bài viết đã trích dẫn đầy đủ các nguồn tài liệu theo chuẩn IEEE.",
        "Chương 3 của bài luận thiếu phần phân tích yêu cầu phi chức năng.",
    ]

    essay_sections = load_content_sections(r"C:\Users\anhem\Downloads\citation_checker\output2_sections.json")
    results = check_feedback_against_essay(example_claims, essay_sections)

    for r in results:
        status = "Đáng tin" if r["supported"] else "Nghi ngờ hallucination -> gửi Logic Checker"
        print(f"[{status}] ({r['confidence']}) {r['claim']}")