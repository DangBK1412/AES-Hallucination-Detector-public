# -*- coding: utf-8 -*-
"""3-layer configuration — the ONE place the whole application reads config from.

  layer 1  config/default.json   tracked in git; every non-secret setting (value = release 1.0's behavior)
  layer 2  config/local.json     NOT tracked (.gitignore); overrides layer 1; template: config/local.example.json
  layer 3  environment variables / .env NOT tracked; overrides layers 1 and 2; secrets may ONLY be set at this layer

Merge order: default < local < environment. Environment variables are read on EVERY call to get() (e.g. CITATION_LAB
can still be changed while running, as before); the two JSON files are re-read when they change. A wrong type / an
unknown key / a secret inside a JSON file -> a ConfigError with a clear message (file, key, expected type).

Never prints or logs a secret's value: summary() only records "present" / "absent".
"""
import copy
import hashlib
import json
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "config" / "default.json"
VERSION_PATH = ROOT / "VERSION"

load_dotenv()   # .env (layer 3) — does NOT override an already-set environment variable

# Secrets: only read from the environment; present in a JSON file is an error.
SECRETS = ("OPENAI_API_KEY", "SERPAPI_KEY", "APP_SECRET_KEY")

# Environment variable (layer 3) -> config key. The type comes from layer 1's default value.
ENV_MAP = {
    "APP_HOST": "app.host",
    "APP_PORT": "app.port",
    "CITATION_UPLOAD_DIR": "app.upload_dir",
    "CITATION_LAB": "app.lab_mode",
    "FLASK_DEBUG": "app.flask_debug",
    "CITATION_SCAN_ARCHIVE": "app.scan_archive",
    "CONTACT_EMAIL": "lookup.contact_email",
    "CITATION_CACHE_COLLECTION": "lookup.cache_collection",
    "CITATION_REPLAY": "lookup.replay_file",
    "CITATION_AI_REPLAY": "lookup.ai_replay_file",
    "MONGODB_URI": "mongo.uri",
    # A distinct name, NOT OLLAMA_HOST: that variable is Ollama's own listen address (e.g. 0.0.0.0), not the URL
    # the application calls — before 1.0.0 the application always ignored it.
    "CITATION_OLLAMA_HOST": "ollama.host",
}

# The config sections that affect the VERDICT and the SCORE -> config_hash (written into the result JSON).
HASHED_SECTIONS = ("lookup.sources", "verdict_rules", "score")
# 1.1 (v2, 3A-7): rule keys added after the thesis. config_hash() covers them; config_hash(drop=V2_RULE_KEYS) is the hash of
# the thesis-era keys only, which tests/test_thesis_constants.py checks against the thesis value.
V2_RULE_KEYS = ("verdict_rules.record_missing_author",)


class ConfigError(ValueError):
    pass


def _load_json(path, label):
    """Re-read on EVERY call (the files are small): not cached by mtime — on some filesystems (e.g. Docker's overlay
    filesystem) a write within the same clock tick keeps the same mtime, which would make a cache return stale content."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ConfigError(f"{label} ({p}): không phải JSON hợp lệ — {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{label} ({p}): phải là một đối tượng JSON")
    return data


def local_path():
    return Path(os.environ.get("CITATION_CONFIG_LOCAL") or (ROOT / "config" / "local.json"))


def defaults():
    d = _load_json(DEFAULT_PATH, "config/default.json")
    if d is None:
        raise ConfigError(f"thiếu tệp cấu hình mặc định {DEFAULT_PATH}")
    return d


def _type_name(v):
    return {bool: "true/false", int: "số nguyên", float: "số", str: "chuỗi", list: "danh sách", dict: "đối tượng"}.get(type(v), type(v).__name__)


def _check_type(key, value, ref, where):
    if isinstance(ref, bool):
        ok = isinstance(value, bool)
    elif isinstance(ref, float):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif isinstance(ref, int):
        ok = isinstance(value, int) and not isinstance(value, bool)
    else:
        ok = isinstance(value, type(ref))
    if not ok:
        raise ConfigError(f"{where}: khóa «{key}» phải là {_type_name(ref)}, nhận được {value!r}")


def _merge(base, over, where, prefix=""):
    for k, v in over.items():
        key = f"{prefix}{k}"
        if k.startswith("_"):
            continue
        if k.upper() in SECRETS or key.split(".")[-1].upper() in SECRETS:
            raise ConfigError(f"{where}: khóa bí mật «{key}» không được đặt trong tệp — dùng biến môi trường / .env")
        if k not in base:
            raise ConfigError(f"{where}: khóa lạ «{key}» (không có trong config/default.json)")
        if isinstance(base[k], dict):
            if not isinstance(v, dict):
                raise ConfigError(f"{where}: khóa «{key}» phải là đối tượng")
            _merge(base[k], v, where, key + ".")
        else:
            _check_type(key, v, base[k], where)
            base[k] = v


def _parse_env(name, raw, ref):
    if isinstance(ref, bool):
        v = raw.strip().lower()
        if v in ("1", "true", "yes", "on"):
            return True
        if v in ("0", "false", "no", "off", ""):
            return False
        raise ConfigError(f"biến môi trường {name}: phải là 1/0 (hoặc true/false), nhận được {raw!r}")
    if isinstance(ref, int):
        try:
            return int(raw)
        except ValueError:
            raise ConfigError(f"biến môi trường {name}: phải là số nguyên, nhận được {raw!r}") from None
    if isinstance(ref, float):
        try:
            return float(raw)
        except ValueError:
            raise ConfigError(f"biến môi trường {name}: phải là số, nhận được {raw!r}") from None
    return raw


def _get_path(d, key):
    cur = d
    for part in key.split("."):
        cur = cur[part]
    return cur


def _set_path(d, key, value):
    parts = key.split(".")
    cur = d
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value


def merged():
    """The 3-layer merged configuration (a copy — editing it has no effect)."""
    cfg = copy.deepcopy(defaults())
    loc = _load_json(local_path(), "config/local.json")
    if loc is not None:
        _merge(cfg, loc, f"config/local.json ({local_path()})")
    for name, key in ENV_MAP.items():
        raw = os.environ.get(name)
        if raw is None:
            continue
        ref = _get_path(defaults(), key)
        # As before: a variable set but empty (e.g. CITATION_UPLOAD_DIR="") = not set, fall through to the layer below.
        if raw == "" and not isinstance(ref, bool):
            continue
        _set_path(cfg, key, _parse_env(name, raw, ref))
    return cfg


def get(key):
    """The value at a dotted path, e.g. get("lookup.request_timeout_s")."""
    try:
        return _get_path(merged(), key)
    except KeyError:
        raise ConfigError(f"khóa cấu hình không tồn tại: «{key}»") from None


def secret(name):
    """A secret from the environment / .env ('' if not set). NEVER print this value."""
    assert name in SECRETS, name
    return os.environ.get(name) or ""


def _strip_notes(o):
    if isinstance(o, dict):
        return {k: _strip_notes(v) for k, v in o.items() if not k.startswith("_")}
    return o


def config_hash(drop=()):
    """A 16-hex-char hash of the config sections that affect the verdict and the score: lookup sources, verdict rules, score weights.
    `drop`: dotted keys left out (e.g. V2_RULE_KEYS -> the hash of the thesis-era keys)."""
    cfg = merged()
    for key in drop:
        parent, _, leaf = key.rpartition(".")
        _get_path(cfg, parent).pop(leaf, None)
    part = {k: _strip_notes(_get_path(cfg, k)) for k in HASHED_SECTIONS}
    return hashlib.sha256(json.dumps(part, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def app_version():
    try:
        return VERSION_PATH.read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def features():
    """Features that need a key / external service: {name: (on?, reason when off)}."""
    ai_replay = bool(get("lookup.ai_replay_file"))
    return {
        "ai_comment": (bool(secret("OPENAI_API_KEY")) or ai_replay,
                       "OPENAI_API_KEY is not set (environment variable / .env)"),
        "google_scholar": (bool(secret("SERPAPI_KEY")) or bool(get("lookup.replay_file")),
                           "SERPAPI_KEY is not set — only CrossRef and arXiv are searched"),
    }


def summary():
    """The startup summary lines. Secrets are only recorded as "present" / "absent" — NEVER print the value."""
    cfg = merged()
    lines = [f"citation-checker {app_version()} — cấu hình (config_hash {config_hash()})",
             f"  lớp 1 config/default.json: có | lớp 2 config/local.json: {'có' if local_path().is_file() else 'không'}"]
    for name in SECRETS:
        lines.append(f"  {name}: {'có' if secret(name) else 'không'}")
    lines.append(f"  MONGODB_URI: {'có (đặt ở môi trường)' if os.environ.get('MONGODB_URI') else 'không (dùng mặc định)'}")
    lines.append(f"  nguồn tra cứu: {', '.join(cfg['lookup']['sources'])} | Ollama: {cfg['ollama']['host']} ({cfg['ollama']['model']})")
    for name, (on, why) in features().items():
        lines.append(f"  {name}: {'bật' if on else 'TẮT — ' + why}")
    return lines
