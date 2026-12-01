# 2026-11-11 — Split `release/1.0` off from the thesis-evaluation side

**Type: REFINEMENT** (directory structure only; no change to verification logic, scores, or the JSON schema). This is
the first file of `docs/changes/`. The previous change log (`eval/changes/`, with `INDEX.md`) lives on the archive
branch.

## WHY
- The release branch should only hold the application, tests, and self-authored data — no labels, run results,
  measurement scripts, or thesis data, and no student names or IDs.
- The whole evaluation side is kept intact on branch `archive/thesis-2026-11-10` and tag `thesis-results-v1`, pinned
  at commit `6f8beab` of `feature/aes-criterion-scoring`. `release/1.0` is split from that exact commit.
- Before creating the branch and tag, a real-essay sentence in the sentence-boundary fixture was replaced with a
  self-authored one (commit `fb156b3`, change log
  `eval/changes/2026-11-11_boundary_fixture_cau_tu_soan.md` on the archive branch).

## WHAT CHANGED

**1. Removed the thesis's hand-labeling pages** (decision 2):
- `review_web.py`: removed the following routes (1,007 lines down to 224):
  - the `/review2d1`, `/review2d4`, `/review2d6`, `/reviewp2p`, `/review2c5`, `/review2c5h` queues;
  - `/verify2e`;
  - blind grading, `/review/<job>/blind…`;
  - labeling, `/review/<job>/feedback`, `/free`.
- The `/review` page itself (two lanes: compliance + content) is unchanged.
- Removed 4 templates (`review_2c5`, `review_2d1`, `review_blind`, `review_verify2e`). Removed the labeling forms
  from `_compliance_lane.html`, `_review_lane_content.html`, `review_result.html`.
- Modules that only served labeling are no longer imported by the application, so they were not carried into the
  release: `blind_data`, `git_map`, `import_judge`, `label_boundary_group`, `label_queue`, `measure_agreement`,
  `p2p_remeasure`, `queue_2c5`, `queue_2d6`, `verify2e`.

**2. Product code → `checker/`** (decision 1):
- The 38 modules `app.py` imports (static import closure, including imports inside functions), plus the 22 data
  files they read: `rubrics/`, `stream_profiles/`, keyword tables, the registry, config.
- Every `from eval import …` / `eval.X` was changed to `checker`. `"eval"` paths in the code were updated to match.
  The `rubric_path` field in the 3 stream profiles changed from `eval/rubrics/…` to `checker/rubrics/…`.
- Removed the direct measurement entry point (`DOCS` + `main()`) from `compliance_checks_v1.py` and
  `citation_presence_check.py`. It pointed at real essays that have been deleted. The checking functions themselves
  are unchanged.

**3. Tests → `tests/`** (item 1 of the brief, decision 4):
- 83 test files: 35 from the old repo root + 48 from `eval/`.
- 12 test utilities: `net_guard`, `tmp_uploads`, `unified_schema`, `reflist_repair_fixture`, `check_staged_private`,
  the `build_*` fixture generators.
- `tests/fixtures/` (104 files: self-authored fixtures, the demo's recorded lookup/AI responses).
- 3 test data files.
- `tests/run_all.py` (new) replaces the old runner in `eval_scratch/`, which was gitignored. Each file runs in its
  own process under `tests/net_guard`, with the repo root as both the working directory and `PYTHONPATH`.
- 20 tests not carried over:
  - 17 tests of evaluation tooling (ablation, score_compare, import_citeaudit, judge, queue_2c5 / 2d1 / 2d6,
    cache_audit, …);
  - 3 tests of the labeling feature (`test_blind_data`, `test_labels`, `test_verify2e`).
- `test_review_web.py` drops the labeling and blind-grading checks, and adds a check that those routes now return
  404. `test_user_mode.py` checks that the labeling pages return 404 in LAB mode too.

**4. Dropped from release/1.0** (kept intact on the archive branch):
- The rest of `eval/` (1,268 files): `compare/`, `changes/`, `ui/`, `results_ablation/`, `paper/`, `guidelines/`,
  measurement scripts, labels, results, prompts, the grading bundle.
- Root-level scripts outside `app.py`'s import closure and unused by any test (decision 5): `benchmark_cache.py`,
  `check_format_tool/`, `doc_to_md.py`, `experiment_*.py` (3), `extract_demo.py`, `generate_training_batch.py`,
  `label_justifications.py`, `run_pipeline_1/4/6.py`, `logic_checker/test_z3.py`, `hallucination_checker/test*.py`,
  `mongo_export.json`.
- **Kept, because the app uses them:** `pipeline5/`, `step01_parse_sections.py` … `step05_z3.py`,
  `run_pipeline_3.py`, `run_pipeline_5.py`, `hallucination_checker/check_minicheck.py`.
- **Kept, because a test uses them:** `run_pipeline_2.py`, `migrate_citation_cache_to_mongo.py`.
- **`test_reports/` kept:** used by 2 retained tests (`test_scope_cross_warning`, `test_score_ui`), by
  `run_pipeline_3.py`, and by `templates/report_index.html`.

**5. Privacy:**
- The student's name was replaced with the neutral alias `bai_B` (alongside the existing document codenames
  `baocao2`, `P2P`) in 14 files, including comments and data. Removed 2 real student IDs.
- `checker/corpus_doc_type.json` now ships **empty**: only a `_readme` explaining why.
- `.gitignore` dropped the list of individual `eval/…` files (which had student names) in favour of `/eval/` and
  `/tests/private_probes.local.json`.

**6. Made it work from a clean clone.** The first clean-clone run only passed 73/83: 10 tests implicitly depended on
files that only exist on the development machine. Fixed:
- **`checker/lookup_replay.py` (the demo/test replay layer):**
  - The recorded demo includes a Google Scholar response, but when a machine has no `SERPAPI_KEY` set (no `.env`),
    the verifier skips Scholar, so the replayed result differs from the one recorded.
  - Effect: the demo on a clean machine didn't produce S̄ 65 / the 10 statuses, contradicting the README ("the demo
    needs no key").
  - Fix: during replay, if no key is set, use a temporary placeholder key, then restore the previous value. This key
    is never actually sent anywhere: every request is served from the recording, and the recording's lookup key has
    had `api_key` stripped out.
  - Verification logic is unchanged. Outside of replay, behaviour is unchanged.
- **Rubric fixtures** (`eval_scratch/rubric_fixtures/`, gitignored): `tests/build_rubric_fixtures.ensure()` now
  builds the full set when missing; 7 tests call this function.
- **MiniCheck weights** (`hallucination_checker/ckpts/`, over 1 GB, not in the repo): `test_semantic_fixtures` and
  `test_intrinsic_classification` print "SKIPPED" with a reason and exit 0 when the machine doesn't have them
  (`tests/model_cache.py`). A machine that already has the model still runs the full test.
- **`test_step02_output` / `test_step03_output`** read `output/output2_sections.json`, which is real data and
  untracked. They now use the self-authored sample report `test_reports/report_01_good_match_sections.json`.

**7. README:**
- the "Thesis results" section now points to the archive branch and tag;
- demo paths updated to `tests/fixtures/`, command updated to `tests/run_all.py`;
- the demo score was corrected from the old 58 to 65.

## BEFORE/AFTER DATA

| | before (`6f8beab`) | release/1.0 |
|---|---|---|
| tracked files | 1,880 | 587 |
| size | 75.6 MB | 26.2 MB |
| test files | 103 | 83 |

**Final check for this round** (a clean clone of `release/1.0` into a temp directory; no `.env`, `eval/`,
`eval_scratch/`, models, or any local files):
- `python tests/run_all.py` under `net_guard`: **83/83 files passed** (2,397 seconds).
  - 5 files self-SKIP with a reason (exit 0):
    - 3 as before: need a file outside the repo, need MongoDB, belong to the old `/report` flow;
    - 2 need the MiniCheck weights.
  - Only `test_verifier.py` had blocked connections (30, to Crossref/arXiv), and still passed, as in earlier runs.
- Demo (replayed, no SerpApi key): **S̄ 65**, 10 statuses VERIFIED ×4, NEEDS_VERIFICATION ×3, NOT_FOUND ×1,
  HALLUCINATED ×2, identical to before the split; citation rate 1.0; 0 outbound connections.
- UI:
  - `test_ui_playwright` (Edge, groups a–k): VI/EN correct across 4 pages, pdf.js loaded from `static/vendor`, 137
    browser requests, 0 outbound;
  - `test_ui_i18n`: passed.
- The first clean-clone run only reached 73/83; the fixes are in item 6 above.
- Scanned the whole `release/1.0` tree: 0 files with a student name, 0 real IDs, 0 real-essay sentences matching the
  sample set, 0 strings resembling an API key; no `.env`, nothing under `uploads/`.
  - IDs of the shape `521H0001`…`521H0009`, `520H0001` remain in `test_reports/` (self-authored sample reports dating
    back to the initial commit, sequentially numbered).

## IMPACT
- Verdicts, scores, and the JSON schema are unchanged. Only file locations, import package names, wording in
  comments/descriptive data, the labeling pages, and the replay layer's behaviour without a SerpApi key changed
  (item 6).
- `checker/compliance_registry_2026-09-23.json`'s hash changed (58ac4f15… → baa4bfcb…), because the descriptive text
  had a student name and `eval/` paths in it. This hash is only used as the `registry_version` attached to feedback
  records (`feedback/`, untracked); the release carries no old labels to compare against. `content_concepts.json`
  keeps the exact same bytes.
- For an essay whose hash matches one of the dataset's 3 real essays, the app no longer auto-selects its stream —
  it uses whatever the user chose (default: QĐ 2020).
- Run the tests with `python tests/run_all.py`.

## NOTES
- Comments in the code still point to the thesis's own measurement documents (e.g. `eval/changes/…`,
  `eval/typography_constants_…`). Those files live on the archive branch.
- Git history is unchanged, not rewritten.
