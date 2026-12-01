# citation-checker 1.0.1 — release notes

Released on top of 1.0.0 (tag `v1.0.0`). Scores and verdicts don't change: the configuration is the same as 1.0.0
(`config_hash` `c90492ca9d4a96d3`), and the self-authored demo still gives S̄ 65 with the same 10 statuses.
Change logs with all details: `docs/changes/2026-11-13_english_round2.md`, `docs/changes/2026-11-13_english_identifiers.md`,
`docs/changes/2026-11-15_english_round3.md`.

## Fixed
- **Docker: the rubric step didn't work since 1.0.0.** Both compose files pinned `ollama/ollama:0.5.7`, which is too old
  to pull the configured model `qwen3:4b-instruct` (Ollama answers 412 "requires a newer version"). The rubric step
  therefore always ended in `llm_error` ("model not found"). The pin is now **`ollama/ollama:0.32.1`**. After upgrading,
  pull the model once: `docker compose exec ollama ollama pull qwen3:4b-instruct`.
- **EN wait page:** a long step-error detail was cut to 160 characters before translation, so it stayed Vietnamese.
  It is now translated first, then shortened. Covered by `tests/test_wait_detail_lang.py` (VI and EN).

## New
- **Faster rubric step in Docker** (`docs/DOCKER.md`, "Speeding up the rubric step"):
  - **a.** Use the Ollama installed on the host (with its GPU): set `CITATION_OLLAMA_HOST=http://host.docker.internal:11434`
    in `.env` and don't enable an Ollama profile. `CITATION_OLLAMA_HOST` can now be overridden from `.env`, and the
    `app` service has `extra_hosts: "host.docker.internal:host-gateway"` so this also works on Linux Docker Engine.
  - **b.** The new `ollama-gpu` profile gives the Ollama container an NVIDIA GPU (needs the NVIDIA Container Toolkit,
    or Docker Desktop with WSL2). Use it instead of the `ollama` profile.
  - Demo essay plus demo rubric on the test laptop: 1189 s with the CPU container, 691 s with option a.
- **`docs/LLM_RUBRIC_OUTPUT.md`:** what the rubric part (local Ollama) and the AI comments (gpt-4o-mini) produce, step by
  step, with VI/EN screenshots, failure behavior, and where each field appears.

## Changed
- **English codebase:** docs, comments, docstrings, log and printed text, test messages and config notes are in English.
  Vietnamese doc file names and the main UI's CSS/HTML/JS identifiers were renamed to English (old → new tables in
  `docs/changes/2026-11-13_english_identifiers.md`). The two JS files are now `static/result.js` and
  `static/result_pdf.mjs`. Product behavior and the Vietnamese UI texts are unchanged.
- Removed stale root docs (`pipeline_docs.md`, `citation_quality_score_summary.md`); they remain on the
  `archive/thesis-2026-11-10` branch.
- `tests/test_lookup_breaker.py`: the total-outage time limit went from 90 s to 120 s. The test only just fitted at 90 s
  (88.7 s on the host, 91.7–95.0 s in the Docker test stage, also on 1.0.0).

## Upgrading
- Image variant: `docker load -i citation-checker-1.0.1.tar`, take the new `docker-compose.image.yml`, then
  `docker compose -f docker-compose.image.yml up -d --force-recreate` (add `--profile ollama` or `--profile ollama-gpu`
  if you use the rubric step).
- Build variant: `git pull`, then `docker compose build && docker compose up -d --force-recreate`.
- Volumes (results, saved rubrics, lookup cache, models) are kept.
- If your `.env` has `CITATION_OLLAMA_HOST=http://127.0.0.1:11434` (for running directly on the host), remove it or
  change it for Docker. Compose now reads it, and `127.0.0.1` inside a container is the container itself.

## Known issues (`docs/changes/BACKLOG.md`)
- When the rubric step fails with `llm_error`, the result page shows a raw Python dict instead of a sentence (item 9).
- In the EN UI, the texts the backend generates for the rubric section stay Vietnamese (item 10). The `/rubric`
  review pages are Vietnamese only (item 6).
- The rubric step needs a reachable Ollama even when every answer is already in the disk cache (item 11).
