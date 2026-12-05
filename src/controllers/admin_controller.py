"""System administration screens (FR-22)."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from services import admin_service

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("")
@login_required
def users():
    q = request.args.get("q", "")
    return render_template("admin/users.html", rows=admin_service.list_users(current_user, q),
                           stats=admin_service.system_stats(current_user), q=q)


@bp.route("/users/<int:user_id>/active", methods=["POST"])
@login_required
def set_active(user_id: int):
    user = admin_service.set_active(current_user, user_id, request.form.get("active") == "1")
    flash(f"{user.name} is now {'active' if user.is_active_account else 'deactivated'}.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/admin", methods=["POST"])
@login_required
def set_admin(user_id: int):
    user = admin_service.set_admin(current_user, user_id, request.form.get("admin") == "1")
    flash(f"{user.name} {'is now an administrator' if user.is_admin else 'is no longer an administrator'}.",
          "success")
    return redirect(url_for("admin.users"))
