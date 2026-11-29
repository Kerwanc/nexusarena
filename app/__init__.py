"""NexusArena Flask application factory."""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal

from flask import Flask, flash, redirect, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect

from . import db
from .config import Config

csrf = CSRFProtect()


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    if not app.config["SECRET_KEY"]:
        if app.config.get("TESTING") or app.debug or os.environ.get("FLASK_DEBUG") == "1":
            app.config["SECRET_KEY"] = "dev-only-insecure-key"
        else:
            raise RuntimeError("FLASK_SECRET_KEY is not set (copy .env.example to .env)")

    csrf.init_app(app)
    app.teardown_appcontext(db.close_db)

    from . import auth
    from .blueprints import admin, analytics, manager, public, referee
    from .db_init import init_db_command

    app.before_request(auth.load_logged_in_user)
    for bp in (auth.bp, public.bp, analytics.bp, admin.bp, manager.bp, referee.bp):
        app.register_blueprint(bp)
    app.cli.add_command(init_db_command)

    _register_filters(app)
    _register_errors(app)
    return app


def _register_filters(app: Flask) -> None:
    @app.template_filter("dt")
    def fmt_dt(value, fmt="%d %b %Y %H:%M"):
        if isinstance(value, (datetime, date)):
            return value.strftime(fmt)
        return value or ""

    @app.template_filter("d")
    def fmt_d(value):
        return fmt_dt(value, "%d %b %Y")

    @app.template_filter("num")
    def fmt_num(value):
        if value is None:
            return "-"
        if isinstance(value, Decimal):
            return f"{value.normalize():f}" if value == value.to_integral() else f"{value:.2f}".rstrip("0")
        return value

    @app.template_filter("money")
    def fmt_money(value):
        if value is None:
            return "-"
        return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"

    @app.context_processor
    def inject_helpers():
        return {"now": datetime.now(), "has_bp": lambda name: name in app.blueprints}


def _register_errors(app: Flask) -> None:
    @app.errorhandler(403)
    def forbidden(_e):
        return render_template(
            "errors/error.html", code=403, title="Access denied", message="Your role does not allow this page."
        ), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template(
            "errors/error.html", code=404, title="Not found", message="This page does not exist."
        ), 404

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        return render_template("errors/error.html", code=400, title="Form expired", message=e.description), 400

    @app.errorhandler(db.RuleViolation)
    def rule_violation(e):
        """Last-resort handler: a DB rule rejected a write that a view did not catch."""
        db.rollback()
        flash(f"{e.code + ': ' if e.code else ''}{e.message}", "danger")
        return redirect(request.referrer or "/")
