"""Registration, login, logout and the login_required decorator."""

import functools
import re

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import execute, one

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def load_user():
    uid = session.get("user_id")
    g.user = one("SELECT id, name, email, currency FROM users WHERE id = ?", (uid,)) if uid else None


def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(**kwargs)
    return wrapped


def _safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else None


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("views.dashboard"))
    form = {"name": "", "email": "", "sector": request.args.get("sector", "home")}
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in ("name", "email", "sector")}
        password = request.form.get("password", "")
        error = None
        if len(form["name"]) < 2:
            error = "Please enter your name."
        elif not EMAIL_RE.match(form["email"]):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif one("SELECT id FROM users WHERE email = ?", (form["email"].lower(),)):
            error = "An account with this email already exists. Try logging in."
        if error:
            flash(error, "error")
        else:
            uid = execute("INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                          (form["name"], form["email"].lower(), generate_password_hash(password)))
            session.clear()
            session["user_id"] = uid
            flash(f"Welcome to WattWise AI, {form['name'].split()[0]}! Let's set up your first site.", "success")
            return redirect(url_for("views.new_site", sector=form["sector"] or "home"))
    return render_template("auth/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("views.dashboard"))
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = one("SELECT * FROM users WHERE email = ?", (email,))
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["user_id"] = user["id"]
            return redirect(_safe_next(request.args.get("next")) or url_for("views.dashboard"))
        flash("Incorrect email or password.", "error")
    return render_template("auth/login.html", email=email)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("views.landing"))
