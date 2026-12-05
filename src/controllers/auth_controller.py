"""Registration, sign-in and sign-out (FR-01, FR-02)."""
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from services import auth_service
from services.errors import ServiceError
from .navigation import safe_next

bp = Blueprint("auth", __name__)


def start_session(user, remember: bool = False) -> None:
    """Sign ``user`` in on this browser (FR-02): the session ends after 8 hours without activity, and
    "Keep me signed in" (``remember``) adds the remember-me cookie that lasts 14 days."""
    login_user(user, remember=remember)
    session.permanent = True  # renewed with every response, so it expires after PERMANENT_SESSION_LIFETIME idle


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.home"))
    form = {"name": "", "email": ""}
    if request.method == "POST":
        form = {"name": request.form.get("name", ""), "email": request.form.get("email", "")}
        try:
            user = auth_service.register(form["name"], form["email"], request.form.get("password", ""),
                                         request.form.get("confirm", ""))
        except ServiceError as error:
            flash(error.message, "error")
            return render_template("auth/register.html", form=form), error.status_code
        start_session(user)
        flash(f"Welcome to Lanes, {user.first_name}. Create your first project to get started.", "success")
        return redirect(url_for("dashboard.home"))
    return render_template("auth/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.home"))
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "")
        try:
            user = auth_service.authenticate(email, request.form.get("password", ""))
        except ServiceError as error:
            flash(error.message, "error")
            return render_template("auth/login.html", email=email), 401
        start_session(user, remember=bool(request.form.get("remember")))
        return redirect(safe_next(request.args.get("next"), url_for("dashboard.home")))
    return render_template("auth/login.html", email=email)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    auth_service.sign_out(current_user)  # on every device: copied cookies stop working too
    logout_user()
    flash("You have been signed out on all your devices.", "info")
    return redirect(url_for("auth.login"))
