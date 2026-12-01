# -*- coding: utf-8 -*-
"""1.0.0: run the app using the waitress WSGI server (Docker build; running directly also works: python serve.py).
One process, multiple threads — the app's job store (background thread, in-memory state) cannot be shared across multiple processes.
Address / port: app.host / app.port from config (APP_HOST / APP_PORT). Prints a config summary at startup — keys are logged only as present/absent."""
from checker import config

import app as app_module


def main():
    for line in config.summary():
        print(line, flush=True)
    from waitress import serve
    serve(app_module.app, host=config.get("app.host"), port=config.get("app.port"), threads=8, ident="citation-checker")


if __name__ == "__main__":
    main()
