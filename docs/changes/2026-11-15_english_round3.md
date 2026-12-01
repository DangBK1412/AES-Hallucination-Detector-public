# 2026-11-15 — English translation, round 3 (3E) and release 1.0.1

Branch `chore/english`. Applies the owner's decisions on round 2 (`2026-11-13_english_round2.md`).

## Done

1. **Stale files removed.**
   - `pipeline_docs.md` and `citation_quality_score_summary.md`: confirmed byte-identical on `archive/thesis-2026-11-10`,
     then removed from this branch.
   - `docs/changes/ENGLISH_inventory.md`: removed. An English summary of it is now at the top of the round-2 change log.
2. **`docs/LLM_RUBRIC_OUTPUT.md` (new).** What the rubric part (local Ollama) and the AI comments (gpt-4o-mini) produce,
   written from the code and a demo run:
   - steps with functions and files, inputs and outputs, prompt summaries, returned shapes, limits;
   - Ollama-down and partial-failure behavior, JSON fields and where they appear, the absence of a rubric score;
   - the tests that prove AI comments don't change scores, and differences from the M7/M8 description;
   - two screenshots (VI, EN) in `docs/img/`.

   The demo used replayed lookups and AI (no OpenAI call) and the new self-authored `tests/fixtures/demo_rubric.xlsx`
   (`tests/build_demo_rubric.py`), interpreted by the real local `qwen3:4b-instruct`.
3. **JS file names.** `static/ket_qua_v3.js` → `static/result.js` and `static/ket_qua_v3_pdf.mjs` →
   `static/result_pdf.mjs`, in a separate commit. They were added to the table in `2026-11-13_english_identifiers.md`.
4. **Bug fix: a long error detail stayed Vietnamese on the EN wait page.**
   - Cause: step details were cut to 160 characters before translation, so `message_en`'s patterns no longer matched.
   - Fix: the full detail is now stored (capped at 2000 characters) and clipped only for display, after translation
     (`ui_view.clip_detail`).
   - Also added: English mappings for the `run_unified` step-failure wrappers.
   - Test: `tests/test_wait_detail_lang.py` checks VI and EN, in both the status JSON and the wait page.
5. **Not done: `/rubric` i18n — over the one-day limit, stopped as instructed.** Estimate: **1.5–2.5 person-days.**
   About 300–350 keys in each language:
   - ~172 visible strings across the 7 templates;
   - ~95 Vietnamese literals in `rubric_web.py`, 46 of them flash messages;
   - ~70 in the rubric modules: reasons, kinds, stream names, scan/LLM-error messages;
   - 31 function-help descriptions in `checker/rubric_function_help_2026-10-04.json`.

   On top of the keys:
   - a VI/EN switch, since these templates don't use the main page base;
   - an EN test that renders all 7 pages in their different states with the LLM stubbed.

   BACKLOG item 6 still applies.
6. **BACKLOG item 8:** `en.json` uses the Vietnamese step-state names as keys, and the 3 main templates compare against
   Vietnamese state values. Both go into the item-5 internal-value migration.

## Found along the way (not changed)

- **Ollama down shows a raw dict.** When Ollama isn't running, `content.message` on the result page is a raw Python dict
  (`{'steps': [...], ...}`), not a sentence. Described in `docs/LLM_RUBRIC_OUTPUT.md`.
- **Rubric section isn't translated.** In the EN UI the rubric section's backend texts stay Vietnamese (`header`, `how`,
  QĐ 2020 messages, the "chưa kiểm chứng" note, reasons, generated questions).
- **Tests read `.env`.** The tests read `.env`. When it sets `CITATION_REPLAY` / `CITATION_AI_REPLAY` / API keys (for
  example for the Docker demo), `tests/test_ai_comment.py` case c fails because it expects no AI replay and no key. The
  full run below blanks these four variables for the test process.

## Release 1.0.1

- **Test time limit raised (separate commit, owner's decision).** In `tests/test_lookup_breaker.py` case a, the
  total-outage limit went from 90 s to 120 s.
  - `docker build --target test .` failed twice with 87/88, on this limit alone (94.8 s and 95.0 s).
  - The same file also took over 90 s in a container on main/1.0.0 (91.8 s), so 3E didn't cause it. The run is mostly
    fixed waits (arXiv backoff 5 s + 15 s, rate limits).
- **Version bump.** `scripts/bump_version.py 1.0.1` updated VERSION, the Dockerfile and both compose files.
- **Image built, not committed.** `citation-checker:1.0.1` (also tagged `latest`) is 863 MB. It was saved to
  `dist/citation-checker-1.0.1.tar` in 40 s.

## Checks before the tag

| check | result |
|---|---|
| `tests/run_all.py`, one full run on the Windows host (four AI/lookup variables blanked, see above) | **88/88 files passed, 2323 s** |
| `docker build --target test .` (after the limit change) | **88/88 files passed, 965 s** |
| demo in a `citation-checker:1.0.1` container (replayed lookups and AI, no `.env`, no key) | **S̄ 65**, the same 10 statuses as before, in the same order (4 Verified, 3 Needs verification, 2 Fabricated, 1 Not found); AI replay flags 3 sentences; `app_version` 1.0.1; `config_hash` `c90492ca9d4a96d3` |
| UI in the container | home and result pages fully VI and EN. `/rubric` stays Vietnamese in both, since item 5 above wasn't done |

**Known version leftovers.** `docs/DOCKER.md`, `docs/CONFIGURATION.md` and the header comment of
`docker-compose.image.yml` still say 1.0.0. `bump_version.py` doesn't touch them, and the 1.0.0 measurements in
`DOCKER.md` describe that release.

## Ollama image pin (found after the checks, owner's decision)

Both compose files pinned `ollama/ollama:0.5.7`. That version can't pull `qwen3:4b-instruct`, the model `config/default.json` uses: Ollama answers 412 "requires a newer version of Ollama". So in Docker, the rubric step ended in `llm_error` ("model not found"), and the `ollama pull` step in `docs/DOCKER.md` failed. This has been the case since 1.0.0.

The pin is now `ollama/ollama:0.32.1`, the same version as the Windows Ollama used for `docs/LLM_RUBRIC_OUTPUT.md`. The app image and `dist/citation-checker-1.0.1.tar` are unchanged.

Checked with the 1.0.1 image stack plus the Ollama profile: after `ollama pull qwen3:4b-instruct`, the demo essay and `tests/fixtures/demo_rubric.xlsx` gave `content.status` `done`. The four rows match the Windows run: group counts 2/3/13/2, two content rows "không kiểm được" (5 questions each), and one oral-defence row. It took 1189 s on CPU.

## Before the 1.0.1 release (2026-11-18, owner's brief)

- **`docs/DOCKER.md`, new section "Speeding up the rubric step".**
  - a. Use the host Ollama: compose now reads `CITATION_OLLAMA_HOST` from `.env`, with `http://ollama:11434` as the
    default, and `app` has `extra_hosts: "host.docker.internal:host-gateway"` in both compose files.
  - b. A new `ollama-gpu` profile: the same image and volume, network alias `ollama`, and an NVIDIA device reservation.
  - Option a was tested on this machine: host Ollama 0.32.1 reached from a 1.0.1 container through
    `host.docker.internal`. Demo essay plus demo rubric, lookup and AI off, empty cache: **691 s**, against **1189 s**
    for the CPU container. The model was split about 47% CPU / 53% GPU on the laptop's 4 GB GPU. `content.status` was
    `done` with the same four rows. Only the number of questions on the motivation row differs between runs (3 here,
    5 on the CPU container): the CPU and GPU arithmetic produce slightly different LLM answers.
  - Option b: syntax only (`docker compose --profile ollama-gpu config`, both compose files). It was not run.
- **BACKLOG items 9–11:** the raw dict on `llm_error`; backend rubric texts that stay Vietnamese in the EN UI (folded
  into item 6); the Ollama reachability check that comes before the disk cache.
- **`RELEASE_NOTES_1.0.1.md` (new):** the Ollama fix and the speed-up options, plus the rest of 1.0.1.
- **1.0.0 → 1.0.1 in the docs:** README, `docs/DOCKER.md` (except the 1.0.0 measurements table),
  `docs/CONFIGURATION.md`, and the header comment of `docker-compose.image.yml`. Code comments starting with
  "1.0.0:" mark when something was introduced and are kept.
