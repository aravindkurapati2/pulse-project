"""Flask application factory and core health/error routes."""

import sqlite3

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from app.auth import auth_bp
from app.calls import calls_bp
from app.config import Config
from app.database import check_db_health, init_app as init_database
from app.wallet import wallet_bp


def create_app(config_class=Config, config_overrides=None):
    """Create and configure the Pulse Flask application instance."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)

    if config_overrides:
        app.config.update(config_overrides)
        if app.config.get("APP_ENV") == "production":
            app.config["IS_PRODUCTION"] = True
            app.config["EXPOSE_DEV_OTP"] = False

    init_database(app)
    app.register_blueprint(auth_bp)
    app.register_blueprint(wallet_bp)
    app.register_blueprint(calls_bp)
    _register_routes(app)
    _register_error_handlers(app)

    return app


def _register_routes(app):
    """Register foundational backend routes."""

    @app.get("/health")
    def health_check():
        try:
            check_db_health()
        except sqlite3.Error:
            app.logger.exception("SQLite health check failed")
            return (
                jsonify(
                    {
                        "status": "error",
                        "service": "pulse-backend",
                        "database": "unavailable",
                    }
                ),
                503,
            )

        return (
            jsonify(
                {
                    "status": "ok",
                    "service": "pulse-backend",
                    "database": "connected",
                }
            ),
            200,
        )


def _register_error_handlers(app):
    """Return consistent JSON responses for HTTP and unexpected errors."""

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc):
        return (
            jsonify(
                {
                    "error": exc.name,
                    "message": exc.description,
                    "status_code": exc.code,
                }
            ),
            exc.code,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_exception(exc):
        app.logger.exception("Unhandled server error: %s", exc)
        return (
            jsonify(
                {
                    "error": "Internal Server Error",
                    "message": "An unexpected error occurred.",
                    "status_code": 500,
                }
            ),
            500,
        )
