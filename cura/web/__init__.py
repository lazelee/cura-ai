"""Flask application factory for the Cura nurse dashboard.

Start with:  python -m cura.web
Runs on:     http://127.0.0.1:8000
"""

from __future__ import annotations

from pathlib import Path

from flask import Flask

from cura.db import connect


def create_app(db_path: str | Path | None = None) -> Flask:
    import json as _json
    app = Flask(__name__, instance_relative_config=False)
    app.secret_key = "cura-demo-not-for-production"

    if db_path is not None:
        app.config["CURA_DB_PATH"] = str(db_path)

    @app.template_filter("fromjson")
    def _fromjson(value):
        if not value:
            return []
        try:
            return _json.loads(value)
        except Exception:
            return []

    from . import display
    display.register(app)

    from .routes import bp
    from . import admin  # noqa: F401  (adds the Import registry, SMS and Settings routes to bp)
    app.register_blueprint(bp)

    from . import hosted
    hosted.install(app)

    return app


def _get_conn(app: Flask):
    """Return a connection using the path configured for this app instance."""
    from cura.config import get_settings
    path = app.config.get("CURA_DB_PATH") or str(get_settings().db_path)
    return connect(path)
