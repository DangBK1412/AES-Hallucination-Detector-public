# 2026-11-13 — English translation, round 2 (3E)

Branch `chore/english` (from `main` / v1.0.0, commit 9b814f5). Round 1 (inventory only) is commit f558ded. This round
applies the owner's decisions on that inventory.

## Round 1 inventory (summary)

Round 1 changed no code. It scanned all 605 tracked files and wrote `docs/changes/ENGLISH_inventory.md`, which was in
Vietnamese and has since been removed (round 3); it is still in the history at f558ded.

- **Method:** every text file was read as UTF-8, counting lines with at least one Vietnamese diacritic. 259/605 files
  had such lines, 11,969 lines in total. Vietnamese file names were searched separately. Each file got one of
  KEEP / TRANSLATE / MIXED / ASK.
- **Result:**

  | Proposal | Files | Lines with diacritics | Content |
  |---|---|---|---|
  | KEEP | 29 | 3,456 | i18n dictionaries, functional data for Vietnamese essays/rubrics, fixtures and demo |
  | TRANSLATE | 22 | 1,134 | docs, change logs, Docker/script/CSS/JS comments, config `_note`s, comments in the 4 product templates |
  | MIXED | 22 | 1,624 | code with both comments (translate) and Vietnamese-matching constants/regexes or byte-locked fixture text (keep) |
  | TRANSLATE, line by line | 150 | 4,703 | mostly comments/docstrings/printed text in `checker/`, root modules and `tests/`, with some test data to keep |
  | ASK | 36 | 1,052 | the 22 Vietnamese-only LAB templates + 14 other files needing a decision |

- **Flagged for decision:**
  - the two Vietnamese internal value sets (compliance pass/fail/severity, rubric stream names);
  - the 22 LAB templates;
  - the byte/hash-locked files (seeded fixture PDFs + font hashes, compliance registry, self-description config, the LLM
    stub keyed by prompt hash);
  - the QĐ 2020 regulation file names;
  - the Vietnamese sample sentence in `static/fonts/README.md`;
  - the root `.md` files;
  - Vietnamese CSS/HTML/JS identifiers.
  The owner's answers are the "Decisions applied" below.
- **Limitation found in round 2:** the count missed diacritic-free Vietnamese (see "Finding" below).

## Decisions applied

1. **Internal Vietnamese value sets kept.** `PASS/FAIL/UNK/NA` and the severity values in
   `checker/compliance_checks_v1.py`, and `STREAM_THESIS/STREAM_COURSE` in `checker/doc_type.py`, are unchanged. Only
   the comments around them were translated. BACKLOG item 5 records that switching to English keys needs its own
   data-migration round.
2. **LAB templates kept.** The 22 Vietnamese-only templates are unchanged. BACKLOG items 6 and 7 record them, with a
   correction to round 1: 7 of them (the `/rubric` flow) are reachable without `CITATION_LAB`, so they are a real
   product gap. The other 16 really are LAB-only.
3. **Docs.**
   - `docs/CAU_HINH.md` → `docs/CONFIGURATION.md` and `docs/TONG_KET_DU_AN.md` → `docs/PROJECT_SUMMARY.md` (both
     `git mv`, then translated). `docs/changes/VIEC_SAU.md` → `BACKLOG.md`, and the two change logs with Vietnamese
     file names were renamed too.
   - Every link to the old names was updated.
   - Of the three root `.md` files, `lecturer_mode_docs.md` is current and was translated. The other two are stale
     relative to v1.0.0 and were **not** translated (see "Proposed deletions").
4. **The two QĐ 2020 regulation files** (file names and content) are unchanged.
5. **`static/fonts/README.md`** is translated, except the Vietnamese sample sentence.
6. **Vietnamese CSS/HTML/JS identifiers** in the main UI are renamed in a separate, final commit. Its old → new table
   is in `docs/changes/2026-11-13_english_identifiers.md`.
7. **The ~150 "translate, line by line" files:**
   - Comments, docstrings, printed/logged text, CLI help and assertion messages were translated.
   - Strings that are matched against, fed into a function, or used as expected test data were kept (list below).
8. **The 36 "ask" files:**
   - Main-UI error text that didn't go through i18n: one message was missing from `unified_web._MESSAGE_EN` (the
     "no text layer" message from `text_layer_status`). It's now mapped by a regex, so the EN UI shows English. All
     other backend messages reaching the main UI were already mapped.
   - Everything else followed rules 1–7.

## How the translation was checked

- **Every Python file still parses** (191 files, `ast.parse`).
- **AST comparison against HEAD** for every changed `.py` file, with docstrings blanked out:
  - Only one file differs in structure: `unified_web.py`, from the new `_MESSAGE_EN_RE` entry (decision 8).
  - Every other difference is a changed string constant. All of them were reviewed: log/print/help/assertion text, plus
    the run_pipeline_3 score-band labels, which nothing reads.
- **Cross-check of removed Vietnamese strings:**
  - Any Vietnamese string removed from a file that still appears elsewhere in `tests/`, `templates/`, `static/` or the
    JSON data was inspected one by one.
  - Two real problems were found and reverted:
    - the `OSError("giả lập lỗi ghi nhật ký")` text in `tests/test_rubric_web.py`, which the test looks for in the page;
    - the `TOLERANCE_POLICY` text in `compliance_checks_v1.py`, which mirrors the byte-locked registry's
      `tolerance_policy` block.
- **Byte-locked files unchanged** (`git status` shows nothing):
  - `tests/fixtures/seeded/*.pdf`, `tests/fixtures/font_sha256.json`, `checker/compliance_registry_2026-09-23.json`;
  - `pipeline5/self_description_config.json`, `checker/content_concepts.json`;
  - `tests/test_rubric_web_llm_stub.json`, `tests/seeded_fixture_results_2026-09-24.json`.
- **LLM prompts unchanged**, because cached/stubbed responses are keyed on the exact prompt text:
  - `checker/rubric_llm_extract.py`, `rubric_criterion_rewrite.py`, `rubric_stream_detect.py`, `content_evidence.py`
    (`CONCEPT_PROMPT`);
  - the step02/03 and `pipeline5/prompts.py` prompts were already English.

- **Full local test suite** (`tests/run_all.py`, conda env `citation-checker`, Python 3.11): **87/87 files pass.**
  - On the first full run, 9 files failed with out-of-memory crashes in the `pdf_to_markdown` subprocess
    (ONNXRuntime / "OpenBLAS memory allocation failed"). Another process was holding ~8 GB, leaving ~1 GB free.
  - The runner stopped after `test_user_mode`'s process crashed, so the last 10 files didn't run.
  - Rerun individually, the 9 failed files and the 10 that didn't run all pass.
  - `test_verifier.py` still makes 35 blocked connection attempts: known, BACKLOG item 1.
- **What the suite covers for this round's checks:**
  - `config_hash` c90492ca9d4a96d3: `tests/test_thesis_constants.py`.
  - The demo, S̄ 65 with all 10 statuses, VI and EN: `tests/test_end_to_end.py`, `tests/test_scholar_venue_author.py`.
  - The VI/EN UI: `tests/test_ui_i18n.py`, `tests/test_ui_playwright.py`.
  - Essays with a Vietnamese reference heading: `tests/test_step01_reference_subsection.py`,
    `tests/test_citation_extractor.py`, `tests/test_citation_inbody_check.py`.
- **Not run:** `docker build --target test .`. The Docker daemon wasn't running on this machine.

## Vietnamese kept on purpose (rule 7 and decisions 1–2)

- `checker/config.py`: ConfigError messages (asserted in `tests/test_config.py`) and the "có"/"không" in `summary()`
  (asserted).
- `checker/ai_comment.py`, `checker/check_claims.py`: labels, disclaimer and reason texts. These are keys of
  `unified_web._MESSAGE_EN`, and some are asserted.
- `checker/doc_type_detect.py`: result values and notes (asserted).
- `checker/compliance_checks_v1.py`:
  - the enums (decision 1);
  - every finding message, evidence and field label (compliance engine output);
  - "rubric không hợp lệ" (asserted);
  - the `TOLERANCE_POLICY` text (mirrors the byte-locked registry).
- `checker/content_evidence.py`: result enums, reasons, `CONCEPT_PROMPT`.
- `checker/rubric_interpret.py`: exception messages and step labels shown on the LAB `/check` page, plus the "BỎ QUA N
  liên kết" note (asserted).
- `checker/label_store.py`: validation messages (LAB labelling page).
- `checker/formula_scan.py`: the "[công thức dạng ảnh …]" placeholder (asserted).
- `rubric_web.py`: the `/rubric` page messages (same status as its templates, decision 2) and the `_roundtrip_diffs`
  messages (asserted).
- `pipeline5/lecturer_summary.py`: the Vietnamese branch of the bilingual CLI printer.
- `checker/lookup_replay.py`: the dummy SerpApi key value used during replay.
- `tests/check_staged_private.py`: output lines asserted by `tests/test_check_staged_private.py`.
- Tests: Vietnamese inside assert expressions, sample citations/essay text and fixture content. Fixture builders keep
  every string that ends up inside a PDF.
- Data: `static/i18n/vi.json`, `checker/rubrics/*.json`, the registry/keyword/config JSON files, and recorded LLM
  responses.
- Vietnamese terms quoted inside English text (section names like «Tài liệu tham khảo», status values like
  "không kiểm được"), so the reader can match them to the UI and the data.

## Finding: diacritic-free Vietnamese

Round 1's inventory counted Vietnamese by diacritics. A large share of the code's comments and messages are written
in Vietnamese **without diacritics** (`khong duoc`, `Lan gop y thu 14`, `cat bot con N tu`…), which that count missed.
This round looked for those with keyword-based scans, both in comments and in string literals (including multi-line
f-strings). Remaining hits are reviewed false positives such as variable names, identifiers and sample data.

## Deleted (round 3, owner's decision)

- `pipeline_docs.md` and `citation_quality_score_summary.md` (repo root) described the pre-1.0 pipeline and were not
  translated. Both are on `archive/thesis-2026-11-10`, byte-identical to the deleted copies, so they were removed from
  this branch.
- `docs/changes/ENGLISH_inventory.md` (round 1, Vietnamese): replaced by the summary above.

## Open question

- The 3E brief mentions `docs/DAU_RA_LLM_RUBRIC.md` (→ `LLM_RUBRIC_OUTPUT.md`). No such file exists on any branch or
  in the git history, so nothing was renamed.
