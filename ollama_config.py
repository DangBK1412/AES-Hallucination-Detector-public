"""
Ollama config SHARED by step02_feedback_generation.py and
step03_claim_extraction.py -- merged from 2 independent definitions (which led to a
bug: both hard-coded OLLAMA_NUM_CTX=2048, and fixing one while forgetting the other would
leave the config inconsistent between 2 LLM calls of the same pipeline).

OLLAMA_NUM_CTX -- HISTORY:
Originally 2048 (lowered from Ollama's default 4096) so the whole model fits in small GPU VRAM
(RTX 2050 4GB) -- 4096 split the model 33%/67% CPU/GPU, slowing the whole
pipeline. 2048 is too small for REAL LONG CHAPTERS (not 1 short excerpt
as originally assumed): a "grade the whole essay" trial on a real thesis hit
Ollama returning 400 "exceeds the available context size" right at CHAPTER 2
(THEORETICAL BACKGROUND, 6950 tokens) -- this bug AFFECTS THE CURRENT
1-SECTION PRODUCTION PATH too, not just "grade the whole essay": if an instructor
picks 1 long chapter as --section, the pipeline would fail with 400 today.

TRIED raising it to 16384 (2026-09-22): the same prompt/temperature=0/seed=42, rerun
in a NEW PYTHON PROCESS (not repeated within the same process) gave
DIFFERENT feedback (a paraphrase) across different starts -- while
num_ctx=2048 gave exactly 1 identical result over many fresh-process trials.
This is NORMAL llama.cpp/Ollama BEHAVIOR (a KV-cache/batch
layout that differs with the context size changes floating-point error
between starts), NOT A BUG -- the non-determinism fix (temperature=0
+seed) had previously ONLY been verified at num_ctx=2048, never verified
at another value; 16384 itself IS STILL deterministic within the SAME
process (3 identical repeats). It doesn't block choosing 16384, as long as 1
value is FIXED and a new baseline is used (see below).

THE VRAM FIGURES FROM THE FIRST MEASUREMENT (2026-09-22, morning) WERE WRONG -- CORRECTED: nvidia-smi
peak sampling read "peak VRAM unchanged between 2048/16384" (2315 MiB for
both) -- A WRONG CONCLUSION since nvidia-smi ONLY sees the GPU part, not the part of the model
pushed onto the CPU (system RAM). Re-measured with `ollama ps` (which clearly shows the real CPU/GPU %)
on the SAME short excerpt (CHAPTER 5, report_01_good_match) at 4 num_ctx
values, confirming the reviewer's suspicion:
    num_ctx=2048:  size 3.2 GB   27%/73% CPU/GPU
    num_ctx=8192:  size 4.1 GB   42%/58% CPU/GPU
    num_ctx=10240: size 4.4 GB   47%/53% CPU/GPU
    num_ctx=16384: size 5.4 GB   58%/42% CPU/GPU   (over half the model runs on the CPU)
The higher num_ctx, the CLEARLY higher the share of the model pushed onto the CPU (much slower)
-- this is the REAL reason for the +53.7% time measured earlier, not "just because
of a longer prompt" as first guessed.

THE ACTUAL TOKENS NEEDED (counted from the real crash itself, not estimated): the longest
chapter observed in the whole real thesis corpus (bai_B CHAPTER
II - THEORETICAL FRAMEWORK, 6456 words) requires 8527 tokens for the WHOLE PROMPT (excerpt
+ criterion + template) -- a REAL NUMBER from Ollama's error message, not
an estimate. So 8192 is NOT ENOUGH (short by ~335 tokens, it would still crash on exactly this
chapter). 10240 is long enough (~1700 tokens to spare over the largest observed
case, including the generated output) WHILE still keeping most of the model on the GPU
(53%, instead of only 42% at 16384).

OVERFLOW HANDLING ADDED (2026-09-22, 4th feedback round) -- crash prevention NO LONGER relies on 1
num_ctx number: step02_feedback_generation.py::
_truncate_excerpt_for_context_budget() estimates the remaining token budget
(num_ctx - 700 tokens for the template/criterion/grounding/output) and TRUNCATES
essay_excerpt if it exceeds it, with a clear print() warning, INSTEAD OF letting Ollama
return a 400 error. Verified: bai_B CHAPTER II (6456 words, which previously
crashed at num_ctx=2048) now runs, printing the truncation warning (898 words kept), with no
error. From now on num_ctx is chosen PURELY by speed/GPU split, no longer having to
"carry" the crash-prevention role -- if another thesis has a chapter longer than 8527
tokens, the pipeline will TRUNCATE + warn instead of crashing, no longer the
"unfixed, just raise the threshold" crash risk feared earlier.

REAL TIMINGS at 10240 vs 16384 (2026-09-22, on the real longest chapter itself
-- baocao2 CHAPTER 2, 5059 words, after overflow handling so neither value
crashes anymore):
    num_ctx=10240: 75.89s
    num_ctx=16384: 88.04s   (+16% slower than 10240)
Combined with the GPU share (53% vs 42%) and VRAM (4.4GB vs 5.4GB) measured earlier,
10240 beats 16384 on ALL 3 criteria (faster, more GPU, less
VRAM) while still handling the longest observed chapter + with overflow handling for
unexpected cases.

10240 FIXED (2026-09-22, 5th feedback round -- APPROVED, APPLIED): replacing
2048. Reasons: (a) faster than 16384 on the real longest chapter (75.89s vs
88.04s, +16%), (b) a better GPU split (53% vs 42%), lower VRAM (4.4GB vs
5.4GB); (c) together with _truncate_excerpt_for_context_budget() (step02_feedback
_generation.py) handling overflow at the LLM-call layer, NO num_ctx number has to
"carry" the crash-prevention role anymore -- 10240 is chosen PURELY by speed/GPU split.
The existing 24-chapter table (eval/d1_d2_chapter_measurement_2026-09-22.json) is still
at 16384 -- the baseline NEEDS re-measuring at 10240 before the final before/after
comparison (not done yet, see the D1/D2 diagnosis report 2026-09-22, 5th
feedback round, next item).

NOT DONE (optional, the reviewer's suggestion): try a lighter quantization
of qwen3:4b to see whether it pushes the GPU share close to 100% at 10240 --
skipped this time since it needs a new model download, not quick; can be done later if
needed.
"""

from checker import config as _config   # 1.0.0: value taken from 3-layer config (default 10240 / 42)

OLLAMA_NUM_CTX = _config.get("ollama.num_ctx")
"""CHANGED from 2048 -> 10240 (2026-09-22, 5th feedback round, APPROVED). See the
docstring above for the full figures (timing, GPU split, VRAM) and the reasons
for the choice."""

OLLAMA_SEED = _config.get("ollama.seed")
"""A fixed seed shared by step02/step03 -- see call_llm_ollama() in both
files and aes_current_state.md (the non-determinism section) for the full context."""
