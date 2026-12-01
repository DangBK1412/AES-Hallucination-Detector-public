# -*- coding: utf-8 -*-
"""1.0.0: the 3-layer configuration (checker/config.py). Runs under net_guard: python tests/run_all.py tests/test_config.py
  a. override order: config/default.json < config/local.json < environment variables; default values = release 1.0's behavior
  b. a wrong value -> a ConfigError naming the file / key / type; an unknown key; a secret inside a JSON file is rejected
  c. a missing key -> the feature is turned off correctly: no OPENAI_API_KEY (and no AI replay) -> the upload page hides the
     «AI comments» checkbox and shows why; no SERPAPI_KEY -> notes Google Scholar is off; with a (fake) key -> the AI box returns
  d. the startup summary and the log do NOT contain key values (fake keys), only «có» / «không» (present / absent)
  e. only default.json (no local.json, no SerpApi key): the replayed demo still gives S̄ 65, 10 statuses; the JSON has
     app_version (= the VERSION file) and config_hash (= the hash of default.json)
"""
import contextlib
import io
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()
from checker import config  # noqa: E402
import app as app_module  # noqa: E402  -- imported BEFORE changing environment variables: at import time, verifier / llm_cloud call load_dotenv()

TMP = Path(tempfile.mkdtemp(prefix="test_config_"))
# FAKE keys assembled at runtime: the source contains no real-key-shaped string (tests/check_push_safety.py scans every file before pushing)
FAKE_OPENAI = "sk" + "-test-KHONGPHAIKHOATHAT0123456789abcdef"
FAKE_SERP = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"


@contextlib.contextmanager
def env(**kw):
    """Temporarily sets / removes environment variables (None = remove)."""
    old = {k: os.environ.get(k) for k in kw}
    for k, v in kw.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def local(obj, name="local.json"):
    p = TMP / name
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_a_layer_order():
    missing = str(TMP / "khong_co.json")
    with env(CITATION_CONFIG_LOCAL=missing, APP_HOST=None, CITATION_UPLOAD_DIR=None):
        assert config.get("app.host") == "127.0.0.1" and config.get("app.result_ttl_hours") == 24
        assert config.get("verdict_rules.fuzzy_threshold") == 85.0 and config.get("ollama.model") == "qwen3:4b-instruct"
        assert config.get("lookup.request_timeout_s") == 8 and config.get("ai_comment.max_chars") == 60000
    p = local({"app": {"host": "10.0.0.5", "result_ttl_hours": 6}, "ollama": {"model": "m-local"}})
    with env(CITATION_CONFIG_LOCAL=p, APP_HOST=None):
        assert config.get("app.host") == "10.0.0.5" and config.get("app.result_ttl_hours") == 6      # local > default
        assert config.get("ollama.model") == "m-local" and config.get("app.port") == 5000           # other keys keep their defaults
        with env(APP_HOST="0.0.0.0", APP_PORT="8080", CITATION_LAB="1"):
            assert config.get("app.host") == "0.0.0.0" and config.get("app.port") == 8080              # environment > local
            assert config.get("app.lab_mode") is True and config.get("app.result_ttl_hours") == 6
        assert config.get("app.host") == "10.0.0.5" and config.get("app.lab_mode") is False        # the environment is read on every call
    print("a. override order default < local < environment; default values match release 1.0's behavior -- pass")


def _err(obj=None, **envs):
    p = local(obj or {}, "sai.json")
    with env(CITATION_CONFIG_LOCAL=p, **envs):
        try:
            config.merged()
        except config.ConfigError as e:
            return str(e)
    raise AssertionError(f"should have reported an error: {obj} {envs}")


def test_b_bad_values():
    m = _err({"app": {"result_ttl_hours": "hai mươi bốn"}})
    assert "app.result_ttl_hours" in m and "số nguyên" in m and "local.json" in m, m
    m = _err({"app": {"lab_mode": 1}})
    assert "app.lab_mode" in m and "true/false" in m, m
    m = _err({"lookup": {"nguon_la": 1}})
    assert "khóa lạ" in m and "lookup.nguon_la" in m, m
    m = _err({"openai_api_key": "x"})
    assert "khóa bí mật" in m and "biến môi trường" in m, m
    m = _err(APP_PORT="tám nghìn")
    assert "APP_PORT" in m and "số nguyên" in m, m
    m = _err(CITATION_LAB="có")
    assert "CITATION_LAB" in m, m
    bad = TMP / "hong.json"
    bad.write_text("{ không phải json", encoding="utf-8")
    with env(CITATION_CONFIG_LOCAL=str(bad)):
        try:
            config.merged()
            raise AssertionError("broken JSON should report an error")
        except config.ConfigError as e:
            assert "không phải JSON hợp lệ" in str(e), e
    print("b. wrong type / unknown key / a secret in a file / broken JSON -> a ConfigError naming the file, key, type -- pass")


def _index_html():
    c = app_module.app.test_client()
    return c.get("/?lang=vi").get_data(as_text=True)


def test_c_missing_keys_disable_features():
    with env(OPENAI_API_KEY=None, CITATION_AI_REPLAY=None, SERPAPI_KEY=None, CITATION_REPLAY=None,
             CITATION_CONFIG_LOCAL=str(TMP / "khong_co.json")):
        f = config.features()
        assert f["ai_comment"][0] is False and "OPENAI_API_KEY" in f["ai_comment"][1]
        assert f["google_scholar"][0] is False and "SERPAPI_KEY" in f["google_scholar"][1]
        html = _index_html()
        assert 'id="external-ai"' not in html and 'id="ai-off"' in html and "OPENAI_API_KEY" in html
        assert 'id="scholar-off"' in html and "SERPAPI_KEY" in html
        assert "Phiên bản" in html and config.app_version() in html
        # the server still checks: sending external_ai with no key -> the AI step is skipped with a reason (nothing is sent)
        from checker import ai_comment as aic
        assert aic.REASON_NO_KEY
    with env(OPENAI_API_KEY=FAKE_OPENAI, SERPAPI_KEY=FAKE_SERP, CITATION_CONFIG_LOCAL=str(TMP / "khong_co.json")):
        assert config.features()["ai_comment"][0] and config.features()["google_scholar"][0]
        html = _index_html()
        assert 'id="external-ai"' in html and 'id="ai-off"' not in html and 'id="scholar-off"' not in html
    with env(OPENAI_API_KEY=None, CITATION_AI_REPLAY="tests/fixtures/demo_essay_ai_responses.json"):
        assert config.features()["ai_comment"][0], "AI replay (demo) needs no key -> the AI checkbox still appears"
    print("c. missing OPENAI_API_KEY -> hides the AI-comments checkbox + a reason; missing SERPAPI_KEY -> notes Scholar is off; with a key -> shown again -- pass")


def test_d_no_secret_in_output():
    buf, logbuf = io.StringIO(), io.StringIO()
    h = logging.StreamHandler(logbuf)
    logging.getLogger().addHandler(h)
    try:
        with env(OPENAI_API_KEY=FAKE_OPENAI, SERPAPI_KEY=FAKE_SERP, APP_SECRET_KEY="bi-mat-phien-gia-123456",
                 MONGODB_URI="mongodb" + "://nguoidung:matkhaugia987" + "@127.0.0.1:1/x"):
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                lines = config.summary()
                print("\n".join(lines))
                logging.getLogger("citation_checker").warning("thử ghi log")
    finally:
        logging.getLogger().removeHandler(h)
    out = buf.getvalue() + logbuf.getvalue()
    for secret in (FAKE_OPENAI, FAKE_SERP, "bi-mat-phien-gia-123456", "matkhaugia987", FAKE_OPENAI[:12]):
        assert secret not in out, f"a key value leaked into the log: {secret[:6]}…"
    assert "OPENAI_API_KEY: có" in out and "SERPAPI_KEY: có" in out and "MONGODB_URI: có" in out
    print("d. startup summary / log only record present/absent, no key values (fake keys) -- pass")


def test_e_demo_with_defaults_only():
    from checker import lookup_replay
    from checker.unified_run import run_unified
    from tests import net_guard
    from tests.unified_schema import validate
    import verifier
    with env(CITATION_CONFIG_LOCAL=str(TMP / "khong_co.json")):
        saved = verifier.SERPAPI_KEY
        verifier.SERPAPI_KEY = None                    # a machine without a SerpApi key
        try:
            with net_guard.block_external() as att, lookup_replay.replay(str(ROOT / "tests/fixtures/demo_essay_responses.json")), \
                    contextlib.redirect_stdout(io.StringIO()):
                res = run_unified(str(ROOT / "tests/fixtures/demo_essay.pdf"), online_lookup=True)
        finally:
            verifier.SERPAPI_KEY = saved
        validate(res)
        st = [c["status"] for c in res["citations"]]
        assert res["overview"]["citation_score"] == 65 and st == ["VERIFIED", "VERIFIED", "NEEDS_VERIFICATION", "VERIFIED",
                                                                    "VERIFIED", "NEEDS_VERIFICATION", "NOT_FOUND",
                                                                    "NEEDS_VERIFICATION", "HALLUCINATED", "HALLUCINATED"], st
        assert res["run"]["app_version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        assert res["run"]["config_hash"] == config.config_hash() and len(res["run"]["config_hash"]) == 16 and not att
    print(f"e. default.json only: demo S̄ 65, 10 statuses; app_version {res['run']['app_version']}, "
          f"config_hash {res['run']['config_hash']} -- pass")


if __name__ == "__main__":
    test_a_layer_order()
    test_b_bad_values()
    test_c_missing_keys_disable_features()
    test_d_no_secret_in_output()
    test_e_demo_with_defaults_only()
    print("ALL PASS")
