"""WattWise AI — smart energy management for homes, hotels, hostels and industries."""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, g, request, session

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("WATTWISE_DB", str(BASE_DIR / "instance" / "wattwise.db")),
        MAX_CONTENT_LENGTH=4 * 1024 * 1024,           # CSV uploads up to 4 MB
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)

    from . import db
    app.teardown_appcontext(db.close_db)
    with app.app_context():
        conn = db.connect(app.config["DATABASE"])
        db.init_db(conn)
        conn.close()

    @app.before_request
    def csrf_protect():
        """Every state-changing request must carry the session's CSRF token."""
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not app.config.get("TESTING_NO_CSRF"):
            sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if not sent or not secrets.compare_digest(sent, session.get("csrf_token", "")):
                abort(400, "Your session expired. Reload the page and try again.")

    @app.context_processor
    def inject_globals():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        from .ai import ai_available
        return {"csrf_token": session["csrf_token"], "ai_enabled": ai_available(),
                "current_user": g.get("user")}

    from .auth import bp as auth_bp, load_user
    from .views import bp as views_bp
    from .api import bp as api_bp
    app.before_request(load_user)
    app.register_blueprint(auth_bp)
    app.register_blueprint(views_bp)
    app.register_blueprint(api_bp)

    from .filters import register_filters
    register_filters(app)
    return app
