# Project summary by module — citation_checker

> Topic: *Automated Essay Grading and Source Hallucination Detection via Neuro-Symbolic Logic Checkers*.
> This document describes the **working tree at the time it was written**, on branch `feature/aes-criterion-scoring`,
> including part 3B-7b (`verifier.py`: document type, required sources) **not yet committed** at that point. Every
> `file:line` reference points into that working tree. Examples are taken only from the self-authored demo essay
> `eval/fixtures/demo_essay.pdf`.
>
> **Historical snapshot, kept as written.** This document describes an earlier state of the codebase (the `eval/`
> package layout, pre-1.0.0 commit hashes, and the old route list). After the `release/1.0` split, product code
> moved from `eval/` to `checker/`, several modules and routes changed, and some of the limitations noted below have
> since been fixed. It is translated here as-is, without updating it to match v1.0.0 — treat every file:line
> reference and commit hash below as "true at the time this was written," not as current fact. See
> `docs/changes/` for what changed since.

## 0. Summary

- **The problem:** check an academic essay (PDF) for whether the sources in its reference list are real, whether
  they're miscited, and flag fabricated sources.
- **Input:**
  - a PDF with a text layer;
  - an optional rubric (PDF / XLSX / DOCX);
  - two toggles: "Online source lookup" (on by default) and "Use an external AI service" (off by default, needs
    consent).
- **Output:**
  - a result page;
  - a unified JSON (`eval/unified_schema.py:56`);
  - an annotated PDF. Both self-delete after 24 hours.
- **The only score is the citation score S̄**: the average of each entry's S(r) (`citation_inbody_check.py:59`),
  alongside the in-body citation rate.
- **Each source's status is decided by deterministic rules** (`verifier.py:946`): title match, author/year, DOI,
  link, abstract content. The LLM **only assists**:
  - local Ollama: reading the rubric;
  - OpenAI: commenting on sentences that may be missing a source, only with user consent.

  The LLM never changes a score or a status.

## 1. Full pipeline diagram

```mermaid
flowchart TD
  A["Upload PDF + optional rubric + 2 toggles"] --> B{"Has a text layer?"}
  B -->|no| X["Stop early, record the reason"]
  B -->|yes| C["Extract the PDF to Markdown and sections"]
  C --> D["Split out the reference list"]
  D --> E{"Lookup on?"}
  E -->|off| F["Every entry: Unverifiable"]
  E -->|on| G["Look up sources: only bibliographic info, to Crossref, arXiv, Scholar"]
  F --> H["Score S(r) and the average S"]
  G --> H
  H --> I{"Has a rubric?"}
  I -->|yes| J["Check content against the rubric, local Ollama"]
  I -->|no| K{"AI on and consented?"}
  J --> K
  K -->|yes| L["AI comments: full text to OpenAI"]
  K -->|no| M["Skip AI, record the reason"]
  L --> N["Annotate the PDF"]
  M --> N
  N --> O["Result page + JSON + annotated PDF"]
  O --> P["Self-deletes after 24 hours, or the Delete button"]
```

Each step runs inside its own error-catching block (`eval/unified_run.py:118`, the `fail` function). A step that
fails records `errors[{step, message}]`; later steps still run. **The whole job only stops** when the submission
itself can't be read (`eval/unified_run.py:129`, `:133`, `:141`).

| Step (`run.seconds`) | Module | Input | Output | Runs offline? | On failure |
|---|---|---|---|---|---|
| `text_layer` | M2 — `eval/run_context.py:33` | PDF | `{ok, message}` | yes | stops the job, specific reason (`eval/unified_run.py:124`) |
| `extract` | M2 — `eval/run_context.py:41`, `:55` | PDF | Markdown, section list | yes | stops the job (`eval/unified_run.py:136`) |
| `references` | M3 — `eval/one_step_check.py:91` | sections | reference-entry list | yes | `errors[references]`, 0 entries (`eval/unified_run.py:146`) |
| `verify` | M4 + M5 — `eval/one_step_check.py:139` | entry list | per-entry status | yes (lookup off → "Unverifiable") | one entry fails → that entry "Unverifiable" (`eval/one_step_check.py:106`) |
| `score` | M6 — `eval/unified_run.py:175` | lookup result | `overview`, `citations[]` | yes | `errors[score]` |
| `content` | M7 — `eval/unified_run.py:191` | rubric, context | `content` block | yes (local Ollama) | `content.status = "error"`, the citation part is kept (`eval/unified_run.py:256`) |
| `ai_comment` | M8 — `eval/unified_run.py:211` | content entries | `ai_comment` block | replay mode only | `errors[ai_comment]`, the rest is kept |
| `annotate` | M9 — `eval/unified_run.py:233` | PDF, citations, AI sentences | annotated PDF, `pdf_boxes` | yes | the annotated copy is lost, the score is kept |

## 2. Module list

| # | Module | Role | Main file | Depends on |
|---|---|---|---|---|
| M1 | Intake & run context | web route, job, process, one-time-extraction context | `unified_web.py`, `eval/run_context.py`, `eval/unified_run.py` | M2–M10 |
| M2 | PDF extraction | text layer, PDF → Markdown, the PyMuPDF lock | `pdf_to_md.py`, `pymupdf_lock.py`, `eval/compliance_checks_v1.py` | — |
| M3 | Citation & reference-list parsing | entry splitting, conversion-repair, in-body citation sentences | `citation_extractor.py`, `citation_inbody_check.py` | M2 |
| M4 | Source verification | lookup, matching, caching, circuit breaker | `verifier.py`, `text_similarity.py` | M3 |
| M5 | Status rules | the 6 statuses and the order rules apply in | `verifier.py` (`verify_citation`) | M4 |
| M6 | Citation scoring | S(r), S̄, in-body rate | `quality_score.py`, `quality_score_config.json`, `citation_inbody_check.py` | M5 |
| M7 | Rubric understanding & content check | rubric → criteria, QĐ 2020, content evidence | `eval/rubric_interpret.py`, `eval/one_step_check.py`, `eval/content_evidence.py`, `eval/ollama_local.py` | M2, M6 |
| M8 | AI comments | sentences possibly missing a source, via OpenAI | `eval/ai_comment.py`, `eval/check_claims.py`, `pipeline5/` | M2 |
| M9 | PDF annotation | highlights a copy of the submission | `eval/pdf_annotate.py`, `pdf_highlight.py` | M5, M8 |
| M10 | Results & storage | unified JSON, downloads, self-deletion | `eval/unified_schema.py`, `unified_web.py` | M1–M9 |
| M11 | Privacy & safety | outbound data, logging, pre-commit checks | `eval/check_staged_private.py`, `.gitignore`, `eval/ai_comment.py`, `app.py` | all |
| M12 | Test & measurement infrastructure | network blocking, replay, fixtures, gating, change log | `eval/net_guard.py`, `eval/lookup_replay.py`, `eval/fixtures/`, `eval/changes/` | all |

The modules hold to exactly the 12 suggested items. M5 is kept separate from M4 even though both live inside
`verify_citation`: M4 *gathers evidence*, M5 *draws the conclusion*.

## 3. Module details

### M1. Intake & run context

**Purpose.** Receive the file, create a job, run the unified flow on a background thread, let the waiting page poll
progress. Each PDF representation is computed only once per run.

**Main files and functions**
- Routes (`unified_web.py:262` `register`):

  | Route | Function |
  |---|---|
  | `GET /` | upload page |
  | `POST /run` | `unified_web.py:271` |
  | `GET /r/<job>` | waiting or result page, `unified_web.py:335` |
  | `GET /r/<job>/status` | `unified_web.py:300` |
  | `GET /r/<job>.json` | `unified_web.py:307` |
  | `GET /r/<job>.pdf` | `unified_web.py:314` |
  | `POST /r/<job>/delete` | `unified_web.py:322` |

- Running the job: `unified_web.py:135` `_run_job`, under the run lock shared with `/check`.
- Progress: `unified_web.py:106` `_on_progress` writes `state.json`. The steps shown are
  `unified_web.py:44` `UI_STEPS`.
- Unified flow: `eval/unified_run.py:72` `run_unified`; step names in `eval/unified_run.py:35` `STEPS`.
- Context: `eval/run_context.py:19` `RunContext`, memoized via `memo` (`eval/run_context.py:25`).
- The reference list is held in `ctx`, so `/check` and the unified flow share a single verification pass
  (`eval/one_step_check.py:139`).

**Input / output**
- **In:** a form with `pdf`, `rubric`, `online_lookup`, `external_ai`, `ai_consent`.
- **Out:** a folder `<uploads>/unified/<job>/` containing `state.json`, `result.json`, `bai_nop_danh_dau.pdf`
  (`unified_web.py:37`).

**Pipeline**

```mermaid
flowchart LR
  A["POST /run"] --> B["Create the job, save the uploaded file"]
  B --> C["Background thread _run_job"]
  C --> D["run_unified with RunContext"]
  D --> E["progress writes state.json"]
  E --> F["Waiting page polls /status"]
  D --> G["Writes result.json"]
  G --> H["Deletes the uploaded file"]
  H --> I["Result page"]
```

**Rules and configuration**

| Item | Value | Where |
|---|---|---|
| consent to send to AI | only when the form has **both** `external_ai` and `ai_consent` | `unified_web.py:292`–`:293` |
| lookup replay | environment variable `CITATION_REPLAY` | `unified_web.py:144` |
| deleting the uploaded file | always deleted once the job finishes (success or failure) | `unified_web.py:169` |
| user mode / LAB mode | `CITATION_LAB=1` is what opens the legacy routes | `app.py:76`, `app.py:73`, `app.py:94` |

**Errors.** An unexpected exception in the job: `state.status = "error"`, with "Check failed: <type>: <reason>"
(`unified_web.py:135`).

**Main tests.** `eval/test_unified_web.py`, `eval/test_unified_run.py`, `eval/test_run_context.py`,
`eval/test_end_to_end.py`, `test_user_mode.py`.

**Known limitation.** Only one job runs at a time, since a job holds the shared run lock (`unified_web.py:135`). This
is deliberate, because MuPDF isn't thread-safe (`pymupdf_lock.py:13`).

### M2. PDF extraction

**Purpose.** Determine whether the submission has a text layer, then convert the PDF to Markdown and split it into
sections.

**Main files and functions**
- `eval/compliance_checks_v1.py:2133` `text_layer_status`.
- `pdf_to_md.py:14` `pdf_to_markdown` runs **in a subprocess**: `import pymupdf4llm` changes PyMuPDF's process-wide
  state. It then inserts placeholders for image-form formulas, under `pymupdf_session`.
- `pymupdf_lock.py:13` `PYMUPDF_LOCK` is the single lock for every MuPDF access from the web layer;
  `pymupdf_lock.py:20` `pymupdf_session` sets the quad-corrections flag.
- `eval/run_context.py:41` `md_text`: the temporary Markdown file is deleted right after it's read.
- `eval/run_context.py:55` `sections`: `parse_sections` plus `attach_full_text`.
- `eval/run_context.py:63` `pdf_text`: the fitz text layer, keeps a trailing "-" at line ends, used by M3.

**Input / output.** PDF → `{ok, pages, pages_with_text, chars, message}`, Markdown (a string), a section list
(`title`, `level`, `section_type`, `text`, `full_text`).

**Pipeline**

```mermaid
flowchart LR
  A["PDF"] --> B["text_layer_status under PYMUPDF_LOCK"]
  B -->|has enough text| C["pdf_to_markdown in a subprocess"]
  B -->|too little text| X["Stop, report it as a scan"]
  C --> D["Temporary Markdown, read then deleted"]
  D --> E["parse_sections + attach_full_text"]
  A --> F["fitz text layer pdf_text"]
```

**Rules and configuration**

| Threshold | Value | Where |
|---|---|---|
| minimum characters for a page to count as having text | 50 | `eval/compliance_checks_v1.py:2129` |
| minimum fraction of pages with text | 0.5 | `eval/compliance_checks_v1.py:2130` |
| subprocess time limit | 1800 s | `pdf_to_md.py:14` |

**Errors.**
- Not a PDF, or a corrupted PDF: "Could not open the submission file…".
- No text layer: the message from `text_layer_status`.

Both stop the job (`eval/unified_run.py:124`–`:133`).

**Main tests.** `test_pymupdf_concurrency.py`, `test_pymupdf_state.py`, `eval/test_step_isolation.py` (case c),
`eval/test_formula_scan.py`.

**Limitation.** No OCR. A scanned document is rejected rather than read (`eval/compliance_checks_v1.py:2133`).

### M3. Citation & reference-list parsing

**Purpose.** Turn the reference list into entries `{raw, title, year, doi, url, …}`, and find each entry's citing
sentence in the body text.

**Main files and functions**
- Entry points:
  - `citation_extractor.py:1346` `parse_references_from_sections` (uses the already-classified `references`
    section);
  - `citation_extractor.py:1290` `parse_references` (whole document text).

  The citation branch runs in **repair mode** (`repair=True`, the ContextVar `_REPAIR` in
  `citation_extractor.py:997`, `_repair_mode` at `:1001`). `/compliance` uses the default `repair=False` to preserve
  the byte gate.
- Splitting strategy (`citation_extractor.py:1235` `_parse_section`):
  - tries IEEE first (`citation_extractor.py:787`);
  - then compares candidates by paragraph (`citation_extractor.py:858`), APA (`citation_extractor.py:842`), by line
    (`citation_extractor.py:1191`), by year (`citation_extractor.py:1148`);
  - in repair mode, picks whichever strategy yields the most entries with an entry-start marker.
- Entry-start markers (`citation_extractor.py:1084` `_starts_new_entry`):
  - a number `[n]` / `n.`;
  - an APA author pattern (`citation_extractor.py:295`);
  - a capitalized (`citation_extractor.py:1065`) or lowercase (`citation_extractor.py:1072`) organization author;
  - a legal-document reference number;
  - "Full Name (Year)".

  A bare bullet point **alone** is not treated as an entry-start marker.
- Joining entries broken across a page: `citation_extractor.py:940` `_join_orphan_paragraphs`
  (`_CONTINUATION_START` at `:935`).
- Splitting two glued entries: `citation_extractor.py:911` `_split_glued_apa`.
- Repairing a DOI/URL that lost a trailing "-": `citation_extractor.py:761` `repair_link_hyphens`, using the fitz
  text layer.
- A "n.d." year, a title following "(Year|n.d.).": `citation_extractor.py:722` `_extract_common_fields_repair`.
- arXiv IDs: `citation_extractor.py:440` `extract_arxiv_id`.
- The in-body citing sentence: `citation_extractor.py:1537` `find_context_sentence` takes the first marker occurrence
  in the body text; if there is none, `None` — **never** substituted with the title.
- The "cited" flag: `citation_inbody_check.py:48` `annotate_in_body` / `:22` `in_body_citation_flags`.
- Document type (book, chapter, article, conference paper) is not decided here — it's inferred in M4
  (`verifier.py:700`).

**Input / output.** The section list → `list[dict]`. Keys that flow into the JSON: `raw`, `title`, `year`, `doi`,
`url`, `context_sentence`, `in_body` (`eval/unified_run.py:51`).

**Pipeline**

```mermaid
flowchart LR
  A["references section"] --> B["Strip running headers, page numbers"]
  B --> C["Try IEEE, paragraph, APA, line, year"]
  C --> D["Pick the strategy with the most entry-start markers"]
  D --> E["Join orphan paragraphs, split glued entries"]
  E --> F["Extract fields: year, n.d., title, DOI"]
  F --> G["Repair DOI and URL using the fitz text layer"]
  G --> H["Find the citing sentence in the body text"]
```

**Rules.** No reference-list section: 0 entries with a reason, **never** scans the whole document text in repair
mode (`citation_extractor.py:1290`; reason in `eval/one_step_check.py:133`).

**Main tests.** `eval/test_reflist_repair.py`, `eval/test_reference_parsing.py`, `eval/test_reflist_style.py`,
`test_citation_extractor.py`, `test_context_sentence.py`, `test_citation_inbody_check.py`,
`eval/test_step_isolation.py` (lowercase organization).

**Limitations.**
- A lowercase organization name with an internal period ("web.dev. (2020).") isn't yet recognized
  (`eval/changes/2026-10-22_lowercase_org_entry.md`).
- Multi-line citing sentences or an "et al." form used to be missed; partially fixed in 3B-4b
  (`eval/changes/2026-10-22_context_sentence_et_al.md`).

### M4. Source verification

**Purpose.** For each entry, gather candidates from Crossref, arXiv, Google Scholar (plus direct DOI/arXiv-ID
lookup), then compare title, author/year, and content.

**Main files and functions**
- `verifier.py:946` `verify_citation`; the loop is in `eval/one_step_check.py:139` `citation_results`.
- Lookup by ID:
  - `verifier.py:551` `lookup_crossref_doi`;
  - `verifier.py:573` `lookup_arxiv_id`.
- Search by title:
  - `verifier.py:770` `search_crossref`;
  - `verifier.py:800` `search_arxiv`;
  - `verifier.py:822` `search_google_scholar` (only when `SERPAPI_KEY` is set, `verifier.py:282`).
- Source failures: `verifier.py:116` `LookupUnavailable`; called through `_safe` (`verifier.py:1012`).
- Title comparison: `text_similarity.py:213` `fuzzy_match_title`. `token_sort_ratio` decides a "match";
  `partial_ratio` only widens the reported score when the cited title is shorter, or the main title is identical
  (`_LENGTH_RATIO_GATE`, `text_similarity.py:211`).
- Author/year:
  - `verifier.py:599` `compare_author_year`;
  - picking a candidate by both author and year: `verifier.py:633` `_pick_by_author_year` (drops candidates with no
    author from the comparison);
  - relaxation for multi-edition books: `verifier.py:746` `_edition_relax`.
- Semantic comparison **per abstract sentence**, taking the maximum: `text_similarity.py:258` `semantic_match`.
- Link checking, three states (`verifier.py:346` `check_link_alive`, `:372` `_check_link_alive`):
  - **dead:** 404, 410 (`verifier.py:342`), or a connection error after one retry;
  - **unverifiable:** bot-blocking codes / 5xx, timeout;
  - a DOI that already has a Crossref record is treated as existing (`verifier.py:1031`).
- Per-job circuit breaker: `verifier.py:140` `LookupHealth`, `verifier.py:172` `lookup_health_scope`. Once every
  search source is down, the remaining entries are immediately recorded as "Unverifiable"
  (`eval/one_step_check.py:162`, `:117`).
- Mongo cache: `verifier.py:211` `_cached_search`, `verifier.py:198` `_cache_doc_usable`, collection
  `verifier.py:72`.
- Replay: `eval/lookup_replay.py:12` `replay`.

**Input / output.**
- **In:** one entry (from M3) and a `TextSimilarityChecker`.
- **Out:** a dict with `status`, `explanation`, `best_match`, `similarity`, `semantic_score`, `link_ok`,
  `author_year_match`, `lookup_failed`, `doc_types`. In the JSON these are the keys `status`, `reason`,
  `best_match`, `author_year_match` (`eval/unified_run.py:51`).

**Pipeline**

```mermaid
flowchart TD
  A["Reference entry"] --> B{"Has a title and lookup is on?"}
  B -->|no| U["Unverifiable"]
  B -->|yes| C["Look up the DOI via Crossref works"]
  C --> D["Look up the arXiv ID"]
  D --> E["Search Crossref, arXiv, Scholar"]
  E --> F["Circuit breaker: a source fails 3 times in a row"]
  F --> G["Compare titles with token_sort"]
  G --> H["Pick a candidate by author and year"]
  H --> I["Compare each abstract sentence semantically"]
  I --> J["Check the DOI or URL link"]
  J --> K["To M5: decide the status"]
```

**Rules and configuration**

| Parameter | Value | Where |
|---|---|---|
| title-match threshold (`token_sort_ratio`) | 85 | `text_similarity.py:128` |
| "needs verification" threshold (relaxed score) | 60 | `text_similarity.py:130` |
| semantic threshold | 0.55 | `text_similarity.py:129` |
| author-surname match (rapidfuzz ratio) | ≥ 90 | `verifier.py:595` |
| year tolerance | ± 1 | `verifier.py:596` |
| consecutive failures before cutting off a source | 3 | `verifier.py:129` |
| timeout per request | 8 s | `verifier.py:51` |
| retry count | 3 | `verifier.py:295` |
| Crossref spacing | 1/3 s (with a real email), otherwise 1 s | `verifier.py:291` |
| arXiv / SerpApi spacing | 3 s / 1 s | `verifier.py:292`, `:293` |
| cached empty-result expiry | 30 days | `verifier.py:195` |
| cache key version | `crossref@v2`, `arxiv@v2` | `verifier.py:112`, `:113` |

**Errors.**
- A source failure raises `LookupUnavailable` and is **not** written to the cache. Candidates from that source are
  treated as absent, so a "not found" verdict is never reached if that source is required (see M5).
- An unexpected exception on one entry: that entry becomes "Unverifiable" (`eval/one_step_check.py:106`).

**Main tests.** `eval/test_verify_author_year.py`, `eval/test_verify_3b4b.py`, `eval/test_verify_3b4c.py`,
`eval/test_verify_3b7b.py`, `eval/test_lookup_breaker.py`, `eval/test_cache_audit.py`, `test_verifier.py`,
`test_text_similarity.py`, `test_citation_mongo_cache.py`.

**Limitations.**
- The old Mongo cache holds candidates missing author/year (`eval/changes/2026-10-22_cache_key_version.md`).
- Taking the max over abstract sentences is easier to "pass" than comparing the whole block
  (`eval/changes/2026-10-22_semantic_per_sentence.md`).
- A successful cache read also resets the circuit-breaker counter
  (`eval/changes/2026-10-23_lookup_circuit_breaker.md`).

### M5. Status rules

**Purpose.** From M4's evidence, conclude one of 6 statuses.

| Status | Vietnamese UI label (`unified_web.py:56`) | Condition (in application order) | Where |
|---|---|---|---|
| UNVERIFIABLE | Không kiểm được | no title; **or** lookup is off; **or** a **required** source failed with no candidate / no title match | `verifier.py:985`, `:1040`, `:1116`, `:1165` |
| HALLUCINATED (C.2) | Bịa | the DOI resolves, but the record's title match is < 60 (the DOI belongs to another work) | `verifier.py:1080` |
| NOT_FOUND (C.1) | Không tìm thấy | no candidate at all; **or** the best candidate is < 60 | `verifier.py:1123`, `:1187` |
| NEEDS_VERIFICATION | Cần xác minh | title match 60–85 (relaxed score); **or** both author and year are wrong but the **document type differs** | `verifier.py:1173`, `:1273` |
| SUSPICIOUS | Nghi vấn | title match ≥ 85 but: semantic < 0.55 (not applied to Scholar snippets); **or** the link is dead; **or** exactly **one** of author/year is off | `verifier.py:1246`, `:1264`, `:1285` |
| HALLUCINATED (C.3) | Bịa | title match ≥ 85, **both** author and year wrong, document type compatible or unknown | `verifier.py:1280` |
| VERIFIED | Đã xác minh | title match ≥ 85, none of the above conditions triggered | `verifier.py:1202` |

**Pipeline**

```mermaid
flowchart TD
  A["Evidence from M4"] --> B{"Is the DOI for a different work?"}
  B -->|yes| H1["Hallucinated C.2"]
  B -->|no| C{"Any candidate?"}
  C -->|no, a required source failed| U["Unverifiable"]
  C -->|no| N1["Not found"]
  C -->|yes| D{"Title match 85 or above?"}
  D -->|60 to 85| V1["Needs verification"]
  D -->|below 60| N1
  D -->|yes| E{"Both author and year wrong?"}
  E -->|yes, different type| V1
  E -->|yes, same type| H2["Hallucinated C.3"]
  E -->|one is off| S["Suspicious"]
  E -->|no| F{"Low semantic score or dead link?"}
  F -->|yes| S
  F -->|no| OK["Verified"]
```

**Exceptions**

| Exception | Rule | Where |
|---|---|---|
| multi-edition books | author matches, year off, and the entry shows edition markers or the candidate is a book → the year mismatch doesn't count | `verifier.py:746`, `:661`, `:663` |
| subtitles | `partial_ratio` only widens the score when the cited title is shorter, or the main title is identical | `text_similarity.py:213` |
| different document type | the cited entry's type is inferred (`verifier.py:700`), the record's type too (`:715`, table at `:682`); compatibility per `verifier.py:690` / `:724` | `verifier.py:1273` |
| bot-blocking HTTP codes | only 404 / 410 / a connection error counts as a dead link; everything else is "unverifiable" and never lowers the status | `verifier.py:342`, `:372` |
| required sources | with `SERPAPI_KEY` set: CrossRef + Scholar; without: CrossRef + arXiv; an entry with an arXiv ID/text: arXiv is added | `verifier.py:733` |

Document-type compatibility table (`verifier.py:690`):

| Cited entry | Compatible record types |
|---|---|
| book | book |
| book chapter | book chapter, book |
| journal article | article, conference paper, preprint |
| conference paper | conference paper, article, preprint, book chapter |
| unknown (on either side) | any type |

**Errors.** See M4. Every branch returns a status; none raises an error.

**Main tests.** `eval/test_verify_author_year.py` (a–m), `eval/test_verify_3b4b.py`, `eval/test_verify_3b4c.py`,
`eval/test_verify_3b7b.py` (a–h), `test_sc1_threshold.py`.

**Limitations.**
- A preprint that only exists on arXiv, cited without its ID, can end up "Not found" when arXiv fails
  (`eval/changes/2026-10-24_not_found_required_sources.md`).
- Type inference from text patterns: an unfamiliar entry is "unknown"
  (`eval/changes/2026-10-24_doc_type_compat.md`).
- A fabricated title of the form "<real title>: <fabricated subtitle>" still gets the relaxed match
  (`eval/changes/2026-10-22_partial_ratio_narrow.md`).

### M6. Citation scoring

**Purpose.** Each entry gets a score S(r) from 0 to 100. The reference list gets S̄ and the in-body citation rate.

**Main files and functions**
- `quality_score.py:241` `compute_quality_score`.
- Configuration: `quality_score.py:212` `load_config`, reads `quality_score_config.json`.
- Existence score by status: `quality_score.py:73`.
- Reference-list aggregation: `citation_inbody_check.py:59` `reference_list_summary`.
- The warning line shown when lookup is off: `unified_web.py:67` `OFFLINE_NOTE`.

**Input / output.** Entries and the M5 result → `{"score", "breakdown": {criterion: {value, enabled, weight}}}`.
Reference list → `overview.citation_score`, `overview.in_body_rate`.

**Pipeline**

```mermaid
flowchart LR
  A["Status + entry"] --> B["existence by status"]
  A --> C["completeness: 4 fields"]
  A --> D["format: IEEE or APA"]
  A --> E["semantic: c(r) from M4"]
  B --> F["Weighted sum, divided by the sum of enabled weights"]
  C --> F
  D --> F
  E --> F
  F --> G{"Hallucinated?"}
  G -->|yes| H["Cap at 10"]
  G -->|no| I["S(r)"]
  H --> J["Average S + in-body rate"]
  I --> J
```

**Rules and configuration**

| Criterion | Weight | Where |
|---|---|---|
| existence | 0.35 | `quality_score_config.json` |
| completeness | 0.20 | `quality_score_config.json` |
| format | 0.15 | `quality_score_config.json` |
| semantic | 0.30 | `quality_score_config.json` |

| Status | existence | Where |
|---|---|---|
| VERIFIED | 1.0 | `quality_score.py:73` |
| NEEDS_VERIFICATION | 0.6 | `quality_score.py:73` |
| SUSPICIOUS | 0.3 | `quality_score.py:73` |
| NOT_FOUND | 0.3 (overridden in `quality_score_config.json`, key `existence_scores`) | `quality_score.py:73` |
| HALLUCINATED | 0.0 | `quality_score.py:73` |
| UNVERIFIABLE | not counted (None, dropped from the formula) | `quality_score.py:73` |

- **Formula:** `S(r) = round(Σ wᵢ·vᵢ / Σ wᵢ × 100)`, only over criteria with a value (`quality_score.py:241`).
- **Cap of 10:** applies **only** to HALLUCINATED (`quality_score.py:299`).
- **S̄:** the average of S(r), dropping None, rounded; the in-body rate is kept to 3 decimal places
  (`citation_inbody_check.py:59`).

**Errors.** If the `score` step fails: `errors[score]`, an empty `overview` (`eval/unified_run.py:175`).

**Main tests.** `test_quality_score.py`, `test_score_ui.py`, `test_z3_citation_count.py`.

**Limitation.** With lookup off, existence can't be computed, so S̄ only reflects completeness and format. The page
shows the `OFFLINE_NOTE` line (`unified_web.py:67`).

### M7. Rubric understanding & content checking

**Purpose.** When a rubric is supplied: interpret it into criterion rows, run the linked QĐ 2020 format checks, and
find evidence passages for content questions. **Does not score anything**: the content part is marked "not
verified".

**Main files and functions**
- `eval/one_step_check.py:262` `run_check`.
- `eval/rubric_interpret.py:595` `get_or_build`, in order: a reviewer-edited version → a saved interpretation → the
  machine's own reading.
- `eval/rubric_interpret.py:310` `machine_interpretation`.
- Row-type constants: `eval/rubric_interpret.py:41` / `:42`.
- The QĐ 2020 rubric: `eval/rubric_interpret.py:39`.
- QĐ 2020 checks: `eval/one_step_check.py:78` `qd2020_findings` calls `eval/compliance_checks_v1.py:2151` `run_all`
  on the matching sub-rubric.
- Content evidence:
  - `eval/content_evidence.py:205` `build_doc_index`;
  - `eval/content_evidence.py:326` `evaluate_question`;
  - `eval/content_evidence.py:143` `build_spec`.
- LLM: `eval/ollama_local.py:89` `call`, model `eval/ollama_local.py:26` = `qwen3:4b-instruct`, cache
  `eval/ollama_local.py:32`. Used only to **interpret the rubric** (the rubric text and its questions); no call ever
  contains the submission's own text.
- Merging per-row results: `eval/one_step_check.py:258` `evaluate_all`.

**Input / output.** The rubric file and a `RunContext` → a `content` block:
`{rubric_used, status, header, how, message, qd2020_groups, qd2020_findings, rows[]}` (`eval/unified_run.py:63`).

**Pipeline**

```mermaid
flowchart LR
  A["Rubric file"] --> B["get_or_build: reviewer, saved, machine"]
  B --> C["Criterion rows"]
  C --> D["Linked QĐ 2020 groups"]
  C --> E["Citation-score row"]
  C --> F["Content questions"]
  D --> G["run_all on the sub-rubric"]
  E --> H["Reuses the M6 result"]
  F --> I["Find evidence passages, not verified"]
  G --> J["content.rows"]
  H --> J
  I --> J
```

**Rules and configuration**

| Item | Value | Where |
|---|---|---|
| LLM model | `qwen3:4b-instruct`, temperature 0, fixed seed | `eval/ollama_local.py:26`, `:89` |
| content-question outcomes | "evidence found" / "not found" / "unverifiable" | `eval/content_evidence.py:40` |
| index passage length | 80 words | `eval/content_evidence.py:46` |

**Errors.**
- A rubric that can't be used (e.g. a scanned one): `content.status = "error"` with `rubric_interpret`'s reason; the
  citation part is kept (`eval/unified_run.py:256`).
- LLM failure: `status = "llm_error"`.

**Main tests.** `eval/test_rubric_interpret.py`, `eval/test_content_evidence.py`, `eval/test_run_all_rubric.py`,
`eval/test_rubric_loader.py`, `eval/test_seeded_fixtures.py`, `test_rubric_web.py`, `eval/test_step_isolation.py`
(case a).

**Limitation.** The content part only finds passages that may be relevant — it **never** concludes pass/fail
(`eval/content_evidence.py:326`).

### M8. AI comments

**Purpose.** Suggest claim sentences that may be missing a source, only when the user turns it on and consents.
Never changes `citations` or `overview`.

**Main files and functions**
- `eval/ai_comment.py:123` `run`, checks in order:
  1. missing consent (`eval/ai_comment.py:127`);
  2. replay (`eval/ai_comment.py:129`);
  3. missing key (`eval/ai_comment.py:131`).
- Length limiting: `eval/ai_comment.py:71` `limit_sections`.
- Calling OpenAI with a timeout: `eval/ai_comment.py:100` `_chat`; the overall budget is at `:141`.
- Reuses the existing audit:
  - `pipeline5/collect.py:52` `run_pipeline5_collect`, with `eval/check_claims.py:17` `AUDIT_KW`
    (`unsupported_only=True`, backend `openai`, checks factual errors and contradictions, the
    self-description filter off);
  - `use_cache=False` (`eval/ai_comment.py:172`);
  - prompt `pipeline5/prompts.py:37` `UNSUPPORTED_ONLY_PROMPT`; chunking `pipeline5/chunking.py:5`.
- Locating a sentence: `eval/check_claims.py:42` `to_items` (`evidence.locate_claim` under `PYMUPDF_LOCK`).
- Position boxes: `eval/ai_comment.py:111`. Sorted by position: `eval/ai_comment.py:212`.

**Input / output.**
- **In:** `ctx.sections`.
- **Out:** `ai_comment = {label, enabled, model, items[], note, status, sent_at, replayed, usage}`.
- Each sentence: `{sentence, page, claim_type, reason_vi, pdf_boxes, context_before, context_after}`.

**Pipeline**

```mermaid
flowchart TD
  A["AI toggle"] --> B{"Did the server receive consent?"}
  B -->|no| X["Skipped: consent not confirmed"]
  B -->|yes| C{"Replay mode, or has a key?"}
  C -->|no| Y["Skipped: no key configured"]
  C -->|yes| D["Limit to 60,000 characters"]
  D --> E["Temporary section file inside the job folder"]
  E --> F["pipeline5 audit, no caching"]
  F --> G["OpenAI gpt-4o-mini, 300 s total budget"]
  G --> H["Locate sentences, highlight boxes"]
  H --> I["ai_comment.items"]
```

**Rules and configuration** (`eval/ai_comment_config.json`)

| Key | Value |
|---|---|
| `model` | `gpt-4o-mini` |
| `max_chars` | 60000 |
| `total_timeout_s` | 300 |
| `request_timeout_s` | 60 |
| `max_workers` | 8 |
| `chunk_words` | 400 |

- **Replay:** variable `CITATION_AI_REPLAY` (`eval/ai_comment.py:44`), key is a SHA-256 hash of the request
  (`eval/ai_comment.py:47`).
- **On the page:** only the sentence, page, and reason are shown. `claim_type` only appears in the JSON.

**Errors.**
- OpenAI fails on every chunk (`eval/ai_comment.py:192`) or exceeds the total timeout (`:188`):
  `errors[ai_comment]`, `status = "error"`.
- Some chunks fail: a warning, the remaining chunks' results are kept.

**Main tests.** `eval/test_ai_comment.py` (a–h), `eval/test_end_to_end.py` (configuration 2).

**Limitations.**
- The issue-type field only matched 2/17 in measurement 2F-2, so it's hidden
  (`eval/changes/2026-10-24_expire_results_hide_claim_type.md`).
- Redirecting stdout has a process-wide effect (`eval/changes/2026-10-23_ai_comment.md`).

### M9. PDF annotation

**Purpose.** Highlight a **copy** of the submission by each entry's status and citing sentence, and mark flagged AI
sentences in purple.

**Main files and functions**
- `eval/pdf_annotate.py:52` `locate`: fills in `citations[].pdf_boxes`.
- `eval/pdf_annotate.py:88` `ai_marks`.
- `eval/pdf_annotate.py:95` `write_annotated`: every fitz operation runs under `PYMUPDF_LOCK`.
- Location: `pdf_highlight.py:90` `locate_text_bboxes` (pdfplumber, `trim_to_length`),
  `pdf_highlight.py:28` `extract_words_per_page`.

**Input / output.** PDF, `citations`, `ai_comment.items` → an annotated PDF, plus
`run.annotation = {file, annotations, refs_annotated, sentences_annotated, refs_not_located, sentences_not_located,
ai_annotated}`.

**Pipeline**

```mermaid
flowchart LR
  A["Original PDF"] --> B["Words and coordinates via pdfplumber"]
  B --> C["Locate each reference-list entry"]
  B --> D["Locate citing sentences for Hallucinated / Not found entries"]
  E["AI sentences with pdf_boxes"] --> F["Purple highlighting"]
  C --> G["Note by status"]
  D --> G
  F --> H["Write the copy under PYMUPDF_LOCK"]
  G --> H
```

**Rules and configuration**

| Status | Label | Color (RGB 0–1) | Where |
|---|---|---|---|
| HALLUCINATED | Bịa | (0.96, 0.36, 0.36) red | `eval/pdf_annotate.py:16` |
| NOT_FOUND | Không tìm thấy | (1.0, 0.65, 0.25) orange | `eval/pdf_annotate.py:16` |
| SUSPICIOUS / NEEDS_VERIFICATION | Nghi vấn / Cần xác minh | (1.0, 0.9, 0.25) yellow | `eval/pdf_annotate.py:16` |
| VERIFIED | Đã xác minh | (0.72, 0.93, 0.72) light green | `eval/pdf_annotate.py:16` |
| UNVERIFIABLE | Không kiểm được | not highlighted | `eval/pdf_annotate.py:16` |
| AI sentence | — | (0.74, 0.55, 0.98) purple | `eval/pdf_annotate.py:25` |

- A citing sentence is only highlighted when its entry is HALLUCINATED or NOT_FOUND (`eval/pdf_annotate.py:24`).
- Matching window: 10 words for an entry, 8 words for a sentence (`eval/pdf_annotate.py:27`, `:28`).
- Notes:
  - entry: "[n] <status> / Reason / Closest candidate" (`eval/pdf_annotate.py:46`);
  - sentence: "Citing entry [n] – <status>";
  - AI: "AI comment: <reason>".

**Errors.** An entry that can't be located: skipped and counted. If the step itself fails: `errors[annotate]`, the
score is kept (`eval/unified_run.py:233`).

**Main tests.** `eval/test_annotated_pdf.py`, `eval/test_ai_comment.py` (case d).

**Limitations.**
- An AI sentence overlapping an already-highlighted citing sentence produces overlapping colors.
- A PDF with an offset CropBox hasn't been tested yet (`eval/changes/2026-10-23_annotated_pdf.md`).

### M10. Results & storage

**Purpose.** One JSON shared across every run configuration, the download routes, and a roughly 24-hour lifetime.

**Main files and functions**
- `eval/unified_schema.py:56` `validate`, with these keys:
  - top level: `eval/unified_schema.py:7`;
  - steps: `eval/unified_schema.py:8`;
  - `run`: `eval/unified_schema.py:9`;
  - `citations[]`: `eval/unified_schema.py:17`;
  - `ai_comment`: `eval/unified_schema.py:25`, an AI sentence: `eval/unified_schema.py:29`.
- Automatic cleanup (`unified_web.py:175` `cleanup_expired`):
  - an expired `result.json` → the whole job folder is deleted;
  - an expired annotated file → the file is deleted;
  - a leftover temporary AI folder → deleted.
- Background cleanup thread: `unified_web.py:211` / `:221`.
- The delete button: `unified_web.py:322` calls `unified_web.py:365` `remove_job`.

**Input / output.** The dict from `run_unified` → `result.json`, `/r/<job>.json`, `/r/<job>.pdf`.

**Pipeline**

```mermaid
flowchart LR
  A["run_unified finishes"] --> B["validate the JSON"]
  B --> C["result.json inside the job folder"]
  C --> D["Download the JSON, download the PDF"]
  C --> E["Cleanup: on startup, on a new job, hourly"]
  E -->|past 24 hours| F["Delete the whole job folder"]
  C --> G["'Delete this result' button"]
  G --> F
```

**Rules and configuration**

| Item | Value | Where |
|---|---|---|
| lifetime | 24 hours | `unified_web.py:38` |
| background cleanup interval | 3600 s | `unified_web.py:39` |
| annotated-file name | `bai_nop_danh_dau.pdf` | `unified_web.py:37` |

**Errors.** `validate` raises a `ValueError` listing every problem found, and rejects any absolute path inside the
JSON (`eval/unified_schema.py:56`).

**Main tests.** `eval/test_unified_run.py` (case f), `eval/test_cleanup_thread.py`, `eval/test_annotated_pdf.py`
(case c), `eval/test_end_to_end.py`.

**Limitation.** The lifetime is measured from when `result.json` was written, not from the last time the page was
opened (`eval/changes/2026-10-24_expire_results_hide_claim_type.md`).

### M11. Privacy & safety

**Purpose.** Make sure only the data that's actually needed leaves the machine, and only when allowed. Nothing about
the submission's content is kept long-term. No real essay ever goes into the code repository.

**Main files and functions**

| Content | Sent to | When | Where |
|---|---|---|---|
| title, author surname, year, DOI/URL of each entry | Crossref, arXiv, SerpApi | lookup on (default) | `verifier.py:770`, `:800`, `:822` |
| full text of the content entries (≤ 60,000 characters) | OpenAI `gpt-4o-mini` | AI on **and** the server received consent | `unified_web.py:293`, `eval/ai_comment.py:127` |
| rubric text | **local** Ollama | a rubric was supplied | `eval/ollama_local.py:89` |

- `.audit_cache` is never written while running AI comments (`eval/ai_comment.py:172`). The file that gets sent
  lives in a temporary folder inside the job folder (`eval/ai_comment.py:176`). The log only records counts
  (`eval/ai_comment.py:227`).
- User mode never writes submission content to `logs/` or `output/`. `/scan` (LAB) only saves it when
  `CITATION_SCAN_ARCHIVE=1` is set (`app.py:84`).
- Pre-commit check: `eval/check_staged_private.py:141` `main`.
  - `--build` builds the sample-sentence set **locally** (`eval/check_staged_private.py:51`, `:34`, excluded by
    `.gitignore`).
  - Scans the **staged** content (`eval/check_staged_private.py:99`, `eval/check_staged_private.py:112`), including
    decoded JSON strings (`eval/check_staged_private.py:83`).
  - The approved public-text list only stores hashes (`eval/check_staged_private.py:35`,
    `eval/check_staged_private.py:65`).

**Pipeline**

```mermaid
flowchart LR
  A["git add"] --> B["check_staged_private"]
  B --> C["Read the staged content of each file"]
  C --> D["Compare against local sample sentences, minus approved hashes"]
  D -->|match| E["Error, exit 1, prints only the path"]
  D -->|no match| F["ok, allow the commit"]
```

**Errors.** No sample-sentence file: a warning only (exit 0; `--strict`: exit 2).

**Main tests.** `eval/test_check_staged_private.py`, `eval/test_ai_comment.py` (case g), `eval/test_end_to_end.py`,
`eval/test_scan_archive.py`, `test_user_mode.py`.

**Limitations.**
- Files that have since been untracked still remain in git history, since history is never rewritten
  (`eval/changes/2026-10-24_untrack_private_files.md`).
- One fixture still contains sentences from a real essay, pending a decision because it touches the byte gate, and a
  student's name appears in several files (`eval/changes/2026-10-24_replace_real_sentences.md`).
- The pre-commit hook isn't installed automatically yet.

### M12. Test & measurement infrastructure

**Purpose.** Run the whole test suite with no network dependency, reproducibly, while tracking every change in the
measured numbers.

**Main files and functions**
- `eval/net_guard.py:28` `block_external`: blocks and logs every outbound connection (loopback is allowed).
- `eval/lookup_replay.py:61` `record`, `:12` `replay`: records/replays lookup responses at the `requests` layer.
- Demo fixture: `eval/build_demo_essay.py:118` `build`, the expectation at `:78` `EXPECTED`, 3 sentences
  deliberately missing a source at `:27`. Pre-recorded responses: `eval/fixtures/demo_essay_responses.json`,
  `eval/fixtures/demo_essay_ai_responses.json`.
- Byte gate: `eval/test_fixtures_match_builder.py` (the fixture PDF matches the builder byte-for-byte),
  `eval/test_seeded_fixtures.py`, `test_compliance_web.py`.
- The "xlsx gate": runs the departmental rubric in XLSX form and compares the result before/after, mentioned in a
  change log (e.g. `eval/changes/2026-10-21_reflist_doi_url_hyphen.md`). **Not yet confirmed** which script actually
  does this; no test specifically by this name was found.
- Change log: `eval/changes/*.md` (5 required items) + `eval/changes/INDEX.md`. Baselines:
  `eval/changes/BASELINES.md`.
- Cache: `eval/cache_audit.py:28` `audit` (read-only; `--mark-empty` marks but doesn't delete).

```mermaid
flowchart LR
  A["Each test file"] --> B["Its own process under net_guard"]
  B --> C["Replays lookup and AI responses"]
  C --> D["Self-authored demo fixture"]
  D --> E["Fixture byte gate"]
  E --> F["Result: pass, number of blocked calls"]
  F --> G["Change log + INDEX + hash"]
```

**Main tests.** 90 files (`test_*.py` at the repo root and `eval/test_*.py`). Most recent run: 90/90 passed under
net_guard (`eval/changes/2026-10-24_doc_type_compat.md`).

**Limitation.** A few root-level tests get real HuggingFace/API calls blocked by net_guard but still pass (recorded
in the run output as "blocked > 0"). Four files self-skip when a precondition is missing (see the README's Tests
section).

## 4. Result JSON structure

Checked by `eval/unified_schema.py:56`. Top-level keys in this exact order (`eval/unified_schema.py:7`).

```text
run          id, started, finished, seconds{8 steps}, online_lookup, external_ai, models{content, ai_comment},
             code_version, files{pdf, rubric}, annotation{file, annotations, refs_annotated, sentences_annotated,
             refs_not_located, sentences_not_located, ai_annotated}
overview     citation_score, in_body_rate, n_refs, status_counts{6 statuses}
citations[]  id, raw, year, title, doi, url, status, score, breakdown{4 criteria}, reason, best_match{title, source,
             similarity}, in_body, context_sentence, pdf_boxes[{page, bbox, kind}], author_year_match{author, year,
             candidate_author, candidate_year}
content      rubric_used, rows[]  (+ status, header, how, message, qd2020_groups, qd2020_findings when a rubric is
             supplied)
ai_comment   label, enabled, model, items[{sentence, page, claim_type, reason_vi, pdf_boxes, context_before,
             context_after}], note, status, sent_at, replayed, usage
errors[]     {step, message}
```

An abridged sample JSON: the demo essay, replay mode (lookup + AI), via `run_unified`. Entry 1 and entry 10; 1 AI
sentence; "…" marks an omitted part. On the web, `annotation.file` is `bai_nop_danh_dau.pdf`.

```json
{
 "run": {"id": "…", "started": "…", "finished": "…",
  "seconds": {"text_layer": 0.1, "extract": 5.2, "references": 0.0, "verify": 2.5, "score": 0.0, "content": 0.0,
              "ai_comment": 0.5, "annotate": 0.3},
  "online_lookup": true, "external_ai": true, "models": {"content": null, "ai_comment": "gpt-4o-mini"},
  "code_version": "…", "files": {"pdf": "demo_essay.pdf", "rubric": null},
  "annotation": {"file": "demo_danh_dau.pdf", "annotations": 16, "refs_annotated": 10, "sentences_annotated": 3,
                 "refs_not_located": 0, "sentences_not_located": 0, "ai_annotated": 3}},
 "overview": {"citation_score": 58, "in_body_rate": 1.0, "n_refs": 10,
  "status_counts": {"VERIFIED": 4, "NEEDS_VERIFICATION": 3, "SUSPICIOUS": 0, "NOT_FOUND": 1, "HALLUCINATED": 2,
                    "UNVERIFIABLE": 0}},
 "citations": [
  {"id": "#P1",
   "raw": "LeCun, Y., Bengio, Y., & Hinton, G. (2015). Deep learning. Nature, 521(7553), 436-444. https://doi.org/10.1038/nature14539",
   "year": "2015", "title": "Deep learning", "doi": "10.1038/nature14539", "url": "https://doi.org/10.1038/nature14539",
   "status": "VERIFIED", "score": 95,
   "breakdown": {"existence": {"value": 1.0, "enabled": true, "weight": 0.35},
                 "completeness": {"value": 1.0, "enabled": true, "weight": 0.2},
                 "format": {"value": 0.75, "enabled": true, "weight": 0.15},
                 "semantic": {"value": null, "enabled": true, "weight": 0.3}},
   "reason": "Found a closely matching paper (title match 100%) on CrossRef.",
   "best_match": {"title": "Deep learning", "source": "CrossRef", "similarity": 1.0},
   "in_body": true,
   "context_sentence": "Deep learning allows computational models that are composed of multiple processing layers to learn representations of data with multiple levels of abstraction (LeCun et al., 2015).",
   "pdf_boxes": [{"page": 2, "bbox": [72.0, 102.6, 456.3, 114.6], "kind": "reference"},
                 {"page": 2, "bbox": [96.0, 119.6, 315.3, 131.6], "kind": "reference"}],
   "author_year_match": {"author": true, "year": true, "candidate_author": "LeCun, Bengio, Hinton", "candidate_year": 2015}},
  {"id": "#P10",
   "raw": "Breiman, L. (2001). Random forests. Machine Learning, 45(1), 5-32. https://doi.org/10.1038/nature14539",
   "year": "2001", "title": "Random forests", "doi": "10.1038/nature14539", "url": "https://doi.org/10.1038/nature14539",
   "status": "HALLUCINATED", "score": 10,
   "breakdown": {"existence": {"value": 0.0, "enabled": true, "weight": 0.35},
                 "completeness": {"value": 1.0, "enabled": true, "weight": 0.2},
                 "format": {"value": 0.75, "enabled": true, "weight": 0.15},
                 "semantic": {"value": null, "enabled": true, "weight": 0.3}},
   "reason": "The DOI belongs to a different work: Deep learning",
   "best_match": {"title": "Deep learning", "source": "CrossRef", "similarity": 0.296},
   "in_body": true,
   "context_sentence": "Random forests are combinations of tree predictors such that each tree depends on the values of a random vector sampled independently (Breiman, 2001).",
   "pdf_boxes": [{"page": 2, "bbox": [72.0, 549.6, 403.6, 561.6], "kind": "reference"}, "…"],
   "author_year_match": {"author": false, "year": false, "candidate_author": "LeCun, Bengio, Hinton", "candidate_year": 2015}}
 ],
 "content": {"rubric_used": false, "rows": []},
 "ai_comment": {"label": "AI comments – for reference (experimental)", "enabled": true, "model": "gpt-4o-mini",
  "items": [{"sentence": "Today more than 85% of university instructors check student reference lists with automated tools.",
             "page": 1, "claim_type": "unverified_statistic", "reason_vi": "No source is cited for this statistic.",
             "pdf_boxes": [{"page": 1, "bbox": [72.0, 239.6, 459.6, 251.6], "kind": "ai"}, "…"],
             "context_before": "…", "context_after": "…"}],
  "note": "Experimental module. …", "status": "done", "sent_at": "…", "replayed": true,
  "usage": {"calls": 6, "prompt_tokens": 6892, "completion_tokens": 367, "seconds": 0.0, "chunks": 3, "failed_chunks": 0,
            "truncated": false, "sent_chars": 1844, "total_chars": 1844}},
 "errors": []
}
```

## 5. Result on the demo essay (replay mode)

> This is a **self-authored demo essay** (`eval/build_demo_essay.py`): 10 deliberately chosen references and 3
> sentences deliberately missing a source. The lookup and AI responses are real responses recorded once and replayed.
> This is **NOT yet** a measurement on an evaluation set.

| # | Entry (`eval/build_demo_essay.py:78`) | Expected | Actual | S(r) |
|---|---|---|---|---|
| 1 | LeCun 2015 — real DOI | VERIFIED | VERIFIED | 95 |
| 2 | Vaswani 2017 — arXiv ID | VERIFIED | VERIFIED | 75 |
| 3 | Page 1999 — technical report | VERIFIED | NEEDS_VERIFICATION | 60 |
| 4 | Russell & Norvig 2010 — book | VERIFIED | VERIFIED | 67 |
| 5 | Reimers & Gurevych 2019 — real DOI | VERIFIED | VERIFIED | 82 |
| 6 | Quellmore & Varnish 2021 — fabricated | NOT_FOUND | NEEDS_VERIFICATION | 60 |
| 7 | Halvorsen-Pike 2019 — fabricated | NOT_FOUND | NOT_FOUND | 58 |
| 8 | Okonkwo-Lindqvist 2023 — fabricated | NOT_FOUND | NEEDS_VERIFICATION | 60 |
| 9 | "Long short-term memory" — wrong author and year | HALLUCINATED | HALLUCINATED | 10 |
| 10 | Breiman 2001 — DOI of a different paper | HALLUCINATED | HALLUCINATED | 10 |

- **Matches expectation on 7/10.** No real reference was ever tagged "Hallucinated".
- **S̄ = 58**, in-body rate = 1.0.
- **All three mismatches lean toward "Needs verification"**, not "Hallucinated":
  - entry 3: the Scholar record's title match falls just short of 85;
  - entries 6 and 8: a candidate matched 60–85 after relaxation by `partial_ratio`.
- **AI comments:** 3 sentences flagged, exactly the 3 deliberate ones, nothing else. The one real recorded OpenAI
  run: 6 calls, 6,892 + 367 tokens (`eval/changes/2026-10-24_demo_unsupported_claims.md`).
- **Annotated PDF:** 16 marks = 10 entries + 3 citing sentences + 3 AI sentences.

## 6. What's left

- **Measurement on an anonymized sample-essay set** (planned for stage 3A-3): the repo **has no** file or change log
  for this yet. Every number in section 5 is demo-only.
- **Open limitations:**
  - The fixture `eval/fixtures/boundary/two_sentences_share_line.pdf` still has sentences from a real essay;
    replacing them changes the byte gate (`eval/changes/2026-10-24_replace_real_sentences.md`).
  - A student's name used as a report ID still appears in several files (same change log).
  - The Mongo cache hasn't been audited, because MongoDB wasn't running on the machine at the time
    (`eval/changes/2026-10-23_cache_empty_results.md`).
  - A preprint that only exists on arXiv can become "Not found" when arXiv fails
    (`eval/changes/2026-10-24_not_found_required_sources.md`).
  - The AI's issue-type field isn't reliable yet (2/17), so it's currently hidden
    (`eval/changes/2026-10-24_expire_results_hide_claim_type.md`).
- **Proposed next steps:**
  - build an anonymized evaluation set with a status label on each entry, to measure the fabrication-catch rate and
    the false-"Hallucinated" rate;
  - install the pre-commit hook;
  - decide what to do about the boundary fixture.

## Appendix A. Legacy / LAB flow

Only opens when `CITATION_LAB=1` (`app.py:73`, `app.py:94`). In user mode these routes return 404, and the home page
has no link to them.

| Route | Purpose | Status |
|---|---|---|
| `/scan` | the original citation-check page (logs to `logs/`; saves to `output/` when `CITATION_SCAN_ARCHIVE=1`) | legacy, kept for measurement |
| `/compliance…` | QĐ 2020 format checking (has a byte gate) | kept, reused in M7 |
| `/report…` | scoring by AES criteria (pipeline 3) | legacy flow |
| `/review…` | merges the compliance lane and the content lane (pipeline5 audit) | legacy flow |
| `/verify2e` | the grader's sentence-confirmation page | measurement flow |
| `/check` | the one-step flow that predates the unified UI; in user mode, redirects to `/` | legacy |

## Appendix B. History of the main stages

| Stage | Content | Commit |
|---|---|---|
| 3B-2 + 3B-3 | RunContext; the unified flow `run_unified` + the shared JSON | `3a13eba` |
| 3A-1b | reference-list parsing in repair mode (joining page-broken entries, DOI/URL, n.d.) | `1d8ac65` |
| 3A-1b item 0b | no reference section → 0 entries; splitting glued APA entries | `c5f37d5` |
| 3A-2 | separating NOT_FOUND from HALLUCINATED; author/year comparison; DOI/arXiv-ID lookup | `c6d311d` |
| 3B-4 | the unified UI; demo + recorded responses | `1701660` |
| 3B-4b | picking a candidate by author/year; bot-blocking codes; narrowing partial_ratio | `907f0ef` |
| 3B-4c | semantic comparison per abstract sentence; multi-edition books | `5d9ce52` |
| 3B-4d | per-step error-catching block; lowercase organizations | `a091386` |
| 3B-5 | source circuit breaker; 30-day empty cache; annotated PDF, 24 hours | `0790f06` |
| 3B-6 | AI comments with consent; hourly background cleanup | `9a0693a` |
| 3B-7 item 3 | untracking files containing real-essay content | `49a0997` |
| 3B-7 | results self-delete after 24 hours; demo with missing-source sentences; README; end-to-end test | `cca9554` |
| 3B-7b | document type; required sources; replacing real-essay sentences in code/tests | **not committed** |

## Appendix C. Vietnamese–English glossary

| Vietnamese (UI label) | English / code |
|---|---|
| Đã xác minh | VERIFIED |
| Cần xác minh | NEEDS_VERIFICATION |
| Nghi vấn | SUSPICIOUS |
| Không tìm thấy | NOT_FOUND |
| Bịa | HALLUCINATED |
| Không kiểm được | UNVERIFIABLE |
| Điểm trích dẫn (S̄) | citation score (`overview.citation_score`) |
| Điểm một mục S(r) | quality score (`citations[].score`) |
| Tỷ lệ được trích trong bài | in-body rate |
| Tiêu chí tồn tại / đầy đủ / định dạng / ngữ nghĩa | existence / completeness / format / semantic |
| Lớp chữ | text layer |
| Danh mục tài liệu tham khảo | reference list |
| Câu trích trong bài | context sentence |
| Ngắt mạch nguồn | circuit breaker (`LookupHealth`) |
| Phát lại | replay |
| Chặn mạng ra ngoài | network guard (`net_guard`) |
| Cổng byte | byte gate |
| PDF có đánh dấu | annotated PDF |
| Nhận xét AI | AI comment |
| Chế độ người dùng / chế độ LAB | user mode / `CITATION_LAB=1` |
