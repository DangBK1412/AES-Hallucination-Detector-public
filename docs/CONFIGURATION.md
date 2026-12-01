# Configuration — citation-checker 1.0.1

## Three layers

| layer | where | in git | for |
|---|---|---|---|
| 1 | `config/default.json` | yes | every non-secret setting; values = behaviour of release 1.0.0, unchanged in 1.0.1 (same `config_hash`) |
| 2 | `config/local.json` (template: `config/local.example.json`) | **no** | per-machine overrides; list only the keys you change |
| 3 | environment variables or a `.env` file (template: `.env.example`) | **no** | secrets and values that differ between machines |

- **Precedence:** default < local < environment. A later layer overrides an earlier one **key by key**.
- **Single reader:** `checker/config.py` (`config.get("lookup.request_timeout_s")`, `config.secret("OPENAI_API_KEY")`).
- **Validation on read:** a wrong type, an unknown key, a secret inside a JSON file, or broken JSON all stop start-up
  with a clear error that names the file, the key, and the expected type.
- **Secrets are layer 3 only:** `OPENAI_API_KEY`, `SERPAPI_KEY`, `APP_SECRET_KEY`.
  - On startup, the application prints a configuration summary. Each secret is reported only as **present / absent**,
    its value is never printed.
- **A missing key turns its feature off, with the reason shown on the upload page:**
  - no `OPENAI_API_KEY` (and no AI replay file): the "AI comments" option is hidden;
  - no `SERPAPI_KEY`: the page says "Google Scholar is off", and only CrossRef and arXiv are searched.
- **The result JSON** records `run.app_version` (from the `VERSION` file) and `run.config_hash` (16 hex characters).
  `config_hash` is a hash of `lookup.sources`, `verdict_rules`, and `score` — the parts that affect verdicts and
  scores. The same `config_hash` means the same grading rules.
- **`verdict_rules` and `score`:** changing their values means results no longer match the thesis (tag
  `thesis-results-v1`).
  - The default configuration's `config_hash` is `b68fb5c614a144c9` (1.1). Release 1.1 adds new rules as NEW keys
    (`checker/config.V2_RULE_KEYS`) and leaves the thesis values as they were: without those keys the hash is still the
    thesis's `c90492ca9d4a96d3` (`tests/test_thesis_constants.py` checks both).

## Key reference

| key | default | environment variable (layer 3) | meaning |
|---|---|---|---|
| `app.host` | `"127.0.0.1"` | `APP_HOST` | address the server listens on; `0.0.0.0` = reachable from other machines on the network (no login) |
| `app.port` | `5000` | `APP_PORT` | port |
| `app.upload_dir` | `""` (= `uploads/`) | `CITATION_UPLOAD_DIR` | upload directory and per-check results |
| `app.max_upload_mb` | `20` | — | maximum upload size (MB) |
| `app.result_ttl_hours` | `24` | — | results and the annotated PDF delete themselves after this many hours |
| `app.cleanup_interval_s` | `3600` | — | background cleanup interval (seconds) |
| `app.lab_mode` | `false` | `CITATION_LAB` (`1`/`0`) | development mode: enables `/scan`, `/compliance`, `/report`, `/review`, `/check` |
| `app.flask_debug` | `false` | `FLASK_DEBUG` | Flask debugger; only takes effect with `app.lab_mode`, personal machines only |
| `app.scan_archive` | `false` | `CITATION_SCAN_ARCHIVE` | `/scan` (LAB) saves the Markdown and split entries to `output/` |
| `lookup.sources` | `["CrossRef","arXiv","Google Scholar"]` | — | the list the connection tracker watches for an "early stop" when every source is down. Does **not** switch individual sources on/off: Scholar only runs when `SERPAPI_KEY` is set |
| `lookup.crossref_api` | `"https://api.crossref.org/works"` | — | CrossRef endpoint |
| `lookup.arxiv_api` | `"https://export.arxiv.org/api/query"` | — | arXiv endpoint (1.1: https; the http URL only answers 301, so each call cost two requests) |
| `lookup.serpapi_endpoint` | `"https://serpapi.com/search"` | — | SerpApi endpoint (Google Scholar) |
| `lookup.request_timeout_s` | `8` | — | timeout per CrossRef request / link check (seconds) |
| `lookup.arxiv_request_timeout_s` | `30` | — | timeout per arXiv request |
| `lookup.arxiv_backoff_s` | `[5.0, 15.0]` | — | wait time before an arXiv retry |
| `lookup.serpapi_timeout_s` | `10` | — | timeout per SerpApi request |
| `lookup.arxiv_min_interval_s` | `3.0` | — | minimum spacing between two arXiv requests (arXiv's terms of use) |
| `lookup.serpapi_min_interval_s` | `1.0` | — | minimum spacing between two SerpApi requests |
| `lookup.doi_org_min_interval_s` | `0.5` | — | minimum spacing between two doi.org requests |
| `lookup.max_consecutive_failures` | `3` | — | this many consecutive failures from one source marks it unavailable for the rest of the check |
| `lookup.breaker_reopen_after_s` | `90.0` | — | (1.1) after this many seconds a tripped source gets one trial request; success reopens it |
| `lookup.breaker_max_trials` | `3` | — | (1.1) at most this many failed trial requests per source per check; then it stays tripped until the final pass |
| `lookup.final_retry` | `true` | — | (1.1) one final pass over the entries left "Unverifiable" because a source failed: a source that answered earlier in the check gets one more trial, then those entries are looked up again |
| `lookup.contact_email` | `"your_email@example.com"` | `CONTACT_EMAIL` | a real email so CrossRef places requests in its "polite pool" (faster); the placeholder value means "not set" |
| `lookup.cache_collection` | `"citation_search_cache"` | `CITATION_CACHE_COLLECTION` | the MongoDB collection for the lookup cache |
| `lookup.replay_file` | `""` | `CITATION_REPLAY` | a recorded lookup-response file: replay instead of calling the network (demo, tests) |
| `lookup.ai_replay_file` | `""` | `CITATION_AI_REPLAY` | a recorded AI-response file: replay, no key needed (demo, tests) |
| `mongo.uri` | `"mongodb://localhost:27017"` | `MONGODB_URI` | MongoDB for the lookup cache; if it can't connect the app still runs, just without caching. A URI with a password belongs in layer 3 only |
| `mongo.db_name` | `"citation_checker"` | — | database name |
| `sbert.model` | `"all-MiniLM-L6-v2"` | — | the sentence-matching model (loaded from the local cache; downloaded the first time if missing) |
| `ollama.host` | `"http://127.0.0.1:11434"` | `CITATION_OLLAMA_HOST` | the Ollama server URL the app calls. **Do not** use `OLLAMA_HOST` (that is Ollama's own listen address) |
| `ollama.model` | `"qwen3:4b-instruct"` | — | the local model used to read a rubric |
| `ollama.timeout_s` | `900` | — | timeout per Ollama call |
| `ollama.num_ctx` | `10240` | — | context length (see `ollama_config.py`) |
| `ollama.seed` | `42` | — | a fixed seed (reproducible results) |
| `ai_comment.model` | `"gpt-4o-mini"` | — | the OpenAI model for "AI comments" |
| `ai_comment.max_chars` | `60000` | — | maximum content characters sent |
| `ai_comment.total_timeout_s` | `300` | — | total time budget for the whole step |
| `ai_comment.request_timeout_s` | `60` | — | timeout per request |
| `ai_comment.max_workers` | `8` | — | number of concurrent requests |
| `ai_comment.chunk_words` | `400` | — | words per chunk sent |
| `verdict_rules.fuzzy_threshold` | `85.0` | — | title-match threshold (%) |
| `verdict_rules.needs_verification_threshold` | `60.0` | — | below the match threshold but at or above this one → "Needs verification" |
| `verdict_rules.semantic_threshold` | `0.55` | — | semantic-match threshold (noted only, never lowers a verdict) |
| `verdict_rules.author_fuzzy_min` | `90` | — | minimum similarity to treat two author surnames as the same |
| `verdict_rules.year_tolerance` | `1` | — | maximum year difference still counted as a match |
| `verdict_rules.record_missing_author` | `true` | — | (1.1) a title-matching record with no author is not enough for "Verified": year matches → "Doubtful", no year either → "Needs verification" (an entry whose own author is an organization is unchanged) |
| `score.existence_scores` | `{"NOT_FOUND": 0.3}` | — | the "existence" component's score for each status (overrides the built-in table) |
| `score.criteria` | existence 0.35, completeness 0.20, format 0.15, semantic 0.30 (all enabled) | — | the weights of the four components of each source's score |

Secrets (layer 3 only): `OPENAI_API_KEY` ("AI comments"), `SERPAPI_KEY` (Google Scholar), `APP_SECRET_KEY` (Flask
session key; generated randomly on each startup if not set). Another variable: `CITATION_CONFIG_LOCAL` (a path to use
instead of `config/local.json`).
