"""Small helpers shared by the blueprints."""

from __future__ import annotations

from flask import abort, flash

from . import db


def get_or_404(sql: str, params) -> dict:
    row = db.query_one(sql, params)
    if row is None:
        abort(404)
    return row


def run_write(action, success: str | None = None) -> bool:
    """Run `action()` in the request transaction; commit or report the DB rule."""
    try:
        action()
        db.commit()
    except db.RuleViolation as exc:
        db.rollback()
        flash(f"{exc.code + ': ' if exc.code else ''}{exc.message}", "danger")
        return False
    if success:
        flash(success, "success")
    return True


def form_errors(form) -> None:
    for field, errors in form.errors.items():
        label = getattr(form, field).label.text if hasattr(form, field) else field
        for err in errors:
            flash(f"{label}: {err}", "warning")
