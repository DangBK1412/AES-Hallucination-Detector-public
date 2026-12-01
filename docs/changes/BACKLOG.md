# Backlog (not done yet)

List of open items for the release. Each item gets its own change log entry in `docs/changes/` when it is done.

## 1. `tests/test_verifier.py` still tries to reach the real network
- Under `tests/run_all.py`, this file attempts connections to Crossref and arXiv: **30 connections blocked by
  `net_guard`** (clean-clone run, 2026-11-11). The test still passes, but only because it is exercising the
  lookup-failure path, not a real lookup path.
- To do: switch to fake responses (like the lookup stand-in in `tests/test_verify_author_year._lookup`) or the replay
  harness (`checker/lookup_replay.replay` with a self-authored recording), so the test checks what it is meant to
  check and makes 0 blocked connections.

## 2. `tests/test_annotated_pdf.py` flaky failure (Windows)
- Full-suite run on 2026-11-12 (`release/1.0-docker` branch): one `FileNotFoundError`. The annotated PDF
  (`demo_danh_dau.pdf`) was missing from the test's temp directory after `run_unified` finished.
- Rerunning it alone passed 2/2; the full run right before it, and the `test` stage in Docker, both passed. Not
  reproduced yet, cause unknown (possibly a temp-file race or a PyMuPDF lock contending with a concurrent Docker
  build).
- To do: run this test in a loop several times; on failure, print `run.annotation` and `errors` from the result to
  see whether the annotation step actually ran.

## 3. (1.1) Score is higher when most sources are "Unverifiable"
- With lookup turned off, or when most sources come back "Unverifiable", the essay score is **higher** than with full
  lookup. Reason: the "existence" component for an "Unverifiable" source is dropped from the formula (not counted as
  a low score), so only the format/completeness components remain.
  - Demo: lookup off → S̄ **85**; full lookup → S̄ **65**.
- To do: have the UI say "provisional score, sources not checked yet", or hide the score when the "Unverifiable" rate
  passes some threshold. Do not change the scoring formula itself (it must match the thesis,
  `tests/test_thesis_constants.py`).

## 4. (1.1) A slim Docker image without MiniCheck / PyTorch
- The 1.0.0 image is 3.45 GB, mostly PyTorch (CPU), `transformers`, and the packages `minicheck` pulls in
  (`datasets`, `pandas`). The main `/` flow does not use MiniCheck.
- To do: split off a slim image for the main flow (no MiniCheck). The sentence-matching model (SBERT) is still
  needed, so consider ONNX or a lighter runtime instead of PyTorch. Keep the full image for LAB mode (`/report`,
  `/review`).

## 5. (3E) Two Vietnamese internal value sets kept as-is
- The compliance checker's status/severity constants (`checker/compliance_checks_v1.py`:
  `PASS, FAIL, UNK, NA = "đạt", "không đạt", "không kiểm được", "không áp dụng"`;
  `SEV_HEAVY, SEV_MUST, SEV_SOFT = "nặng", "bắt buộc", "khuyến nghị / lệch nhẹ"`) and the rubric stream names
  (`checker/doc_type.py`: `STREAM_THESIS`, `STREAM_COURSE`) are kept in Vietnamese (decision of 2026-11-13, English
  translation round, part 3E). They act as internal enum values compared literally in dozens of files and as JSON
  data keys (`checker/stream_profiles/*.json`, `checker/rubrics/*.json`, `tests/test_rubric_web_llm_stub.json`).
- To do: switching these to English keys needs its own data-migration round (touches comparisons across the
  compliance/rubric subsystem, JSON data files, and cached test fixtures keyed by the exact Vietnamese prompt text) —
  out of scope for a text-only translation pass.

## 6. (3E) `/rubric` flow (7 templates) is reachable by default but still in Vietnamese — NOT LAB-gated
- Correction to item 7 below: `templates/rubric_index.html`, `rubric_role_assign.html`,
  `rubric_partial_scan_confirm.html`, `rubric_stream_confirm.html`, `rubric_review.html`, `rubric_llm_error.html`,
  `rubric_progress.html` were grouped with the "LAB-only" templates in the round-1 inventory
  (`docs/changes/ENGLISH_inventory.md`, removed in round 3; summary in `2026-11-13_english_round2.md`), but `/rubric` is **not** in `app.LAB_ONLY_PREFIXES` — it is the "advanced
  mode: review the rubric before using it" link on the main upload page (see README), reachable by any user with no
  flag set. These 7 templates are hardcoded Vietnamese with no `static/i18n` wiring at all (~160 lines total).
- Kept in Vietnamese for the 2026-11-13 English round anyway (same reasoning as item 7: large page-by-page rewrite,
  better done as its own pass), but this is a real product gap, not just internal tooling — prioritize ahead of item 7
  if the goal is a fully bilingual product.
- To do: add these 7 pages to `static/i18n/*.json`, or hardcode an English version with its own toggle.

## 7. (3E) 16 true LAB-only templates still in Vietnamese
- `templates/check_index.html`, `check_result.html`, `check_row.html`, `compliance_index.html`,
  `compliance_progress.html`, `compliance_result.html`, `index.html`, `result.html`, `report_index.html`,
  `report_pdf.html`, `report_result.html`, `review_index.html`, `review_result.html`, `_compliance_lane.html`,
  `_review_lane_compliance.html`, `_review_lane_content.html` are hardcoded Vietnamese, not wired to
  `static/i18n/*.json`, and only reachable under `CITATION_LAB=1` (`/scan`, `/compliance`, `/report`, `/review`; `/check`
  redirects to `/` otherwise) — confirmed via `app.LAB_ONLY_PREFIXES`. Kept as-is in the English translation round
  (2026-11-13) — internal/instructor tooling, not part of the public bilingual product.
- To do, if ever wanted: either add them to the i18n system (bigger effort — gives LAB mode a VI/EN toggle too), or
  hardcode an English translation directly in the templates (no toggle, since LAB mode has none).

## 8. (3E) More Vietnamese internal state values exposed to the UI layer — fold into item 5
- `static/i18n/en.json` uses the Vietnamese step-state names as keys (`trang_thai.chờ`, `trang_thai.đang chạy`,
  `trang_thai.bỏ qua`, `trang_thai.đang tắt`, `trang_thai.lỗi`), because the key is built from the value stored in
  `state.json`.
- The 3 main templates compare against Vietnamese values: `unified_wait.html` (`'bỏ qua'`, `'đang tắt'`, `'đang chạy'`),
  `unified_result.html` (`'đạt'`, `'không đạt'`, `'không kiểm được'`, `'có bằng chứng'`, `'không tìm thấy'`).
- To do: include both in the internal-value migration of item 5 (switch the stored values to English keys, then update
  the i18n keys and the template comparisons in the same round).

## 9. The result page shows a raw Python dict when the rubric step fails with `llm_error`
- When the local LLM step fails (Ollama not running, model missing), `checker/one_step_check.run_check` returns
  `status "llm_error"` with `message` set to a dict (`{'steps': [{'step': …, 'n_units': …, 'error': …}], …}`).
  `checker/unified_run._content_from_check` passes it on as is, and the page shows it after "Không đối chiếu được nội
  dung:" / "The content check could not run:". The error text inside is Vietnamese in both UIs. See
  `docs/LLM_RUBRIC_OUTPUT.md`, "When Ollama is not running".
- To do: turn it into one readable sentence in VI and EN, for example "the local model is not running" or "model X is
  not installed", plus how many criteria weren't processed.

## 10. (3E) Backend-generated rubric texts stay Vietnamese in the EN UI — fold into item 6
- On the EN result page, the texts the backend produces for the rubric section stay Vietnamese: `content.header`,
  `content.how`, generated questions, reasons ("cần vấn đáp", …), the "chưa kiểm chứng" note, and QĐ 2020 finding
  messages. Only the fixed template labels follow the UI language. See the EN screenshot in `docs/LLM_RUBRIC_OUTPUT.md`.
- To do: do it together with the bilingual `/rubric` work (item 6), since both need the same rubric-module strings in
  `static/i18n/*.json` or an English twin.

## 11. Ollama reachability is checked before the disk cache
- `checker/rubric_criterion_rewrite.rewrite_and_classify` calls `ollama_local.is_server_reachable()` before it looks
  in the disk cache (`eval_scratch/ollama_call_cache.json`). So with Ollama off, every criterion fails even when all
  answers are already cached.
- To do: look in the cache first, and only require a reachable server on a cache miss. The cache key includes the
  model digest, which today is read from the server. A cache-first path would need the digest stored with the entry,
  or a "last known digest".

## 12. (3F) Reference splitter mishandles «- » list-item entries and same-author runs — after 3A-7 round 3 (splitter code frozen)
- Found in 3F round 1 (2026-11-24) on self-authored fixtures. pdf_to_md (pymupdf4llm) writes some hanging-indent
  entries as list items «- Author, X. …». Three wrong outputs, the same in `parse_references_from_sections` (main flow)
  and `parse_references`:
  - `tests/fixtures/backlog/oneil_bullet.md`: «- O'Neil, C. (2016) …» comes out as «Neil, C. (2016) …», and the «-» is
    glued to the end of the previous entry («… 61-70. -»).
  - `tests/fixtures/backlog/entry_lost_after_bullet_ampersand.md`: after «- Lee, D., & Park, S. (2022) …» the next entry
    «Taylor, R. (2015a) …» is lost (not merged, gone).
  - `tests/fixtures/in_text/apa_en.pdf` (main flow from the PDF): two consecutive list items «- Okafor, C. (2016) …»
    and «- Lee, D., & Park, S. (2022) …» are merged into one entry, so the two in-text citations of Lee & Park become
    `missing_in_list` (the only two errors of the in-text check end to end on the 3F fixtures).
- Added 2026-11-24 (owner review of the in-text check), **economics-style lists** «Author (1989): “Title,” Journal, … .
  (1999): “Title,” …». The second work of the same author leaves the name out (in print usually a long dash «———»,
  not in the text layer) and starts with «(1999):». The splitter keeps it inside the previous entry, so that work has
  no entry of its own. Found in the old-dev paper 2610.34629: «Geweke, J. (1989) … (1999) …» (entry 25) and «Creal, D.
  (2012) … (2017) …» (entry 18), so «Geweke (1999)» and «Creal (2017)» are reported `mismatch` / `year_differs`
  (nearest entry Geweke 1989 / Creal 2012) although the list has them. Fixture:
  `tests/fixtures/backlog/econ_same_author_years.md` (both splitters give 3 entries instead of 5).
- Added 2026-11-24 (owner decision on the in-text review), two more, both splitters:
  - **An entry starting with a lowercase surname prefix** («- van Bork, R., …», «- van de Geer, S., …», «- van Ham M.,
    …») is merged into the entry before it. Old-dev papers: 2610.27873 (van Bork 2021 and van de Geer 2013 inside
    «Tyler, T. R. (2006) …») and 2001.02959 (van Ham 2016 inside «Taylor H. (1984) …»), so their in-text citations are
    `missing_in_list`. Fixture: `tests/fixtures/backlog/van_prefix_entries.md` (4 entries instead of 7).
  - **The head of an entry is cut when the name order is mixed**: «Chernov, M., A. R. Gallant, E. Ghysels, and G.
    Tauchen (2003)» (first author «Surname, I.», the others «I. Surname») comes out as «Gallant, E. Ghysels, and G.
    Tauchen (2003) …» (2610.34629). Not caused by the page break before it: the fixture without one fails the same way,
    and «Chernov, M., Gallant, A. R., …» is split correctly. «Chernov, Gallant, Ghysels, and Tauchen (2003)» is therefore
    `missing_in_list` (accepted by the owner, 2026-11-24). Fixture: `tests/fixtures/backlog/
    entry_head_cut_mixed_name_order.md`.
- Characterization test: `tests/test_backlog_reflist_bullets.py` asserts the current wrong output (fails as soon as the
  splitter changes; then assert the correct output instead).
- To do: after 3A-7 round 3, fix the list-marker handling in the splitter; then also update the end-to-end assertion of
  `tests/test_in_text_citations.test_fixtures` (2 false `missing_in_list` → 0).

## 13. (3F) Two in-text matcher errors seen on the old-test half of dev2 — fix after the author-year sample is measured
- Found 2026-11-25 while building `eval_scratch/in_text_review/flags_for_review_2.csv` (round 1e). Not fixed on purpose:
  that file is a measurement sample, and the owner asked to fix these only after the new author-year sample
  (`flags_for_review_3.csv`) has been measured.
  - **A grant / project number in parentheses is read as a citation.** «(Individual Discovery Grant RGPIN-2025-05734)»
    (2610.30431) and «(SEED-Project LIT-2022-11-131)» (2610.35236) → `missing_in_list`. The year pattern accepts «2025»
    between hyphens. Likely fix: a year must not be preceded or followed by «-» + digits/letters of an identifier.
  - **An initial with a lowercase letter is counted as an author.** «Fong, Y.-f., T. Liu, and X. Meng (2022)» is read as
    4 authors, so «Fong, Liu, and Meng (2022)» (3) → `authors_differ` (2610.33390). `_INITIAL` accepts «Y.-F.» but not
    «Y.-f.». Likely fix: allow a lowercase letter after «-» in an initial.
- To do: fix both with tests, then re-run D + old dev + the samples of `flags_for_review_2.csv` / `_3.csv` and report
  the changes.

## 14. (3F) Causes found on the author-year sample (2026-11-26) — not fixed, after the labels of `flags_for_review_3b.csv`
Found by the offline diagnosis of the 10-paper author-year sample (`docs/changes/2026-11-24_in_text_round1.md`,
«Diagnosis of the author-year sample»). Precision will be reported over all flags and per paper (averaged).
- **Matcher — entry key of «Given-name Surname» lists** (2611.33187, 2611.08113; 117 of the 237 flags): entries written
  «Morgane Austern and Wenda Zhou. Title. Venue, 2025.» get the GIVEN name as their key; the raw-list fallback misses
  them too (no initials after the surname, the year at the end). Needs: the name order of an entry without initials
  (surname = the last capital word of the first author before «,» / «and»), and a fallback rule for the same style.
- **Matcher — citation authors written with initials first** («J. P. Brodie & J. Strader 2006», 2611.06648,
  `authors_differ` ×22): `cit_authors` reads «J» as a surname.
- **Matcher / recognizer — a footnote inserted inside a parenthesis** is read as a citation («(Gneiting, >
  ∗Corresponding author. …», 2611.33187).
- **Splitter / region — part of the list before the reference heading** in the extracted text (a two-column page,
  2611.06190: entries Bonaldi … Dasarathy before «References»).
- **Splitter / region — a second reference list** (a supplement) is not used (2611.10383: «References» on pages 35 and
  180).
- Added 2026-11-26 (owner, from the labeling of the author-year samples):
  - **Matcher / recognizer — the word before a name is taken as the surname**: «Notably, Lee, Miguel and Wolfram (2020)»
    (2611.08031) and «MPs, R. Gratton et al. 2004» (2611.06648): a capitalized word that is not an author («Notably»,
    «MPs») is the first candidate surname, so the citation is `missing_in_list`.
  - **Recognizer — a line of an appendix reference list is read as an in-text citation**: the reference list of a
    supplement / appendix (not the main one) is scanned as body text, and its entries become `missing_in_list` citations.
- Left after round 1f (owner 2026-11-27: not fixed; tag `in-text-1f`): 18 flags of sample 3 are still wrong, all with
  the source in the list —
  - names joined by dashes: «Becker–DeGroot–Marschak (1964)» ×2 (only the last name is read);
  - «West (1996)» ×5 (`year_differs` against «Kenneth D. West and Michael W. McCracken …»);
  - «Wong et al. (2020)» ×3 (`ambiguous_same_author_year`);
  - «Gneiting (2011)» ×2 (`missing_in_list`);
  - one each: «Prüss-Ustün et al., 2014», «FitzHugh, 1961», «Jin-ichi Nagumo et al., 1962» (read as «ichi Nagumo»),
    «Wiegert et al., 2017», «Yerushalmy 1947», «Ohlson, submitted et al. 2026».

## 15. (3A-7 round 3; numbered 12 on main) The reference splitter does not cut four common list styles into entries
- Found on test2 (2026-11-25, `eval/v2` commit `3d2b5fd`, analysis `eval/v2/results/phan_tich_loi_test2.md`). Same in
  v1.0.1 and in v2 (`v2-candidate-1`): 4 of the 10 test2 papers give 0–1 entries, so 103 of the 261 labelled real
  entries get no verdict («không kết luận»). The reference section itself is found in three of them.
  - **Unnumbered NeurIPS / ML style** («Full Name, Full Name, and Full Name. Title. Venue, year.», no `[n]`, no
    «(Year)»; 2611.23001): no split pattern applies, the whole section becomes one entry.
  - **Alphabetic citation keys** («[BY09] Author. Title. Journal, 2009.», «[BYBM13] …»; 1808.09533): the numbered
    pattern only takes `[digits]`, so the keys are not entry starts.
  - **Chicago author-date** («Surname, First. 1997. “Title.” Journal, 64(3): 445–464.»; 2611.13450): neither the APA
    pattern («Surname, I. (Year)») nor the numbered one applies.
  - **No reference-list heading in the extracted text** (2611.22489, physics): no heading line matches, so nothing
    is split (0 entries).
- To do: add these entry-start forms to the splitter (with fixtures), and a fallback when a heading is missing; measure
  on a set not used for the fix. Not done in 1.1: the v2 code was frozen for round 3.

## 16. (3F) Causes found on the final sample 4 (tag `in-text-1f`, 2026-11-27) — not fixed
Found from the reviewed labels of `eval_scratch/in_text_review/flags_for_review_4_nhan.csv` (flag precision 0 / 115 on
unseen data; `docs/changes/2026-11-24_in_text_round1.md`, «FINAL measurement»).
- **Matcher — entries «Surname, Given and Given Surname (Year)»** (2611.02504, 15 flags): the first author is written
  surname first, the others given name first; the author count / order read from such an entry is wrong, so a correct
  citation («Peters and Siow (2002)») becomes `authors_differ`.
- **Splitter / matcher — a paragraph of the paper's text split into the reference list** (2611.07698, 12 flags): the
  paragraph becomes an «entry» with the same surname and year as a real entry, so the single correct entry looks
  ambiguous (`ambiguous_same_author_year`, the «nearest entry» is the paragraph).
- **Recognizer — a lost hyphen or space in the citing text** («PérezSilva et al., 2018» for Pérez-Silva, 2611.02198;
  «Aouadetal.2019» in a table, 2611.05708): the surname no longer matches the entry, or the citation is not split
  into name and «et al.».
- Also on sample 4 (not new): two «Given-name Surname» lists cut into 1 entry (2611.05708, 2611.14560; 59 flags;
  BACKLOG 15 for the splitter, BACKLOG 14 for the fallback).

## 17. (3F round 2, 2026-11-28) A second reference list placed after the main one is read as part of it — not fixed
Found while building the self-authored in-text demo (`tests/build_in_text_demo.py`): a short «BIBLIOGRAPHY» list (one
entry, Manning et al. 2008) after the main «REFERENCES» list was not read as a separate list. The splitter took it into
the main list (11 entries instead of 10; the extra entry was looked up and became «Không kiểm được» with the replayed
lookups, and S̄ moved 65 → 67), and the in-text matcher's `other_list` region (`_extra_reference_regions`, which turns
a citation of such a list into `matched_raw`) never applied, because the second heading lies inside the main section.
- Expected: a further reference heading after the main list ends the main list; its entries are a separate list
  (`matched_raw`, «in_other_reference_list»), not entries of the main list, not looked up as the main list's sources.
- Where: `citation_extractor.find_reference_section` (the main section's end) and
  `checker/in_text_citations._extra_reference_regions` (a heading inside [a1, b0) is skipped).
- The demo was left without the second list; the UI test marks one citation `matched_raw` in the JSON instead.
