"""Home, My Tasks, global search and notifications (FR-18, FR-19, FR-20)."""
from flask import Blueprint, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from services import activity_service, analytics_service, permissions, project_service, system_service, task_service
from .navigation import safe_next

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.home"))
    return render_template("landing.html")


@bp.route("/healthz")
def health():
    """Health check for Docker, Render and the smoke test: JSON, 503 when the database is down."""
    if system_service.health():
        return {"status": "ok"}
    return {"status": "unavailable"}, 503


@bp.route("/home")
@login_required
def home():
    activity_service.generate_due_reminders(current_user)
    projects = project_service.projects_for(current_user)
    summaries = analytics_service.project_summaries(projects)
    cards = [{"project": p, "stats": summaries[p.id]} for p in projects]
    groups = task_service.my_tasks(current_user)
    focus = (groups["overdue"] + groups["soon"])[:6]
    archived = [p for p in project_service.projects_for(current_user, include_archived=True) if p.is_archived]
    restorable = {p.id for p in archived if permissions.allowed(current_user, p, "project:archive")}
    return render_template("dashboard/home.html", cards=cards, focus=focus, archived=archived, restorable=restorable,
                           open_count=sum(len(v) for k, v in groups.items() if k != "done"),
                           overdue_count=len(groups["overdue"]), soon_count=len(groups["soon"]),
                           activity=activity_service.recent_for_user(current_user))


@bp.route("/my-tasks")
@login_required
def my_tasks():
    include_done = request.args.get("done") == "1"
    groups = task_service.my_tasks(current_user, include_done=include_done)
    return render_template("dashboard/my_tasks.html", groups=groups, include_done=include_done)


@bp.route("/search")
@login_required
def search():
    task_filter = task_service.TaskFilter(request.args, current_user)
    results = task_service.search_all(current_user, task_filter) if task_filter.active else []
    return render_template("dashboard/search.html", results=results, f=task_filter)


@bp.route("/notifications")
@login_required
def notifications():
    unread_only = request.args.get("unread") == "1"
    items = activity_service.notifications_for(current_user, unread_only=unread_only)
    return render_template("dashboard/notifications.html", items=items, unread_only=unread_only)


@bp.route("/notifications/read", methods=["POST"])
@login_required
def mark_notifications_read():
    activity_service.mark_read(current_user, request.form.get("id"))
    return redirect(safe_next(request.form.get("next"), url_for("dashboard.notifications")))
