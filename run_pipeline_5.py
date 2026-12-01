"""run_pipeline_5.py -- Whole-document CLAIM INVENTORY + EVIDENCE AUDIT.

THIN WRAPPER: the actual implementation now lives in the pipeline5/ package
(split out for readability -- see pipeline5/__init__.py for the module map).
This file exists so that:
  1. `python run_pipeline_5.py ...` keeps working exactly as before.
  2. Every external file that does `from run_pipeline_5 import X` keeps
     working unchanged -- known importers at the time of this split:
     app.py (run_pipeline5_collect, build_lecturer_summary_data),
     experiment_factual_error.py, experiment_global_cache_dedup.py,
     experiment_contradicted_by_evidence.py, test_pipeline5_cache.py,
     test_pipeline5_classification.py, and run_pipeline_3.py on the
     feature/aes-criterion-scoring branch (_BARE_QUALITY_RE,
     _SYSTEM_BEHAVIOR_RE).

ENTIRELY DIFFERENT from run_pipeline_3/4.py (AES): those 2 pipelines GRADE against 1
specific rubric criterion, on 1 single excerpt, then check whether the claims
in the AI-generated FEEDBACK are right about the essay.

This pipeline5 does a DIFFERENT job: it reads the WHOLE document (every content section/
chapter), itself EXTRACTS every claim (statement) THE ESSAY ITSELF makes --
not claims in the grading AI's feedback -- then for EACH claim, asks the
LLM whether that claim is supported by ITS OWN PASSAGE with a concrete reason/mechanism/
figure, or is just a bare assertion with nothing behind it.

Used to answer the question: "in this document, which claims are made
without concrete evidence/explanation alongside them?" -- exactly the kind of output
a long-context LLM (reading the whole document in one pass) produced by hand earlier,
but here running THROUGH A LOCAL PIPELINE (Ollama, a small model, context 2048) --
see the limits in the _audit_chunk() docstring (pipeline5/audit_core.py).

AN IMPORTANT LIMIT (unlike a long-context LLM reading the whole document at once):
the "is it supported" check here ONLY looks WITHIN THE SCOPE OF THE 1 CHUNK/section
CONTAINING that claim (a local support check), with NO cross-checking between chapters
FAR APART in the document -- due to the context limit of the small model running
locally (qwen3:4b, num_ctx=2048). If 1 claim is supported by a passage IN ANOTHER
CHAPTER, this pipeline will NOT see it, and may wrongly report "unsupported" (a false
positive). The result should be treated as a HINT needing human review, not a final
verdict.

USAGE:
    python run_pipeline_5.py output/output2_sections.json
    python run_pipeline_5.py output/output2.md --raw
    python run_pipeline_5.py output/output2.md --raw --chunk-words 400 --max-chunks 20
"""

from pipeline5 import *  # noqa: F401,F403 -- re-exports for external importers, see pipeline5/__init__.py
from pipeline5.cli import main

if __name__ == "__main__":
    main()
