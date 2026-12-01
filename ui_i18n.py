# -*- coding: utf-8 -*-
"""3C: bilingual UI text for the main flow (Vietnamese default, English). Every string lives in static/i18n/vi.json and
static/i18n/en.json (same set of keys; checked by eval/test_ui_i18n.py). Language is selected via ?lang=vi|en (stored in
the "lang" cookie for one year) — no login required.

In a template: {{ ui('khoa', so=3) }} -> the string with {so} filled in; ui_lang = "vi" / "en"; ui_lang_url("en") -> the
current page's URL with ?lang=en. A key missing from the dictionary -> returns the key itself (tests catch this instead
of silently ignoring it).
"""
import json
import os
from urllib.parse import urlencode

from flask import g, request

LANGS = ("vi", "en")
DEFAULT_LANG = "vi"
COOKIE = "lang"
I18N_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "i18n")
_CACHE = {}


def load(lang):
    """Dictionary for one language (reloaded when the file changes)."""
    p = os.path.join(I18N_DIR, f"{lang}.json")
    mt = os.path.getmtime(p)
    if _CACHE.get(lang, (None,))[0] != mt:
        with open(p, encoding="utf-8") as f:
            _CACHE[lang] = (mt, json.load(f))
    return _CACHE[lang][1]


def current_lang():
    if "ui_lang" in g:
        return g.ui_lang
    q = request.args.get("lang")
    c = request.cookies.get(COOKIE)
    g.ui_lang = q if q in LANGS else (c if c in LANGS else DEFAULT_LANG)
    return g.ui_lang


def text(key, lang=None, **kw):
    d = load(lang or current_lang())
    s = d.get(key)
    if s is None:
        return key
    return s.format(**kw) if kw else s


def lang_url(lang):
    args = request.args.to_dict()
    args["lang"] = lang
    return f"{request.path}?{urlencode(args)}"


def register(app):
    @app.context_processor
    def _ui_ctx():
        return {"ui": text, "ui_lang": current_lang(), "ui_lang_url": lang_url}

    @app.after_request
    def _remember_lang(resp):
        q = request.args.get("lang")
        if q in LANGS and request.cookies.get(COOKIE) != q:
            resp.set_cookie(COOKIE, q, max_age=365 * 24 * 3600, samesite="Lax", httponly=True)
        return resp
