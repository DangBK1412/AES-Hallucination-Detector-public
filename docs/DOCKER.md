# Docker — citation-checker 1.0.1

## Requirements
- Docker Desktop (Windows / macOS) or Docker Engine with Compose v2.24+ (Linux).
- About **4 GB** of free disk for the app image (`citation-checker:1.0.1` is **3.47 GB**: Python, CPU-only PyTorch,
  SBERT sentence model), plus MongoDB and, if used, Ollama and its model.
- RAM: 4 GB or more for the app. Ollama with `qwen3:4b-instruct` needs about 4–6 GB more.
- Network: needed to build the image and for online source lookup. Lookup-off mode and the replayed demo need no
  network.

## Option 1 — build from source
```bash
cp .env.example .env              # (optional) fill in OPENAI_API_KEY, SERPAPI_KEY, CONTACT_EMAIL ...
docker compose build              # build the runtime stage
docker compose up -d              # app (port 127.0.0.1:5000) + mongo
docker compose --profile ollama up -d   # (optional) add Ollama for rubric-based content checking
docker compose exec ollama ollama pull qwen3:4b-instruct   # first time only
```
Run the test suite inside a container (the `test` stage; the build fails if any test fails):
```bash
docker build --target test .
```

## Option 2 — prebuilt image (no source needed)
Whoever builds it exports the image:
```bash
docker save citation-checker:1.0.1 citation-checker:latest -o dist/citation-checker-1.0.1.tar
```
Users only need the `.tar` file, `docker-compose.image.yml`, and (optionally) `.env`:
```bash
docker load -i citation-checker-1.0.1.tar
docker compose -f docker-compose.image.yml up -d
```
Publishing to GitHub Container Registry (as a private package) — **instructions only**, not done yet:
```bash
echo $GITHUB_TOKEN | docker login ghcr.io -u <username> --password-stdin   # token needs write:packages scope
docker tag citation-checker:1.0.1 ghcr.io/<username>/citation-checker:1.0.1
docker push ghcr.io/<username>/citation-checker:1.0.1
# on GitHub: Packages -> citation-checker -> Package settings -> Change visibility: Private
```

## Opening the page, running the demo
- Open <http://127.0.0.1:5000>. The footer shows the version; on the result page it is in the "⋯" menu.
- The self-authored demo ships in the image under `/app/demo/`. To run the replayed demo (no network, no keys
  needed), add to `.env`:
  ```
  CITATION_REPLAY=/app/demo/demo_essay_responses.json
  CITATION_AI_REPLAY=/app/demo/demo_essay_ai_responses.json
  ```
  Copy the demo essay out with `docker compose cp app:/app/demo/demo_essay.pdf .`, then upload it. Expected result:
  citation score **65**; 4 Verified, 3 Needs verification, 1 Not found, 2 Fabricated.
- With online lookup turned off (uncheck it on the upload page), there are no network requests at all; every source
  is marked "Unverifiable".

## Replayed demo vs real lookup (1.2.0)
- **Replay = repeatable.** With `CITATION_REPLAY` set, every source lookup is served from the recorded file and nothing
  is sent out; the same essay always gives the same verdicts and score. A lookup that is not in the file fails like a
  network error (the entry becomes "Unverifiable"). The variable can also be given for one start only:
  ```
  CITATION_REPLAY=/app/demo/demo_essay_responses.json docker compose up -d
  ```
  (Git Bash on Windows rewrites a value starting with `/` into a Windows path: prefix the command with
  `MSYS_NO_PATHCONV=1`, or put the line in `.env`.)
- **A real lookup can give different verdicts**, because the sources answer differently over time and because
  **`SERPAPI_KEY` decides whether Google Scholar is searched at all**. Example, the book «Russell & Norvig (2010).
  Artificial intelligence: A modern approach» of the demos: with Google Scholar (the recorded demo) it is matched to
  the book → **Verified**; without `SERPAPI_KEY` only CrossRef is searched, whose same-titled record is a 1996 book
  review → "same title, different document type" → **Needs verification** (on the in-text demo: citation score 64
  instead of 65, 7/10 to review instead of 6/10). Set `SERPAPI_KEY` (and a real `CONTACT_EMAIL`) in `.env` for real
  lookups, or use the replay for a result that can be repeated.

## Speeding up the rubric step
The `ollama` profile runs Ollama inside a container **on the CPU**, so the rubric step is slow. The demo essay with the
4-row demo rubric took **1189 s** there. A GPU helps a lot. There are two ways to give Ollama a GPU:

**a. Use the Ollama installed on the host** (for example Ollama for Windows/macOS/Linux with its own GPU support).
1. On the host: install Ollama, run `ollama pull qwen3:4b-instruct`, and keep it running.
2. In `.env`: `CITATION_OLLAMA_HOST=http://host.docker.internal:11434`.
3. Start **without** an Ollama profile: `docker compose up -d` (image variant:
   `docker compose -f docker-compose.image.yml up -d`). If the stack is already running, add `--force-recreate`,
   because environment variables are read when the container is created.
- **Linux (Docker Engine):** `host.docker.internal` only exists with the `extra_hosts:
  "host.docker.internal:host-gateway"` line, which both compose files already have for the `app` service. The host
  Ollama must also listen on more than `127.0.0.1`, for example with `OLLAMA_HOST=0.0.0.0` in its service settings.
  Docker Desktop (Windows/macOS) reaches a host Ollama that listens on `127.0.0.1` without that.
- Check from the container: `docker compose exec app python -c "import urllib.request;
  print(urllib.request.urlopen('http://host.docker.internal:11434/api/version').read())"`.
- Don't leave `CITATION_OLLAMA_HOST=http://127.0.0.1:11434` in the `.env` that compose reads. That value is meant for
  running the app directly on the host, and inside a container `127.0.0.1` is the container itself.

**b. Give the Ollama container a GPU** (NVIDIA only): use the `ollama-gpu` profile **instead of** `ollama`. It is the
same Ollama image and model volume, reachable at the same address `http://ollama:11434`, with
`deploy.resources.reservations.devices` (driver `nvidia`, all GPUs).
```bash
docker compose --profile ollama-gpu up -d
docker compose exec ollama-gpu ollama pull qwen3:4b-instruct   # first time only (the volume is shared with "ollama")
```
- Requirements: Linux needs the NVIDIA driver plus the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).
  Windows needs Docker Desktop with the WSL2 backend and a current NVIDIA driver. Without these, the container fails to
  start with a "could not select device driver" error.
- Only the syntax of this profile was checked for 1.0.1 (`docker compose --profile ollama-gpu config`). It was not run
  on a GPU machine.

Measured on Windows 11 + Docker Desktop 29.1.3 (laptop, 4 GB NVIDIA GPU), demo essay plus the demo rubric
`tests/fixtures/demo_rubric.xlsx`, online lookup and AI off, empty answer cache:

| Ollama | time |
|---|---|
| `ollama` profile (container, CPU) | 1189 s |
| a. host Ollama 0.32.1 through `host.docker.internal` (model split about 47% CPU / 53% GPU) | 691 s |

## Configuration and keys
- The image only contains `config/default.json`. It has **no** `.env`, no `config/local.json`, no `uploads/`, and no
  keys.
- Pass keys (`OPENAI_API_KEY`, `SERPAPI_KEY`, `APP_SECRET_KEY`) through an `.env` file (declared as `env_file`,
  optional), or with `docker run --env-file .env ...`. Without `.env` the app still runs; features that need a key
  turn themselves off, with the reason shown on the page.
- For a layer-2 config: create `config/local.json`, then uncomment the matching mount line in the compose file
  (`./config/local.json:/app/config/local.json:ro`).
- Compose already sets `MONGODB_URI=mongodb://mongo:27017` and `CITATION_OLLAMA_HOST=http://ollama:11434` (service
  names on the compose network). `CITATION_OLLAMA_HOST` can be overridden from `.env` (see "Speeding up the rubric
  step"). Full key reference: `docs/CONFIGURATION.md`.
- On startup, the container prints a configuration summary (`docker compose logs app`). Secrets are only reported as
  present/absent.

## The MiniCheck model (not in the image)
The MiniCheck weights (RoBERTa-Large, over 1 GB) are **not** in the image. They are only needed for the legacy
`/report` and `/review` flow (LAB mode); the main `/` flow doesn't use them. If you need them, mount a pre-downloaded
folder:
```yaml
    volumes:
      - ./hallucination_checker/ckpts:/app/hallucination_checker/ckpts
```
That folder must contain `models--lytang--MiniCheck-RoBERTa-Large/` (download it on another machine with network
access the first time, or skip the mount and let the container download it itself when it has network access).

## Data and how to remove it
| volume | holds | remove with |
|---|---|---|
| `app-uploads` | per-check results, the annotated PDF (self-deletes after 24 h) | `docker volume rm citation-checker_app-uploads` |
| `app-rubrics` | rubrics reviewed and saved on `/rubric` | `docker volume rm citation-checker_app-rubrics` |
| `mongo-data` | the lookup-result cache | `docker volume rm citation-checker_mongo-data` |
| `ollama-models` | Ollama's models | `docker volume rm citation-checker_ollama-models` |

Remove everything (containers, network, volumes): `docker compose down -v` (image variant:
`docker compose -f docker-compose.image.yml down -v`). Remove the image:
`docker image rm citation-checker:1.0.1 citation-checker:latest`.

## Bumping the version
1. `python scripts/bump_version.py 1.0.1`: writes the `VERSION` file (the single source) and syncs `ARG VERSION` in
   `Dockerfile`, the image tag, and `args.VERSION` in both compose files. `tests/test_version.py` checks that these
   all match.
2. Write a change log entry under `docs/changes/`, then run `python tests/run_all.py` and
   `docker build --target test .`.
3. `docker compose build`, also tag `latest`, export the `.tar`, and create the git tag `vX.Y.Z`.
- The version appears on the page footer, in the result JSON (`run.app_version`), and in the image label
  `org.opencontainers.image.version` (`docker inspect citation-checker:1.0.1`).

## Measurements (release 1.0.0)
Measured on Windows 11 + Docker Desktop 29.1.3, 2026-11-12:

| | value |
|---|---|
| image `citation-checker:1.0.0` (runtime) | 3.45 GB (base Python + CPU PyTorch + packages: 3.33 GB) |
| `dist/citation-checker-1.0.0.tar` | 818 MB; `docker save` 63 s, `docker load` 57 s |
| first `base` stage build (packages, CPU PyTorch, SBERT model, NLTK) | 482 s |
| `runtime` stage build with `base` already cached | about 10 s |
| `docker build --target test .` (86 test files in the container) | 1,061 s; 86/86 passed, 7 self-skipped with a reason |
| container ready (HEALTHCHECK `healthy`) | under 80 s |
| replayed demo (S̄ 65, 10 statuses) | 4–7 s |

**Git Bash on Windows:** Git Bash rewrites environment-variable paths starting with `/` (e.g. `/app/demo/...` becomes
`C:/Program Files/Git/app/demo/...`) before handing them to `docker`. Set such variables in `.env` instead, or run
the command with `MSYS2_ENV_CONV_EXCL='*' MSYS_NO_PATHCONV=1`. PowerShell and cmd don't have this problem.
