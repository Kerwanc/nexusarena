"""Authentication, sessions and role-based access control."""

from __future__ import annotations

from functools import wraps

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import db
from .forms import LoginForm, RegisterForm

bp = Blueprint("auth", __name__, url_prefix="/auth")

ROLE_HOME = {
    "ADMIN": "admin.dashboard",
    "MANAGER": "manager.dashboard",
    "REFEREE": "referee.dashboard",
    "ANALYST": "analytics.index",
}


def load_logged_in_user() -> None:
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = db.query_one(
            "SELECT user_id, username, email, role, person_id FROM app_user WHERE user_id = %s AND is_active = TRUE",
            (user_id,),
        )
        if g.user is None:
            session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def role_required(*roles: str):
    """Allow the view only to the given roles (ADMIN is never implied)."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login", next=request.path))
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def _safe_next(target: str | None) -> str | None:
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


@bp.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        user = db.query_one(
            "SELECT user_id, password_hash, role FROM app_user WHERE username = %s AND is_active = TRUE",
            (form.username.data.strip(),),
        )
        if user and check_password_hash(user["password_hash"], form.password.data):
            session.clear()
            session["user_id"] = user["user_id"]
            flash("Welcome back!", "success")
            home = ROLE_HOME[user["role"]]
            if home.split(".")[0] not in current_app.blueprints:
                home = "public.index"
            return redirect(_safe_next(request.args.get("next")) or url_for(home))
        flash("Invalid username or password.", "danger")
    return render_template("auth/login.html", form=form)


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Self-service sign-up creates read-only ANALYST (spectator) accounts only."""
    form = RegisterForm()
    if form.validate_on_submit():
        try:
            db.execute(
                "INSERT INTO app_user (username, email, password_hash, role) VALUES (%s, %s, %s, 'ANALYST')",
                (
                    form.username.data.strip(),
                    form.email.data.strip().lower(),
                    generate_password_hash(form.password.data),
                ),
            )
            db.commit()
        except db.RuleViolation:
            db.rollback()
            flash("That username or e-mail is already taken.", "danger")
        else:
            flash("Account created - you can now sign in.", "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/register.html", form=form)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Signed out.", "info")
    return redirect(url_for("public.index"))
