# Citation and report-content checker (citation_checker)

![Upload Page](./assets/upload_page.png)

Upload a PDF on the home page `/` to get a **citation score**:
- the system splits out the reference list, looks up each source (CrossRef, arXiv, Google Scholar), and flags
  fabricated or not-found sources;
- optionally attach a rubric (PDF/XLSX/DOCX) to also check the content against it;
- an optional "AI comments – for reference (experimental)" feature. This only runs if you turn it on and confirm
  consent.

Results can be downloaded as JSON and as an **annotated PDF** (a copy of the submission, highlighted by each source's
status).

## Thesis results

![English result](./assets/in_text_support_en.png)
![Vietnamese result](./assets/in_text_support_vi.png)

This branch (`release/1.0`) only contains the application, tests, and self-authored data. The whole thesis-evaluation
side — frozen labels, run results (`runs/`), the CiteAudit comparison, the ablation study, measurement scripts,
prompts, change log — lives at:
- branch **`archive/thesis-2026-11-10`**;
- tag **`thesis-results-v1`** (same commit). Every figure in the thesis and the paper traces back to this tag.

The release's own change log is now kept under `docs/changes/`.
What the rubric part (local Ollama) and the AI comments (gpt-4o-mini) produce on the result page, step by step:
`docs/LLM_RUBRIC_OUTPUT.md`.

## Running it as a user (default)

```bash
python app.py
```

Open <http://127.0.0.1:5000>.

- Only the unified flow (`/`, `/run`, `/r/<job>`) and `/rubric` (advanced mode: review the rubric before using it)
  are available. `/check` redirects to `/`. The old/experimental pages (`/scan`, `/compliance…`, `/report…`,
  `/review…`) return 404, and the home page links to none of them.
- The server only listens on `127.0.0.1` and **debug mode is off**. To let another machine on the network reach it,
  set `APP_HOST=0.0.0.0` (at your own risk: there is no login).
- Checking content against a rubric needs Ollama running locally with the `qwen3:4b-instruct` model (`ollama serve`,
  `ollama pull qwen3:4b-instruct`). Without a rubric, Ollama is not needed.

## Running it with Docker (1.0.1)

```bash
docker compose build && docker compose up -d      # app (127.0.0.1:5000) + MongoDB; add --profile ollama for Ollama
```

Or use the prebuilt image (`docker load -i citation-checker-1.0.1.tar`, then
`docker compose -f docker-compose.image.yml up -d`). Details, machine requirements, and how to wipe data:
`docs/DOCKER.md`. Version: the `VERSION` file.

## Configuration

Three layers: `config/default.json` (defaults, tracked in git) < `config/local.json` (per-machine, not committed) <
environment variables / `.env` (secrets). Templates: `config/local.example.json`, `.env.example`. Full key reference:
`docs/CONFIGURATION.md`. A missing key turns its feature off, with the reason shown on the page; on startup the
application prints a configuration summary (secrets are reported only as present/absent).

## Running the demo

The demo essay `tests/fixtures/demo_essay.pdf` has **self-authored** content (built with
`python tests/build_demo_essay.py`):
- 10 references: 5 real, 3 fabricated, 1 with the wrong author and year, 1 tagged with another paper's DOI;
- 3 sentences deliberately missing a citation.

The demo runs **with no network access and no keys needed**: source lookups and AI comments are replayed from
recorded real responses.

```bash
# Git Bash
CITATION_REPLAY=tests/fixtures/demo_essay_responses.json \
CITATION_AI_REPLAY=tests/fixtures/demo_essay_ai_responses.json python app.py
```

```powershell
# PowerShell
$env:CITATION_REPLAY="tests/fixtures/demo_essay_responses.json"
$env:CITATION_AI_REPLAY="tests/fixtures/demo_essay_ai_responses.json"
python app.py
```

Open <http://127.0.0.1:5000>, choose `tests/fixtures/demo_essay.pdf`, keep "Look up sources online" checked, turn on
"Use an external AI service" and tick "I agree", then press **Check**. Expected result:
- citation score **65**;
- Fabricated 2, Not found 1, Needs verification 3, Verified 4;
- AI correctly flags **3 sentences** missing a citation, highlighted in purple on the annotated PDF.

The result page states clearly that this is a replayed AI response and nothing was sent out.

**Replay makes the result repeatable**: with `CITATION_REPLAY` every lookup is served from the recorded file, so the
same essay always gives the same verdicts and score (an unrecorded lookup fails and the entry is "Unverifiable"). A
real lookup can differ — the sources change over time, and without `SERPAPI_KEY` Google Scholar is not searched at
all: the demo's Russell & Norvig (2010) book then matches only a same-titled 1996 CrossRef book review and becomes
"Needs verification" instead of "Verified" (score 64 instead of 65). See also `docs/DOCKER.md`.

To run against the real services (drop the two replay variables), set keys in `.env`:

| Variable | Needed for |
|---|---|
| `SERPAPI_KEY` | searching Google Scholar (without it, only CrossRef and arXiv are searched — **this can change verdicts**: e.g. Russell & Norvig (2010) is Verified with Google Scholar, Needs verification without it) |
| `OPENAI_API_KEY` | "AI comments" (OpenAI `gpt-4o-mini`); without it, this step is skipped with a reason shown |
| `CONTACT_EMAIL` | a real email so CrossRef places requests in its "polite pool" (faster) |
| `MONGODB_URI` | caches lookup results (default `mongodb://localhost:27017`); without Mongo it still runs, just without caching |

MongoDB for the lookup cache (optional) via Docker:

```bash
docker run -d --name citation-checker-mongo -p 27017:27017 -v citation-checker-mongo-data:/data/db mongo:7   # first time
docker start citation-checker-mongo                                                                        # later runs
```

## Privacy

**Data sent out, and when:**
- Source lookup (on by default, can be turned off on the upload page):
  - only the bibliographic fields of each reference-list entry (title, first author's surname, year, DOI/URL) are
    sent to CrossRef, arXiv, and Google Scholar via SerpApi if a key is set;
  - DOI/URL links are opened to check they still work;
  - **the essay's content is never sent**;
  - with lookup off, there are no network requests at all, and every source is marked "Unverifiable".
- "Use an external AI service" (off by default):
  - only when you turn it on **and** tick "I agree" (the server re-checks this, not just the browser), the full text
    of the content sections (up to 60,000 characters) is sent to OpenAI `gpt-4o-mini`;
  - the result page records when this happened and which model was used;
  - if either condition is missing, nothing is sent.
- The rubric and rubric-based content check run **locally** (Ollama on this machine).
- The sentence-matching model (SBERT `all-MiniLM-L6-v2`) is only downloaded the first time, if the machine doesn't
  already have it.

**Data kept on disk:**
- The uploaded essay and rubric files are **deleted as soon as the check finishes**.
- The result (`result.json`) and the annotated PDF live in that check's job folder (`uploads/unified/<job>/`) and
  **delete themselves after 24 hours**. Cleanup runs on startup, whenever a new check starts, and once an hour in a
  background thread.
- The "Delete this result" button on the result page deletes that whole folder immediately.
- AI comments:
  - are never written to `.audit_cache`;
  - the temporary file sent out lives in that check's job folder and is deleted once the step finishes;
  - the log only records the call count, token count, timing, and error codes — never the request or response content.
- In user mode, no essay content is written to `logs/` or `output/`.

## LAB mode (development)

```bash
CITATION_LAB=1 python app.py                  # every route: /scan, /compliance, /report, /review, /check
CITATION_LAB=1 FLASK_DEBUG=1 python app.py    # plus the Flask debugger — on your own machine ONLY
```

PowerShell: `$env:CITATION_LAB="1"; python app.py`.

- `/scan` is the old citation-checking page:
  - logs every run to `logs/`;
  - only saves the Markdown and the split-out entries to `output/` when `CITATION_SCAN_ARCHIVE=1` is also set.
- `/report` (AES-criteria grading) and `/review` are the **old flow**, kept for measurement. The content-lane audit
  calls OpenAI `gpt-4o-mini` and needs `OPENAI_API_KEY`.
- `/compliance` checks formatting against QĐ 2020 (the Vietnamese university thesis-formatting regulation); `/check`
  is the one-step flow that came before the unified UI.
- `FLASK_DEBUG=1` only has an effect when `CITATION_LAB=1`.
- The thesis's hand-labeling pages (the 2D-1 / 2D-6 / 2C-5 queues, `/verify2e`, blind grading on `/review`) are not in
  this release; see the `archive/thesis-2026-11-10` branch.

## Tests

All tests live in `tests/`; self-authored fixtures and the demo's recorded lookup/AI responses are in
`tests/fixtures/`. Run the whole suite, one process per file, under `tests/net_guard` (blocks every connection
outside this machine):

```bash
python tests/run_all.py                    # prints one line per file plus a summary; exit code 1 if any file failed
python tests/run_all.py --out results.txt  # also write the results to a file
python tests/run_all.py tests/test_end_to_end.py tests/test_user_mode.py   # run just a few files
```

On the development machine the project's Python is the conda environment `citation-checker`:
`C:\Anaconda\envs\citation-checker\python.exe` (the `python` on PATH there is the Windows Store stub, which does not
run). For example, from Git Bash: `/c/Anaconda/envs/citation-checker/python.exe tests/run_all.py`.

No environment variables are needed: `run_all.py` sets UTF-8 output for itself and for each test process (no
`PYTHONIOENCODING` to set by hand); tests that open experimental or measurement pages set `CITATION_LAB=1`
themselves, and use a temporary upload directory (nothing is written to `uploads/`). Some files self-SKIP (exit 0,
print why) when a precondition is missing, e.g. needing MongoDB.

## Pre-commit check: keep real essay content out of the repo

The repo contains no real essay content (student theses/reports). Old measurement files with sentences from real
essays have been untracked (they stay on disk, listed in `.gitignore`). History has not been rewritten.
`tests/check_staged_private.py` blocks commits containing sentences from real essays:

```bash
python tests/check_staged_private.py --build [real_essay.md ...]   # one-time: build LOCAL sample sentences (gitignored)
python tests/check_staged_private.py                                # scan staged files; a match -> error, exit code 1
```

By default, sample sentences come from real essays on this machine (`eval_scratch/judge*/docs/*.txt`,
`eval_scratch/baocao2.md`, both gitignored), plus any extra `.txt`/`.md` files you pass in. On a machine without
these files, it just prints a warning (`--strict`: exit code 2).
`tests/private_probes_allow.json` only holds hashes of sample sentences that are public text (reference-list entries
from published work, sample sentences from the formatting regulation) — it contains no actual text.

Installing it as a git pre-commit hook (Git Bash; on Windows, use your environment's actual Python path):

```bash
cat > .git/hooks/pre-commit <<'HOOK'
#!/bin/sh
python tests/check_staged_private.py || exit 1
HOOK
chmod +x .git/hooks/pre-commit
```

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `CITATION_LAB` | unset (user mode) | `1` = development mode, every route is enabled |
| `FLASK_DEBUG` | unset | `1` + `CITATION_LAB=1` = turn on the debugger |
| `APP_HOST` | `127.0.0.1` | address the server listens on |
| `APP_SECRET_KEY` | random on every startup (a warning is printed) | Flask session key; set a fixed value so sessions/flash messages survive a restart |
| `SERPAPI_KEY` | — | search Google Scholar |
| `OPENAI_API_KEY` | — | "AI comments" (unified flow, requires consent); the `/report`, `/review` audit (LAB) |
| `CONTACT_EMAIL` | — | email for CrossRef's "polite pool" |
| `MONGODB_URI` | `mongodb://localhost:27017` | caches lookup results |
| `CITATION_REPLAY` | — | a recorded lookup-response file: replay lookups instead of calling the network (demo, tests) |
| `CITATION_AI_REPLAY` | — | a recorded AI-response file: replay AI comments, no key needed, nothing sent out |
| `CITATION_SCAN_ARCHIVE` | unset | `1` + `CITATION_LAB=1` = `/scan` saves the Markdown and split entries to `output/` |
