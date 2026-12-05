"""Profile, password and notification preferences (FR-03, FR-26)."""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from models import AVATAR_COLORS
from services import activity_service, auth_service
from .auth_controller import start_session

bp = Blueprint("profile", __name__, url_prefix="/profile")


@bp.route("")
@login_required
def show():
    return render_template("profile/profile.html", colors=AVATAR_COLORS,
                           notification_kinds=activity_service.NOTIFICATION_KINDS)


@bp.route("", methods=["POST"])
@login_required
def update():
    auth_service.update_profile(current_user, request.form.get("name", ""), request.form.get("avatar_color", ""))
    flash("Profile updated.", "success")
    return redirect(url_for("profile.show"))


@bp.route("/password", methods=["POST"])
@login_required
def password():
    user = current_user._get_current_object()
    remembered = current_app.config["REMEMBER_COOKIE_NAME"] in request.cookies
    auth_service.change_password(user, request.form.get("current", ""), request.form.get("new", ""),
                                 request.form.get("confirm", ""))
    start_session(user, remember=remembered)  # the change ended every session of the user, this one included
    flash("Password changed. You were signed out on your other devices.", "success")
    return redirect(url_for("profile.show"))


@bp.route("/notifications", methods=["POST"])
@login_required
def notifications():
    """The kinds of notification the user receives: the form posts the ones left ticked (FR-26)."""
    activity_service.set_notification_preferences(current_user, request.form.getlist("receive"))
    flash("Notification settings saved.", "success")
    return redirect(url_for("profile.show", _anchor="notifications"))
