"""Projects: board, settings, members, stages, labels, activity, insights
(FR-04 … FR-09, FR-17, FR-18, FR-21)."""
from functools import wraps

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from models import ESTIMATE_CHOICES, LABEL_COLORS, PROJECT_COLORS, Priority, Role
from services import (activity_service, analytics_service, permissions, project_service,
                        stage_service, task_service)
from services.board_sorting import SORT_STRATEGIES
from services.errors import ServiceError
from services.parsing import clean_text, parse_id
from .navigation import wants_json

bp = Blueprint("projects", __name__, url_prefix="/projects")
# The fields of the task panel's form (see _panel_form), as the panel compares a refused save with the task.
TASK_FORM_FIELDS = ("title", "stage_id", "priority", "due_date", "estimate", "assignees", "labels", "description")


def _load(project_id: int, permission: str = "project:view"):
    return project_service.get_project(current_user, project_id, permission)


# ---------------------------------------------------------------- create
@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    form = {"name": "", "key": "", "description": "", "color": PROJECT_COLORS[0]}
    if request.method == "POST":
        form = {k: request.form.get(k, "") for k in form}
        try:
            project = project_service.create_project(current_user, form["name"], form["description"],
                                                     form["key"], form["color"])
        except ServiceError as error:
            flash(error.message, "error")
            return render_template("projects/new.html", form=form, colors=PROJECT_COLORS), error.status_code
        flash(f"Project “{project.name}” created with To Do, In Progress and Done stages.", "success")
        return redirect(url_for("projects.board", project_id=project.id))
    return render_template("projects/new.html", form=form, colors=PROJECT_COLORS)


# ---------------------------------------------------------------- board
@bp.route("/<int:project_id>")
@login_required
def board(project_id: int):
    project = project_service.get_project_with_board(current_user, project_id)
    return board_page(project, parse_id(request.args.get("task")))


def board_page(project, task_id: int | None, draft: dict | None = None):
    """The board of ``project`` (loaded with get_project_with_board) with the filters and the order of the
    request's query (FR-18, FR-27) and, when ``task_id`` names one of the project's tasks, its panel open.
    ``draft`` is a save of that panel's form that was refused (tasks.update): the panel shows it again, so
    nothing typed is lost."""
    task_filter = task_service.TaskFilter(request.args, current_user)
    grouped = task_service.board_tasks(project, task_filter)
    open_task = _task_of(project, task_id)
    comments = open_task.comments if open_task else []
    return render_template(
        "projects/board.html", project=project, grouped=grouped, f=task_filter, open_task=open_task,
        panel=_panel_form(open_task, draft) if open_task else None,
        editable_comments={c.id for c in comments if task_service.can_edit_comment(current_user, c)},
        deletable_comments={c.id for c in comments if task_service.can_delete_comment(current_user, c)},
        can=permissions.capabilities(current_user, project),
        priorities=Priority.ALL, estimates=ESTIMATE_CHOICES, sort_orders=SORT_STRATEGIES.values(),
        role=permissions.role_of(current_user, project), stages=sorted(project.stages, key=lambda s: s.position))


def _task_of(project, task_id: int | None):
    """The task ``task_id`` when it is one of ``project``'s; a stale link (say to a deleted task) names none."""
    if task_id is None:
        return None
    try:
        task = task_service.get_task(current_user, task_id)
    except ServiceError:
        return None
    return task if task.project_id == project.id else None


def _panel_form(task, draft: dict | None) -> dict:
    """What the task panel's form shows (FR-11): the values of its ``fields``, the ``full`` stages it cannot move
    the task to (their WIP limit is reached, FR-08), and ``unsaved``, the values of a refused save that the form
    does not show.

    Without ``draft`` the form shows the task. A refused save of the version the panel shows comes back as it was
    typed, to be corrected and saved (a stage that is full stays unchosen). One of an older version would undo
    unseen what someone else changed since if it came back into the form, so the form shows the task
    as it is now, and ``unsaved`` holds what the draft says differently, to be applied again where still wanted.
    """
    current = {"title": task.title, "stage_id": task.stage_id, "priority": task.priority,
               "due_date": task.due_date.isoformat() if task.due_date else "", "estimate": task.estimate,
               "assignees": {user.id for user in task.assignees}, "labels": {label.id for label in task.labels},
               "description": task.description or "", "version": task.version}
    full = set() if task.is_archived else {stage.id for stage in task.project.stages  # archived ones move
                                           if stage.is_at_limit and stage.id != task.stage_id}
    if draft is None:
        return {"fields": current, "full": full, "unsaved": {}, "refused": False}
    stage_id = draft["stage_id"] or task.stage_id  # no stage: the task stays where it is
    if draft["version"] == task.version:
        fields = {**draft, "stage_id": task.stage_id if stage_id in full else stage_id}
        return {"fields": fields, "full": full, "unsaved": {}, "refused": True}
    draft = {**draft, "stage_id": stage_id}
    unsaved = {name: draft[name] for name in TASK_FORM_FIELDS if draft[name] != current[name]}
    return {"fields": current, "full": full, "unsaved": unsaved, "refused": True}


def posted_task_form() -> dict:
    """The task panel's form as this request posted it, in the shape of _panel_form's fields."""
    form = request.form
    return {"title": form.get("title", "").strip(), "stage_id": parse_id(form.get("stage_id")),
            "priority": form.get("priority", ""), "due_date": form.get("due_date", ""),
            "estimate": parse_id(form.get("estimate")),
            "assignees": _ids(form.getlist("assignees")), "labels": _ids(form.getlist("labels")),
            "description": clean_text(form.get("description")), "version": parse_id(form.get("version"))}


def _ids(values) -> set[int]:
    return {number for number in map(parse_id, values) if number is not None}


# ---------------------------------------------------------------- activity & insights
@bp.route("/<int:project_id>/activity")
@login_required
def activity(project_id: int):
    project = _load(project_id)
    category = request.args.get("type", "")
    actor = parse_id(request.args.get("actor"))
    page = activity_service.project_activity(project, category, actor, parse_id(request.args.get("page")) or 1)
    # The pager's links keep the filters, and only them (never every key of the query string).
    filters = {name: value for name, value in (("type", category), ("actor", actor)) if value}
    return render_template("projects/activity.html", project=project, page=page, category=category,
                           actor=actor, people=activity_service.activity_people(project), filters=filters,
                           can=permissions.capabilities(current_user, project))


@bp.route("/<int:project_id>/insights")
@login_required
def insights(project_id: int):
    project = _load(project_id)
    return render_template("projects/insights.html", project=project,
                           stats=analytics_service.project_stats(project),
                           can=permissions.capabilities(current_user, project))


@bp.route("/<int:project_id>/export.csv")
@login_required
def export(project_id: int):
    project = _load(project_id, "project:export")
    filename = f"{project.key.lower()}-tasks.csv"
    return Response(analytics_service.export_csv(project), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


# ---------------------------------------------------------------- settings
@bp.route("/<int:project_id>/settings")
@login_required
def settings(project_id: int):
    return _settings_page(project_service.get_project_with_board(current_user, project_id))


def _settings_page(project, refused: str = ""):
    """The Settings page. ``refused`` names the form whose save was just refused (see _settings_form): it shows
    what was typed into it, and its first field has the focus."""
    manageable = {membership.user_id for membership in project.memberships
                  if project_service.can_manage_member(current_user, project, membership)}
    return render_template("projects/settings.html", project=project, colors=PROJECT_COLORS,
                           label_colors=LABEL_COLORS, roles=Role.ASSIGNABLE, manageable=manageable,
                           can=permissions.capabilities(current_user, project),
                           stages=sorted(project.stages, key=lambda s: s.position),
                           refused=refused, typed=request.form if refused else {})


def _settings_form(form: str):
    """Decorate the action of the Settings form ``form`` (a name such as "add-member", or a pattern such as
    "stage-{stage_id}" for the view's arguments). A refusal shows the page again with the message and what was
    typed, instead of an empty form at the top of the page; the form's action names its section, so the page
    opens there."""
    def decorate(view):
        @wraps(view)
        def action(project_id: int, **ids):
            try:
                return view(project_id, **ids)
            except ServiceError as error:
                if wants_json():
                    raise
                project = project_service.get_project_with_board(current_user, project_id)  # or the error page
                flash(error.message, "error")
                return _settings_page(project, form.format(**ids)), error.status_code
        return action
    return decorate


def _back(project_id: int, anchor: str = ""):
    return redirect(url_for("projects.settings", project_id=project_id) + (f"#{anchor}" if anchor else ""))


@bp.route("/<int:project_id>/settings/general", methods=["POST"])
@login_required
@_settings_form("general")
def update_general(project_id: int):
    project = _load(project_id)
    project_service.update_project(current_user, project, request.form.get("name", ""),
                                   request.form.get("description", ""), request.form.get("key", ""),
                                   request.form.get("color", ""))
    flash("Project settings saved.", "success")
    return _back(project_id, "general")


@bp.route("/<int:project_id>/archive", methods=["POST"])
@login_required
@_settings_form("archive")
def archive(project_id: int):
    project = _load(project_id)
    archived = request.form.get("archived") == "1"
    project_service.set_archived(current_user, project, archived)
    flash("Project archived — it is now read-only." if archived else "Project restored.", "success")
    return _back(project_id, "danger")


@bp.route("/<int:project_id>/delete", methods=["POST"])
@login_required
@_settings_form("delete-project")
def delete(project_id: int):
    project = _load(project_id)
    name = project.name
    project_service.delete_project(current_user, project, request.form.get("confirm", ""))
    flash(f"Project “{name}” was permanently deleted.", "success")
    return redirect(url_for("dashboard.home"))


# members
@bp.route("/<int:project_id>/members", methods=["POST"])
@login_required
@_settings_form("add-member")
def add_member(project_id: int):
    project = _load(project_id)
    membership = project_service.add_member(current_user, project, request.form.get("email", ""),
                                            request.form.get("role", Role.MEMBER))
    flash(f"{membership.user.name} joined the project as {membership.role}.", "success")
    return _back(project_id, "members")


@bp.route("/<int:project_id>/members/<int:user_id>/role", methods=["POST"])
@login_required
@_settings_form("role-{user_id}")
def change_role(project_id: int, user_id: int):
    project = _load(project_id)
    project_service.change_role(current_user, project, user_id, request.form.get("role", ""))
    flash("Role updated.", "success")
    return _back(project_id, "members")


@bp.route("/<int:project_id>/members/<int:user_id>/remove", methods=["POST"])
@login_required
@_settings_form("remove-{user_id}")
def remove_member(project_id: int, user_id: int):
    project = _load(project_id)
    project_service.remove_member(current_user, project, user_id)
    if user_id == current_user.id:
        flash(f"You left {project.name}.", "info")
        return redirect(url_for("dashboard.home"))
    flash("Member removed and unassigned from their tasks.", "success")
    return _back(project_id, "members")


# stages
@bp.route("/<int:project_id>/stages", methods=["POST"])
@login_required
@_settings_form("add-stage")
def add_stage(project_id: int):
    project = _load(project_id)
    stage = stage_service.add_stage(current_user, project, request.form.get("name", ""),
                                    request.form.get("wip_limit"))
    flash(f"Stage “{stage.name}” added.", "success")
    return _back(project_id, "stages")


@bp.route("/<int:project_id>/stages/<int:stage_id>", methods=["POST"])
@login_required
@_settings_form("stage-{stage_id}")
def update_stage(project_id: int, stage_id: int):
    project = _load(project_id)
    stage_service.update_stage(current_user, project, stage_id, request.form.get("name", ""),
                               request.form.get("wip_limit"), request.form.get("is_done") == "1")
    flash("Stage updated.", "success")
    return _back(project_id, "stages")


@bp.route("/<int:project_id>/stages/<int:stage_id>/move", methods=["POST"])
@login_required
@_settings_form("move-stage-{stage_id}")
def move_stage(project_id: int, stage_id: int):
    project = _load(project_id)
    stage_service.move_stage(current_user, project, stage_id, request.form.get("direction", type=int) or 1)
    return _back(project_id, "stages")


@bp.route("/<int:project_id>/stages/<int:stage_id>/delete", methods=["POST"])
@login_required
@_settings_form("delete-stage-{stage_id}")
def delete_stage(project_id: int, stage_id: int):
    project = _load(project_id)
    stage_service.delete_stage(current_user, project, stage_id, request.form.get("move_to"))
    flash("Stage deleted.", "success")
    return _back(project_id, "stages")


# labels
@bp.route("/<int:project_id>/labels", methods=["POST"])
@login_required
@_settings_form("add-label")
def add_label(project_id: int):
    project = _load(project_id)
    stage_service.add_label(current_user, project, request.form.get("name", ""), request.form.get("color", ""))
    flash("Label created.", "success")
    return _back(project_id, "labels")


@bp.route("/<int:project_id>/labels/<int:label_id>/delete", methods=["POST"])
@login_required
@_settings_form("delete-label-{label_id}")
def delete_label(project_id: int, label_id: int):
    project = _load(project_id)
    stage_service.delete_label(current_user, project, label_id)
    flash("Label deleted.", "success")
    return _back(project_id, "labels")
