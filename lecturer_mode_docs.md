# `run_pipeline_5.py` — Whole-document claim audit (detailed vs lecturer mode)

Audits the whole document text, looking for sentences that are UNSUPPORTED / WRONG / CONTRADICTORY in a thesis. One
pipeline, two ways to present the result — chosen with `--mode`:

| mode | for | presentation | default |
|---|---|---|---|
| `detailed` | **students** fixing their own essay | lists EVERY sentence, grouped by severity → category, each with a concrete `action` (rewrite / add_citation / ...) | **yes** (not passing `--mode` = detailed; behaviour unchanged from before lecturer mode existed) |
| `lecturer` | **instructors** grading an essay | grouped by HOW MUCH IT AFFECTS THE GRADE (not by technical category), "writing-habit" claims merged per chapter, not every one listed. Does NOT compute a score/rating itself | off, turn on with `--mode lecturer` |

## Running it

```bash
# Student (detailed report, as before)
python run_pipeline_5.py <file>_sections.json --unsupported-only --backend openai --workers 8

# Instructor (summary version)
python run_pipeline_5.py <file>_sections.json --mode lecturer --backend openai --workers 8 --lang vi
```

`--mode lecturer` automatically turns on `--unsupported-only` + `--check-factual-errors` +
`--check-contradictions` — no need to pass those 3 flags by hand when using lecturer mode.

## Related flags

| flag | default | effect |
|---|---|---|
| `--mode {detailed,lecturer}` | `detailed` | choose the presentation (see table above) |
| `--unsupported-only` | off | only find + print claims that are UNSUPPORTED (a leaner, faster mode). Forced on automatically with `--mode lecturer` |
| `--check-factual-errors` | **off** | adds one extra LLM call per chunk to check for "attributing feature A to technology B" mix-ups (e.g. "Express employs virtual DOM" — virtual DOM belongs to React). Roughly doubles the call count, +~$0.006–0.01 / document. Off by default in `detailed` mode so it doesn't change the cost/behaviour of the existing detailed report and web audit ([app.py](app.py) doesn't pass this flag) — `--mode lecturer` turns it on automatically |
| `--check-contradictions` | **off** | adds one cross-section pass after the main audit: compares upbeat self-assessment sentences in the Conclusion/Significance against the real numbers in the Testing chapter (e.g. "data is kept secure" vs. "33 security hotspots"). ~+$0.002, +2–4 s / document. Off by default for the same reason — `--mode lecturer` turns it on automatically |
| `--backend {ollama,openai}` | `ollama` | `openai` (gpt-4o-mini) is much faster and can run in parallel; needs `OPENAI_API_KEY` in `.env` |
| `--workers N` | `1` | number of chunks run in parallel — only worth >1 with `--backend openai` |
| `--lang {en,vi}` | `en` | display language — costs no extra model call, the translation comes from the same audit call |

Neither `--check-factual-errors` nor `--check-contradictions` **touches** the existing detailed report or web audit
unless turned on by hand — `app.py` (`/report/scan`) calls `run_pipeline5_collect(...)` without passing these two
flags, so the web audit's behaviour/cost is unchanged.

## LLM cost cache

Every LLM call (classify, `--check-factual-errors`, `--check-contradictions`, including the full mode when not using
`--unsupported-only`) goes through an on-disk cache (`.audit_cache/`, gitignored) before the real call. **Additive,
doesn't change the audit result** — it only avoids calling the LLM again when not needed.

- **Cache key** = `sha256(PROMPT_VERSION[namespace] + the fully rendered prompt)`. It auto-invalidates when the
  chunk content changes OR when a prompt template is edited (a different rendered prompt → a different hash);
  `PROMPT_VERSION` is a manual escape hatch to force-bust the cache without changing the prompt.
- **Global, not per file** — the key is based only on content (the chunk text + section title rendered into the
  prompt); no filename or report_id is part of the key or the cache path. Two different documents containing the
  exact same passage (e.g. both copied from the same source) will naturally cache-hit each other, with no extra
  configuration needed.
- Each kind of call has its own cache namespace (`classify`, `audit_full`, `factual_error`, `contradiction`) — one
  chunk can go through several kinds of check, each cached independently.
- `--no-cache`: skip the cache entirely (no read, no write) — use this when debugging or when you want to see the
  model's real variance.
- At the end of each run it prints `[cache] <kind>: N/M chunks from cache, K new LLM calls` for each namespace that
  was used, and `[openai cache] ...` if OpenAI also cached part of the prompt itself (the static-instructions-first /
  dynamic-content-last structure is deliberately designed to take advantage of this).
- Measured in practice: an unchanged test file → the second run drops from ~45 s/138 calls to **0.9 s/0 calls**, with
  byte-identical output (severity/category/counts) to the first run.

**Semantic caching (caching by semantic similarity instead of an exact match) — TRIED AND DECIDED AGAINST.**
Cross-document exact/near-match rates were measured on 3 independent real thesis documents (after spotting and
removing one noisy pair — two different parses of the SAME document, which had initially inflated the measured rate
to 62.8%): the result was **0% exact-match, 0% near-match (Jaccard ≥ 0.90), 0.64 at the highest** — well below the
30–40% threshold that would have made semantic caching worth considering. Different students paraphrase differently
even for the same technical definition, so semantic caching isn't worth the extra dependency (an embedding model), a
vector store, and the risk of a wrong cache hit (two near-identical sentences with genuinely different severities
getting the same cached result).

⚠️ The sample is only 3 independent documents (this project's own test history, not a real thesis corpus) — if a
larger dataset later (10–20+ real theses) shows a significantly higher duplication rate, this decision could be
revisited by rerunning `experiment_global_cache_dedup.py` on the new set.

## Classification (7 categories, merged into 3 tiers in lecturer mode)

| Tier (lecturer) | Severity | Category (`claim_type`) | Source |
|---|---|---|---|
| **① Affects academic integrity** | high | `factual_error` — technically WRONG content (attributing feature A to B) | `--check-factual-errors` |
| | high | `contradicted_by_evidence` — contradicts, or goes far beyond, the document's own numbers | `--check-contradictions` |
| **② Academic writing habits** | high | `overgeneralization` — an absolute claim with no numbers behind it | main audit |
| | medium | `opinion_attribution` — an opinion WITH a stated holder but no citation | main audit |
| | medium | `unattributed_quality_claim` — a claim about a technology's quality, with NO stated holder | main audit |
| | medium | `self_assessment` — the author team rating their own product | main audit |
| | high | `unverified_statistic` — a specific figure with no citation | main audit |
| **③ Doesn't affect grading** | low | `factual_definition` — a technical definition with no citation | main audit |
| | low | `design_specification` — a description of the system being built | main audit |

(Severity here is the category's own internal severity — lecturer mode regroups these into its own tiers and doesn't
use this severity directly. `overgeneralization` and `unverified_statistic` are severity=high in the detailed report
but sit in Tier ② in lecturer mode, because by nature they are "writing habits", not an academic-integrity issue.)

Also: claims that are really system-specification material (use-case/actor/requirement tables) are pre-filtered out
of the audit and listed separately under "Excluded", with a reason.

## Known limitation — Step 4 (`unverified_own_requirement`) NOT implemented

The original plan: cross-check non-functional requirements (the "List of requirements" table) against the test cases
in the Testing chapter, and flag any requirement with no matching test case.

**Surveyed on real data and decided against** — reason: the Testing chapter of this kind of thesis usually has no
text describing each test case, only **screenshots** (e.g. "Figure 5.8 Test case 01" ... "Figure 5.12 Test case 05" —
with no caption describing the content). There is nothing to cross-check by text/keyword against the non-functional
requirements. An alternative (scanning the whole Testing/Implementation chapter for topic keywords instead of
matching test case by test case) is technically feasible but gives a much weaker signal than the 3 steps already
built (factual_error, contradicted_by_evidence, category classification) — not worth the added complexity. Worth
revisiting if a document with a text-based test-case table is ever seen.
