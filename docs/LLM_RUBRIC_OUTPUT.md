# What the two LLMs produce on the result page: the rubric part (Ollama) and AI comments (gpt-4o-mini)

This describes the code on branch `chore/english` (version 1.0.1 candidate). Everything here was read from the code or
observed in a demo run. Nothing is inferred from the thesis text; where the thesis text (module descriptions M7/M8,
mirrored in `docs/PROJECT_SUMMARY.md`) says something different, see the last section.

**Demo used for the examples and screenshots** (no OpenAI call was made):
- the demo essay `tests/fixtures/demo_essay.pdf`, with source lookups replayed (`CITATION_REPLAY`) and the AI comments
  replayed (`CITATION_AI_REPLAY` → `tests/fixtures/demo_essay_ai_responses.json`), `OPENAI_API_KEY` empty;
- a self-authored demo rubric `tests/fixtures/demo_rubric.xlsx` (built by `tests/build_demo_rubric.py`), interpreted by
  the real local model `qwen3:4b-instruct` through Ollama;
- result: S̄ 65 (unchanged from the run without rubric and AI), 4 rubric rows, 3 AI items. First run 599 s, almost all of it
  the local LLM on a 4 GB laptop GPU; a rerun takes seconds because the Ollama answers are cached on disk.

| Vietnamese UI | English UI |
|---|---|
| ![Result page, VI, rubric and AI group open](img/result_rubric_ai_vi.png) | ![Result page, EN, rubric and AI group open](img/result_rubric_ai_en.png) |

Both parts appear in the **last group of the side table**, `<details class="group" data-group="other">`, titled
"Nội dung theo rubric và nhận xét AI" / "Rubric content and AI comments" when a rubric was used, otherwise
"Nhận xét AI" / "AI comments" (`templates/unified_result.html`, lines 103–150).

---

## Part 1 — the rubric content check (local Ollama)

Runs only when a rubric file is uploaded with the essay. Entry point: step 5 of `checker/unified_run.py:run_unified`
(line 196), which calls `checker/one_step_check.py:run_check(rubric_path, pdf_path, persist=False, use_crossref=…, ctx=…)`.

### Steps, in order

| # | Step | Function (file) | Input | Output |
|---|---|---|---|---|
| 1 | Choose the interpretation | `get_or_build` (`checker/rubric_interpret.py:597`) | rubric file | `(interpretation, how)`; order: a human-reviewed `/rubric` version for this exact file (by SHA-256) → a saved interpretation for this file → a new machine interpretation. `persist=False` in the main flow, so a new interpretation is **not saved**. |
| 2 | Pick the rubric part | `select_parts` (`rubric_interpret.py:146`) | file | xlsx: per sheet, role "rubric chấm" / "hướng dẫn/bối cảnh" / "bỏ qua" (a criterion × level table with ≥ 2 criteria, or a rubric keyword in the sheet name). docx/PDF: the whole document. |
| 3 | Split criteria | xlsx: `rubric_table_parse.parse_xlsx_rubric_any`; docx/PDF: `_legacy_rows` → `rubric_llm_extract.extract_criteria_v2` | rubric part | one criterion per row: `source` (e.g. `Rubric!A3:G3`), `quote`, `levels` |
| 4 | Rule first | `rule_groups` (`rubric_interpret.py:122`) | the criterion's verbatim text | QĐ 2020 groups matched by fixed keywords (`checker/qd2020_groups.json`); a match decides the row kind regardless of the LLM |
| 5 | LLM, twice per criterion | `rubric_criterion_rewrite.rewrite_and_classify` (`:262`), called with `num_predict=800`, then a second independent call (`cache_salt="lan-goi-thu-2"`) | criterion | see "What the model receives and returns" |
| 6 | Build the row | `row_from_llm` (`rubric_interpret.py:236`) | rule result + both LLM answers | `kind`, `groups`/`reason`/`questions`, and a `decisions` label "chắc"/"chưa chắc" (uncertain only with a concrete signal: LLM error/cut-off, answer outside the catalogue, rule vs LLM disagreement, the two calls disagreeing) |
| 7 | Drop quality questions | `_drop_quality_questions` (`:185`), regex `QUALITY_LANGUAGE_RE` | questions | judgement questions ("…rõ ràng…", "…hợp lý không") move to `dropped_questions` |
| 8 | Search spec per question | `content_evidence.make_search_spec` (`:165`) | each kept question | concepts picked by the LLM (`CONCEPT_PROMPT`, the question text only) from a fixed dictionary → heading/body keywords |
| 9 | Text layer | `ctx.text_layer()` | essay PDF | no text layer → `status = "no_text_layer"`, nothing else runs |
| 10 | QĐ 2020 checks, linked groups only | `qd2020_findings` (`one_step_check.py:82`) → `compliance_checks_v1.run_all` on a temporary sub-rubric (`build_subset_rubric`, `:59`) | essay PDF | findings for the linked clauses only |
| 11 | Citation numbers | `citation_numbers` (`:195`), only when a row links the `trich_dan` group | essay | the list-quality score and the in-body citation rate (the same numbers as the citation part) |
| 12 | Evidence index | `ctx.doc_index()` → `content_evidence.build_doc_index` (`:210`) | essay PDF | sections + ~80-word passages; needs chapter headings |
| 13 | Evaluate rows | `evaluate_row` (`one_step_check.py:219`) | rows + 10–12 | one `evaluation` per row (next table) |
| 14 | Into the JSON | `_content_from_check` (`unified_run.py:65`) | `run_check` result | the `content` block |

### What the model receives and returns

- **Model and settings:** `qwen3:4b-instruct` at `http://127.0.0.1:11434` (`config/default.json` → `ollama`),
  temperature 0, seed 42, `num_ctx` 10240, top_k 1, a 900 s timeout per call (`checker/ollama_local.py:call`, line 95).
  Answers are cached on disk (`eval_scratch/ollama_call_cache.json`), keyed by model digest + options + prompt.
- **Prompt** (`rubric_criterion_rewrite.py:_prompt`, line 172, in Vietnamese), in this order:
  1. the task: write one short sentence on "what to check in the report", using only words and numbers from the
     criterion;
  2. choose exactly one class:
     - `tat_dinh`: a check function from the catalogue, or links to existing QĐ 2020 criteria;
     - `noi_dung`: 2–5 yes/no questions for finding evidence;
     - `khong_kiem_duoc`: one reason from the fixed list `REASONS` (`:123`): ngoài phạm vi file báo cáo / cần vấn đáp /
       cần mã nguồn / cần đánh giá chất lượng của người chấm / tham chiếu văn bản khác / cần công cụ đạo văn / khác;
  3. the check catalogue (only functions allowed for the stream);
  4. the link catalogue (QĐ 2020 criteria only in this flow, ≤ 120 entries);
  5. the criterion: its sentence and each level's value and description.

  It contains **only rubric text, never the essay**.
- **Expected answer:** one JSON object
  `{"short_sentence", "classification", "function", "linked_criteria", "questions", "reason"}`. The code validates it:
  - a function outside the catalogue, invalid links or questions, or an unknown reason → the row becomes
    "không kiểm được" (reason "khác") and is flagged `out_of_catalog` → "chưa chắc";
  - broken JSON → `llm_error`, and the row also becomes "không kiểm được" ("chưa chắc").
- **Concept tagging** (step 8) is a separate, short Ollama call per question (`CONCEPT_PROMPT`, `content_evidence.py:102`).
  It returns `{"concepts": [ids]}` from a fixed dictionary; if the LLM can't be used, words in the question are matched
  instead.

### When Ollama is not running

`rewrite_and_classify` checks `ollama_local.is_server_reachable()` **before** looking in the disk cache. So an
unreachable server fails every criterion even when all answers are already cached. The only way around it is an
interpretation that was already saved or reviewed for that exact file (step 1).

The criteria fail with `llm_failed`, `machine_interpretation` raises `LLMIncomplete`, and `run_check` returns
`status = "llm_error"`. Observed with the demo rubric:

```
content.status  = "llm_error"
content.message = {'steps': [{'step': 'viết gọn + phân loại tiêu chí (LLM)', 'n_units': 4,
                   'error': 'Ollama không chạy/không tới được.'}], 'n_unprocessed': 4, 'n_total': 4}
errors[]       += {"step": "content", "message": "llm_error: {'steps': …}"}
```

On the page this is "Không đối chiếu được nội dung: …" / "The content check could not run: …", with that raw value. The
wait page marks the "Đối chiếu nội dung với rubric" / "Check content against the rubric" step "lỗi" / "error". The citation part, score and AI comments are unaffected.

A rubric that can't be read (e.g. a scanned PDF rubric) instead gives `content.status = "error"` with a sentence from
`_rubric_reason` (`unified_run.py:264`).

### Row kind → evaluation → status

| Row kind (`criterion.kind`) | How it is decided | `evaluation` | Statuses shown |
|---|---|---|---|
| `kiểm theo nhóm QĐ 2020` | keyword rule, or the LLM's function/links mapped to QĐ 2020 groups | `{"type": "group", "counts", "per_group", "issues", "unchecked"}`, plus `cite_duty` and `citation_numbers` when the group is `trich_dan` | counts of the QĐ 2020 clause statuses "đạt" / "không đạt" / "không kiểm được" ("không áp dụng" is counted but not shown), then one line per "không đạt" clause with its message |
| `nội dung` | LLM class `noi_dung` with 2–5 valid questions | `{"type": "content", "unverified": true, "note", "questions": [{question, result, page, excerpt, signals, matched_keywords, concept, reason}], "counts"}` | per question: "có bằng chứng" (a passage that may be relevant, with page and excerpt), "không tìm thấy", or "không kiểm được" (with the reason). The whole row is labelled "chưa kiểm chứng". **No LLM or NLI looks at the essay here**: `evaluate_question` (`content_evidence.py:332`) is keyword-based. |
| `không kiểm được` | LLM class `khong_kiem_duoc`, any invalid/failed LLM answer, or a `tat_dinh` answer that maps to no QĐ 2020 group | `{"type": "unsupported", "reason", "reason_detail", "council", "out_of_scope"}` | "không kiểm được: <reason>" |

**Demo result:**
- **Row 1** (citations): group, by the rule (groups `tai_lieu_tham_khao`, `trich_dan`). đạt 2, không đạt 3,
  không kiểm được 13, plus 3 issue lines.
- **Rows 2–3** (motivation, evaluation): `nội dung` with 3 and 5 questions; 2 judgement questions were dropped. Every
  question is "không kiểm được" with the reason "không xác định được chương nội dung của báo cáo (không thấy tiêu đề
  chương)": the demo essay has no chapter headings, so the evidence index can't locate content chapters.
- **Row 4** (oral defence): `không kiểm được`, reason "cần vấn đáp". The two LLM calls agreed, so it's labelled "chắc".

### Where it is in the JSON and on the page

- **JSON** (`/r/<job>.json`): `content = {rubric_used, status, header, how, message, qd2020_groups, qd2020_findings,
  rows: [{row_id, criterion, evaluation}]}`. `criterion` keeps the whole interpretation row: `quote`, `short_sentence`,
  `kind`, `groups`, `reason`, `questions`, `dropped_questions`, `question_search`, `decisions`, and the `llm` trace of
  both calls. `run.models.content = "qwen3:4b-instruct"` only when an LLM call was actually made.
- **Page:** the `#content` section inside the last group: the header (`header`, `how`), then one `.content-row` per
  rubric row (`unified_result.html`, lines 106–127).
  - The fixed labels follow the UI language.
  - The texts produced by the backend stay Vietnamese in the EN UI: `header`, `how`, the row quotes, QĐ 2020 finding
    messages, the "chưa kiểm chứng" note, reasons, and generated questions. See the EN screenshot.
- **Wait page:** the step "Đối chiếu nội dung với rubric" / "Check content against the rubric".

### Score

**There is no rubric score.** The rubric levels and points are passed to the LLM only as context; nothing adds them up.
The content block never changes `citations[]` or `overview`. `tests/test_end_to_end.py` (configuration 2) asserts
`citations` and `overview` are identical with and without rubric + AI. The demo run kept S̄ 65.

---

## Part 2 — AI comments (gpt-4o-mini)

Runs only when the user ticks "Dùng dịch vụ AI bên ngoài" **and** the server received the consent tick. Entry point:
step 6 of `run_unified` (`unified_run.py`, line 217) → `checker/ai_comment.py:run` (line 129).

### Steps, in order

1. **Gates, in this order** (`run`, lines 133–139):
   1. no consent → `status "skipped"`, note "chưa xác nhận đồng ý";
   2. a replay file configured (`CITATION_AI_REPLAY`, config `lookup.ai_replay_file`) → replay mode, **no network**;
   3. otherwise no key (`external_ai.is_configured()`) → `"skipped"`, "chưa cấu hình khóa dịch vụ AI".

   With the toggle off, `run` isn't called at all: `status "off"`.
2. **Character limit**: `limit_sections` (`:76`) chunks the content sections with pipeline5's own chunker
   (`pipeline5/chunking.py:_load_claim_chunks`, 400 words per chunk).
   - Total ≤ `max_chars` (60,000) → everything is sent.
   - Otherwise only the first chunks up to 60,000 characters (in document order), with a note saying how much was
     analysed.
3. **Temporary input file**: the sections go to `sections.json` in a temporary folder **inside the job folder**, deleted
   when the step ends.
4. **The audit**: `run_pipeline5_collect` (`pipeline5/collect.py:52`) with `check_claims.AUDIT_KW`:
   - `unsupported_only=True`, `check_factual_errors=True`, `check_contradictions=True`, `self_description_filter=False`;
   - `max_workers` 8, `use_cache=False`;
   - stdout suppressed;
   - every LLM call goes through the `llm()` closure in `run`.
5. **Each OpenAI call**: `_chat` (`:106`). One user message, `max_tokens=1024`, client `max_retries=1`, timeout
   = min(`request_timeout_s` 60, the time left in the 300 s total budget). In replay mode, the SHA-256 of the prompt is
   looked up in the replay file instead; a missing entry fails that chunk.
6. **Locating sentences**: `check_claims.to_items` (`:44`):
   - drops `design_specification` claims;
   - locates each claim in the PDF (`evidence.locate_claim`, under `PYMUPDF_LOCK`);
   - highlights exactly the quoted part and takes the context before and after;
   - removes duplicates per (page, sentence).
7. **Highlight boxes**: `_boxes_for` (`:117`) → `pdf_boxes` (kind `"ai"`; purple underline on the page and in the
   annotated PDF).
8. **Stable order**: by page, then position.

### What the prompt contains (summary)

Per chunk, `UNSUPPORTED_ONLY_PROMPT` (`pipeline5/prompts.py:37`, English):
- the task: list claims asserted without specific evidence, data, mechanism or test result;
- the definitions of the claim types (`factual_definition`, `overgeneralization`, `unverified_statistic`,
  `self_assessment`, `opinion_attribution`, `unattributed_quality_claim`, `design_specification`), with trigger words;
- the per-item fields to return;
- the section title and the excerpt.

The same run also makes:
- one `FACTUAL_ERROR_PROMPT` call per chunk;
- a cross-section `CONTRADICTION_PROMPT` pass, which may make no calls when there are no candidates.

In the demo: 6 calls for 3 chunks, 6,892 prompt tokens and 367 completion tokens (as recorded in the replay file).

### What each item looks like

The model returns a JSON array of
`{claim, claim_type, confidence, confidence_note, reason, claim_vi, reason_vi}`. After steps 6–8 each item in
`ai_comment.items` is:

```json
{"sentence": "Today more than 85% of university instructors check student reference lists with automated tools.",
 "page": 1, "claim_type": "unverified_statistic",
 "reason_vi": "Không có nguồn trích dẫn cho thống kê này.", "reason": "There is no cited source for this statistic.",
 "pdf_boxes": [{"page": 1, "bbox": [72.0, 239.6, 459.6, 251.6], "kind": "ai"}, "…"],
 "context_before": "…", "context_after": "…"}
```

The block itself is `ai_comment = {label, enabled, model, items, note, status, sent_at, replayed, usage}`, where `usage` is
`{calls, prompt_tokens, completion_tokens, seconds, chunks, failed_chunks, truncated, sent_chars, total_chars}`.

### Limits

| Setting (`config/default.json` → `ai_comment`) | Value |
|---|---|
| `model` | `gpt-4o-mini` |
| `max_chars` (characters sent) | 60,000 |
| `chunk_words` | 400 |
| `request_timeout_s` (per call) | 60 |
| `total_timeout_s` (whole step) | 300 |
| `max_workers` | 8 |
| `max_tokens` per answer (in code) | 1,024 |

### Partial failures

| Situation | Result |
|---|---|
| Some chunks fail (any exception in a call) | `status "done"` with the remaining chunks' items. A warning goes into `errors[]`: "Nhận xét AI: N/M khối không phân tích được (…); kết quả chỉ gồm các khối còn lại." |
| Every chunk fails | `AICommentError` → `status "error"`, `errors[]` entry, note "Lỗi dịch vụ OpenAI (gpt-4o-mini): mọi khối đều lỗi (…)." |
| The 300 s budget runs out | `AICommentError` → `status "error"`, "Nhận xét AI quá thời gian (300 giây); N/M khối chưa phân tích được." |
| Any other exception | `status "error"`, "Lỗi khi tạo nhận xét AI (…)." |

In every case the citation part, score, rubric part and annotated PDF are kept. The EN UI shows these messages in
English through `unified_web.message_en`.

### On the page

The `#ai-comment` section inside the last group (`unified_result.html`, lines 128–148):
- a line saying the document was sent at a given time to the model, or that recorded answers were replayed;
- the disclaimer "AI có thể sai; không dùng để kết luận thay người chấm" / "AI can be wrong…";
- the module note, plus the truncation note if any;
- a numbered list:
  - per item, the sentence, its page and the reason (`reason` in EN, `reason_vi` in VI);
  - expanding it shows the context with the sentence highlighted.

`claim_type` is in the JSON but **not shown** (2F-2 measurement: only 2/17 matched). The sentences are also underlined
in purple on the essay pane and in the annotated PDF.

### Proof that AI comments don't change scores or verdicts

- `ai_comment.run` never receives `citations` or `overview` (it only gets `ctx` and the PDF path).
- `tests/test_ai_comment.py`, case e: `citations[]` and `overview` are byte-identical (`json.dumps(…, sort_keys=True)`)
  with the AI step on and off.
- `tests/test_end_to_end.py`, configuration 2 (rubric + replayed AI): `citations` and `overview` are identical to
  configuration 1 (no rubric, no AI), and S̄ is 65 in both.
- `tests/test_ai_comment.py` cases a–c: with the toggle off, consent missing, or no key, 0 OpenAI calls. Case f: an
  OpenAI error or timeout leaves the rest of the result complete.

---

## Differences from the thesis text

Compared with the M7 and M8 descriptions as mirrored in `docs/PROJECT_SUMMARY.md`. No code was changed for this document.

1. **File paths.** M7/M8 cite `eval/…` files and line numbers. Since the 1.0 release split, the code is under
   `checker/` (`eval/` is only on the archive branch), and the line numbers have moved.
2. **Two LLM calls per criterion (M7).** M7 describes one machine reading. The code calls the model twice per criterion
   (`second_call=True`, separate cache slot) and marks a decision "chưa chắc" when the two disagree.
3. **The keyword rule comes first (M7).** A QĐ 2020 keyword match in the criterion text decides the row kind and groups
   even when the LLM says otherwise; the disagreement only lowers the label to "chưa chắc". M7's pipeline diagram doesn't
   show this rule.
4. **Main-flow interpretations are not saved (M7).** M7 lists the order "reviewer version → saved interpretation →
   machine reading". In the main flow `run_check` is called with `persist=False`: saved interpretations are read, but a
   new machine reading is not stored. The next upload of the same rubric calls the model again; Ollama's disk cache makes
   that fast.
5. **Ollama must be running even when every answer is cached (M7).** The reachability check comes before the cache
   lookup. M7 doesn't mention this.
6. **The LLM-failure message (M7).** M7 says "LLM failure: `status = "llm_error"`", which is right. The message passed on
   to the page is the raw Python dict shown above, not a sentence.
7. **AI item fields (M8).** M8 lists `{sentence, page, claim_type, reason_vi, pdf_boxes, context_before, context_after}`.
   The code also stores `reason`, the English reason used by the EN UI.
8. **Claims dropped before display (M8).** `design_specification` claims are dropped in `to_items` (`queue_2d1.NO_ACTION`).
   M8 doesn't mention it.
9. **OpenAI client settings (M8).** M8 gives the timeouts. The code also sets `max_tokens=1024` and `max_retries=1` per
   call.

Not a difference from the thesis, but worth knowing: in the English UI the rubric section's backend texts stay
Vietnamese (see "Where it is in the JSON and on the page").
