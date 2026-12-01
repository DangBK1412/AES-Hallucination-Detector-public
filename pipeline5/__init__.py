"""pipeline5 -- whole-document claim inventory + evidence audit.

Split out of the former single-file run_pipeline_5.py (repo root) into this
package for readability; run_pipeline_5.py is now a thin wrapper that keeps
`python run_pipeline_5.py ...` working identically and re-exports every name
external files import (app.py, the experiment_*.py scripts, the test_*.py
files) -- see that file's own docstring for the full list.

This __init__ re-exports the same names one level up, so `from pipeline5
import run_pipeline5_collect` (etc.) also works directly against the
package, not just through the run_pipeline_5.py shim.
"""

from .audit_core import _contradiction_flag, _extract_json_array_of_objects
from .chunking import _load_claim_chunks
from .collect import run_pipeline5_collect
from .contradiction import (
    _check_contradictions,
    _contra_domain_match_ok,
    _contra_load_evidence,
    _contra_why_number_mismatch,
    _CONTRA_AIM_FRAMING_RE,
)
from .factual_error import (
    FACTUAL_ERROR_PROMPT,
    _check_factual_errors_in_chunk,
    _factual_claim_is_comparison,
    _factual_finding_in_scope,
)
from .lecturer_summary import build_lecturer_summary_data
from .taxonomy import (
    ACTION_BY_TYPE,
    SEVERITY_BY_TYPE,
    _BARE_QUALITY_RE,
    _OWN_PROJECT_SECTION_RE,
    _QUANTITY_SIGNAL_RE,
    _SYSTEM_BEHAVIOR_RE,
    _reclassify,
)

# _CACHE_DIR is re-exported for backward compatibility, but code that needs
# to OVERRIDE it (e.g. tests redirecting the cache to a temp dir) must
# reassign it on the pipeline5.cache submodule itself (`from pipeline5 import
# cache; cache._CACHE_DIR = ...`), not on this package or on run_pipeline_5 --
# see cache.py's own note and test_pipeline5_cache.py.
from .cache import _CACHE_DIR, _cache_key, _cache_path, _cached_llm_call, _PROMPT_VERSION

__all__ = [
    "_contradiction_flag", "_extract_json_array_of_objects",
    "_load_claim_chunks",
    "run_pipeline5_collect",
    "_check_contradictions", "_contra_domain_match_ok", "_contra_load_evidence",
    "_contra_why_number_mismatch", "_CONTRA_AIM_FRAMING_RE",
    "FACTUAL_ERROR_PROMPT", "_check_factual_errors_in_chunk",
    "_factual_claim_is_comparison", "_factual_finding_in_scope",
    "build_lecturer_summary_data",
    "ACTION_BY_TYPE", "SEVERITY_BY_TYPE", "_BARE_QUALITY_RE",
    "_OWN_PROJECT_SECTION_RE", "_QUANTITY_SIGNAL_RE", "_SYSTEM_BEHAVIOR_RE", "_reclassify",
    "_CACHE_DIR", "_cache_key", "_cache_path", "_cached_llm_call", "_PROMPT_VERSION",
]
