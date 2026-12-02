"""
YugKrit - Application entry point.

Run:
    python app.py

The app factory pattern (`create_app`) makes it trivial to register new
dashboards later: just add a new blueprint in routes/ and register it here.
"""

import hmac
import os
import secrets
from flask import Flask, abort, jsonify, render_template, request, session
from dotenv import load_dotenv

load_dotenv()

from config import config_by_name
from database.database import db, init_db, ensure_rbac, ensure_challenge_categories
import database.models  # noqa: F401 - register all tables before db.create_all()
from utils.decorators import get_current_user
from services.notification_service import unread_count
from services import otp_service
from utils.permissions import ROLE_DASHBOARD


def _maybe_seed_demo_data():
    """AUTO_SEED=1 fills an EMPTY database with the demo accounts and workflow (for a hosted demo)."""
    if os.environ.get("AUTO_SEED", "0") != "1":
        return
    from database.models import User
    if User.query.count() == 0:
        from database.seed import seed_all
        seed_all()


def create_app(config_name=None, config_overrides=None):
    app = Flask(__name__)
    config_name = config_name or os.environ.get("FLASK_ENV", "default")
    app.config.from_object(config_by_name.get(config_name, config_by_name["default"]))
    if config_overrides:
        app.config.update(config_overrides)

    # A production site must never run with the public default secret (anyone could forge sessions).
    if config_name == "production" and app.config["SECRET_KEY"].startswith("dev-secret"):
        raise RuntimeError("Set a real SECRET_KEY environment variable before running in production.")

    # Behind Render/Heroku/nginx the app sees http; trust the proxy so https links and
    # secure cookies work.
    if config_name == "production" or os.environ.get("TRUST_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    init_db(app)
    with app.app_context():
        ensure_rbac()
        ensure_challenge_categories()
        _maybe_seed_demo_data()
        # gunicorn --preload runs this once, then forks workers. Drop the connections opened
        # here so each worker opens its own (a shared Postgres socket breaks).
        if db.engine.dialect.name != "sqlite":
            db.engine.dispose()

    # --- Register blueprints ---
    from routes.public_routes import public_bp
    from routes.auth_routes import auth_bp
    from routes.government_routes import government_bp
    from routes.itcell_routes import itcell_bp
    from routes.university_routes import university_bp
    from routes.ulb_routes import ulb_bp
    from routes.student_routes import student_bp
    from routes.citizen_routes import citizen_bp
    from routes.certificate_routes import certificate_bp
    from routes.api_routes import api_bp
    from routes.notification_routes import notification_bp
    from routes.industry_routes import industry_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(government_bp, url_prefix="/dashboard/government")
    app.register_blueprint(itcell_bp, url_prefix="/dashboard/it-cell")
    app.register_blueprint(university_bp, url_prefix="/dashboard/university")
    app.register_blueprint(ulb_bp, url_prefix="/dashboard/ulb")
    app.register_blueprint(student_bp, url_prefix="/dashboard/student")
    app.register_blueprint(citizen_bp, url_prefix="/dashboard/citizen")
    app.register_blueprint(certificate_bp, url_prefix="/verify")
    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(notification_bp, url_prefix="/notifications")
    app.register_blueprint(industry_bp, url_prefix="/industry")

    # --- Template globals (available in every Jinja template) ---
    @app.context_processor
    def inject_globals():
        user = get_current_user()
        dashboard_url = "/"
        if user:
            from flask import url_for
            dashboard_url = url_for(ROLE_DASHBOARD.get(user.role_name(), "public.home"))
        return {
            "dashboard_url": dashboard_url,
            "csrf_token": _csrf_token,
            "current_user": user,
            "app_name": app.config["APP_NAME"],
            "app_tagline": app.config["APP_TAGLINE"],
            "unread_notifications": unread_count(user) if user else 0,
            "otp_dev_mode": otp_service.DEV_MODE,
        }

    # --- CSRF guard: every state-changing request must carry the session's token ---
    def _csrf_token():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_hex(16)
        return session["_csrf"]

    @app.before_request
    def csrf_protect():
        if app.config.get("TESTING") or not app.config.get("WTF_CSRF_ENABLED", True):
            return
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return
        if request.is_json:  # browsers cannot send cross-site JSON without a CORS preflight
            return
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRFToken", "")
        expected = session.get("_csrf", "")
        if not expected or not hmac.compare_digest(str(sent), expected):
            abort(400)

    @app.route("/healthz")
    def healthz():
        """Used by the hosting platform to see that the app is up."""
        return jsonify(status="ok")

    @app.route("/robots.txt")
    def robots_txt():
        return app.response_class(
            "User-agent: *\n"
            "Disallow: /auth/\n"
            "Disallow: /dashboard/\n"
            "Disallow: /industry/\n"
            "Disallow: /notifications/\n"
            "Disallow: /api/\n",
            mimetype="text/plain",
        )

    @app.after_request
    def disable_browser_cache(response):
        if request.path == "/healthz":
            response.headers["Cache-Control"] = "public, max-age=30"
            return response
        if request.path.startswith("/static/"):
            return response
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response

    # --- Error handlers (never leak stack traces) ---
    @app.errorhandler(400)
    def bad_request(e):
        return render_template("shared/error.html", code=400,
                                message="Your session expired or the form was invalid. "
                                        "Go back, reload the page and try again."), 400

    @app.errorhandler(404)
    def not_found(e):
        return render_template("shared/error.html", code=404,
                                message="Page not found."), 404

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("shared/error.html", code=403,
                                message="You don't have permission to view this page."), 403

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template("shared/error.html", code=500,
                                message="Something went wrong on our end."), 500

    return app


app = create_app()

if __name__ == "__main__":
    # Local development only. In production run:  gunicorn --preload app:app
    ssl_context = "adhoc" if os.environ.get("FLASK_HTTPS", "0") == "1" else None
    app.run(host=os.environ.get("HOST", "127.0.0.1"),
            port=int(os.environ.get("APP_PORT") or os.environ.get("PORT") or 5000),
            debug=app.config["DEBUG"], ssl_context=ssl_context)
