# syntax=docker/dockerfile:1
# citation-checker — a multi-stage image. See docs/DOCKER.md.
#   docker build --target test .                   # test stage: runs the whole tests/run_all.py under net_guard
#   docker compose build && docker compose up      # runtime stage
# Version: the VERSION file is the single source; ARG VERSION below and the compose files must match
# (tests/test_version.py checks this, scripts/bump_version.py updates it).
ARG PYTHON_IMAGE=python:3.11.15-slim-bookworm

# ---------- base: Python + pinned packages + the SBERT model (needed for sentence matching, loaded offline) ----------
FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf TOKENIZERS_PARALLELISM=false
WORKDIR /app
# git: requirements.txt pins minicheck to a GitHub commit (the package isn't on PyPI)
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
# CPU build of torch (requirements.txt doesn't pin torch; sentence-transformers / minicheck pull it in) — much smaller than the CUDA build.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0 \
 && pip install -r requirements.txt
# Data pre-downloaded at build time (no network needed at runtime): the SBERT model; NLTK's punkt / punkt_tab
# sentence splitter (minicheck looks for tokenizers/punkt right at import time, and tries to fetch it from GitHub if missing).
ENV NLTK_DATA=/opt/nltk_data
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')" \
 && python -c "import nltk; [nltk.download(r, download_dir='/opt/nltk_data', quiet=True) for r in ('punkt', 'punkt_tab')]" \
 && chmod -R a+rX /opt/hf /opt/nltk_data

# ---------- test: all code + tests; the build fails if any test fails ----------
FROM base AS test
# Font for building the PDF fixtures: Liberation 2 (metrically compatible with Times New Roman / Arial, FULL
# Vietnamese diacritic coverage — the fonts-liberation 1.x package is missing some, e.g. Ụ/Ệ/Ả/ạ/ế…). A byte-for-byte
# compare against the committed fixtures needs the exact Windows font, so that test self-SKIPs here
# (tests/test_fixtures_match_builder.py).
RUN apt-get update && apt-get install -y --no-install-recommends fonts-liberation2 && rm -rf /var/lib/apt/lists/*
ENV CITATION_FIXTURE_FONTS=/usr/share/fonts/truetype/liberation2
COPY . .
RUN python tests/run_all.py

# ---------- runtime: only product code + static assets + the self-authored demo; runs as a non-root user ----------
FROM base AS runtime
ARG VERSION=1.2.0
LABEL org.opencontainers.image.title="citation-checker" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.description="Citation and report-content checker" \
      org.opencontainers.image.source="https://github.com/DangBK1412/AES-Hallucination-Detector"
# /app is owned by user app (non-recursive; files copied in use --chown) so the app can create its own
# output/, logs/, feedback/, .audit_cache/
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app \
 && mkdir -p /data/uploads && chown -R app:app /data && chown app:app /app
COPY --chown=app:app *.py *.md VERSION ./
COPY --chown=app:app config/default.json config/local.example.json config/in_text_support_calibration.json ./config/
COPY --chown=app:app checker/ ./checker/
COPY --chown=app:app pipeline5/ ./pipeline5/
COPY --chown=app:app hallucination_checker/check_minicheck.py ./hallucination_checker/
COPY --chown=app:app static/ ./static/
COPY --chown=app:app templates/ ./templates/
COPY --chown=app:app docs/ ./docs/
# Self-authored demo (lookup/AI replay): CITATION_REPLAY=/app/demo/demo_essay_responses.json ...
COPY --chown=app:app tests/fixtures/demo_essay.pdf tests/fixtures/demo_essay_responses.json tests/fixtures/demo_essay_ai_responses.json ./demo/
USER app
ENV APP_HOST=0.0.0.0 APP_PORT=5000 CITATION_UPLOAD_DIR=/data/uploads
VOLUME ["/data/uploads"]
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:5000/', timeout=4).status == 200 else 1)"
CMD ["python", "serve.py"]
