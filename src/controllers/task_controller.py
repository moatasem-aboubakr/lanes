"""Task forms: create, edit, duplicate, reorder, archive, delete, checklist, comments
(FR-10 … FR-16, FR-23, FR-24, FR-25). Every action redirects back to the board (Post/Redirect/Get) with the
board's filters and order and, while the task exists and is not archived, its panel open."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from models import ESTIMATE_CHOICES, Priority
from services import project_service, task_service
from services.errors import ServiceError
from services.parsing import parse_id
from .navigation import wants_json
from .project_controller import board_page, posted_task_form

bp = Blueprint("tasks", __name__)


def _board(task=None, project_id=None, open_panel: bool = True, section: str | None = None):
    """Back to the board with the filters and order it showed (FR-18, FR-27), and with ``task``'s panel open at
    ``section``.

    The forms carry the filters in their action's query string; only TaskFilter's known keys are read
    from it, and the target is always this project's board, so no request can redirect elsewhere.
    """
    params = task_service.TaskFilter(request.args).as_args()
    if task is not None and open_panel:
        params["task"] = task.id
    return redirect(url_for("projects.board", project_id=project_id or task.project_id, _anchor=section, **params))


@bp.route("/projects/<int:project_id>/tasks", methods=["POST"])
@login_required
def create(project_id: int):
    project = project_service.get_project(current_user, project_id)
    task = task_service.create_task(
        current_user, project, request.form.get("title", ""), request.form.get("stage_id"),
        request.form.get("description", ""), request.form.get("priority", "medium"),
        request.form.get("due_date"), request.form.getlist("assignees"), request.form.getlist("labels"))
    flash(f"{task.code} created.", "success")
    return _board(task, open_panel=request.form.get("open") == "1")


@bp.route("/projects/<int:project_id>/tasks/new", methods=["GET", "POST"])
@login_required
def new(project_id: int):
    """The full "Add task" form (UC-12 alternative flows 1a and 1b): the assignees, labels, priority, due date,
    estimate and description are chosen with the new task. The board links to it from every column."""
    project = project_service.get_project_with_board(current_user, project_id, "task:create")
    form = {"title": "", "stage_id": request.args.get("stage_id", ""), "priority": Priority.MEDIUM,
            "due_date": "", "estimate": "", "description": "", "assignees": [], "labels": []}
    if request.method == "POST":
        form = {name: request.form.get(name, "") for name in ("title", "stage_id", "priority", "due_date",
                                                              "estimate", "description")}
        form.update(assignees=request.form.getlist("assignees"), labels=request.form.getlist("labels"))
        try:
            task = task_service.create_task(current_user, project, form["title"], form["stage_id"],
                                            form["description"], form["priority"], form["due_date"],
                                            form["assignees"], form["labels"], form["estimate"])
        except ServiceError as error:  # shown on the form, which keeps what was typed
            flash(error.message, "error")
            return _new_task_page(project, form), error.status_code
        flash(f"{task.code} created.", "success")
        return _board(task)
    return _new_task_page(project, form)


def _new_task_page(project, form: dict):
    return render_template("projects/task_new.html", project=project, form=form, priorities=Priority.ALL,
                           estimates=ESTIMATE_CHOICES, stages=sorted(project.stages, key=lambda s: s.position),
                           filters=task_service.TaskFilter(request.args).as_args())


@bp.route("/tasks/<int:task_id>", methods=["POST"])
@login_required
def update(task_id: int):
    """Save the task panel's form. A refused save (a WIP limit, a teammate's change, a field to correct) shows
    the board again with the panel holding what was typed, as the "Add task" form does, so nothing is lost."""
    task = task_service.get_task(current_user, task_id)
    project_id = task.project_id
    try:
        task_service.update_task(current_user, task, request.form.get("title", ""),
                                 request.form.get("description", ""), request.form.get("priority", "medium"),
                                 request.form.get("due_date"), request.form.getlist("assignees"),
                                 request.form.getlist("labels"),
                                 request.form.get("stage_id"),  # "Move to" control, also for touch devices
                                 request.form.get("version", type=parse_id),  # the task's version the form shows
                                 estimate=request.form.get("estimate"))
    except ServiceError as error:
        if wants_json():
            raise
        project = project_service.get_project_with_board(current_user, project_id)  # or the error page
        flash(error.message, "error")
        return board_page(project, task_id, posted_task_form()), error.status_code
    flash("Task saved.", "success")
    return _board(task)


@bp.route("/tasks/<int:task_id>/duplicate", methods=["POST"])
@login_required
def duplicate(task_id: int):
    """The panel's Duplicate button (FR-24): the board then shows the copy's panel."""
    task = task_service.get_task(current_user, task_id)
    copy = task_service.duplicate_task(current_user, task)
    flash(f"Duplicated as {copy.code}.", "success")
    return _board(copy)


@bp.route("/tasks/<int:task_id>/reorder", methods=["POST"])
@login_required
def reorder(task_id: int):
    """The panel's Top / Up / Down / Bottom buttons: reordering without a mouse (FR-12, NFR-03)."""
    task = task_service.get_task(current_user, task_id)
    task_filter = task_service.TaskFilter(request.args, current_user)
    task_service.reorder_task(current_user, task, request.form.get("move", ""), task_filter)
    return _board(task, section="task-order")


@bp.route("/tasks/<int:task_id>/archive", methods=["POST"])
@login_required
def archive(task_id: int):
    task = task_service.get_task(current_user, task_id)
    archived = request.form.get("archived") == "1"
    task_service.set_archived(current_user, task, archived)
    flash(f"{task.code} {'archived' if archived else 'restored'}.", "success")
    return _board(task, open_panel=not archived)


@bp.route("/tasks/<int:task_id>/delete", methods=["POST"])
@login_required
def delete(task_id: int):
    task = task_service.get_task(current_user, task_id)
    project_id, code = task.project_id, task.code
    task_service.delete_task(current_user, task)
    flash(f"{code} deleted.", "success")
    return _board(project_id=project_id)


@bp.route("/tasks/<int:task_id>/subtasks", methods=["POST"])
@login_required
def add_subtask(task_id: int):
    task = task_service.get_task(current_user, task_id)
    task_service.add_subtask(current_user, task, request.form.get("title", ""))
    return _board(task, section="checklist")


@bp.route("/tasks/<int:task_id>/subtasks/<int:subtask_id>/toggle", methods=["POST"])
@login_required
def toggle_subtask(task_id: int, subtask_id: int):
    task = task_service.get_task(current_user, task_id)
    task_service.toggle_subtask(current_user, task, subtask_id)
    return _board(task, section="checklist")


@bp.route("/tasks/<int:task_id>/subtasks/<int:subtask_id>/delete", methods=["POST"])
@login_required
def delete_subtask(task_id: int, subtask_id: int):
    task = task_service.get_task(current_user, task_id)
    task_service.delete_subtask(current_user, task, subtask_id)
    return _board(task, section="checklist")


@bp.route("/tasks/<int:task_id>/comments", methods=["POST"])
@login_required
def add_comment(task_id: int):
    task = task_service.get_task(current_user, task_id)
    task_service.add_comment(current_user, task, request.form.get("body", ""))
    return _board(task, section="comments")


@bp.route("/tasks/<int:task_id>/comments/<int:comment_id>/edit", methods=["POST"])
@login_required
def edit_comment(task_id: int, comment_id: int):
    """The author's inline edit form (FR-25): the panel then shows the comment with its new text."""
    task = task_service.get_task(current_user, task_id)
    task_service.edit_comment(current_user, task, comment_id, request.form.get("body", ""))
    return _board(task, section=f"comment-{comment_id}")


@bp.route("/tasks/<int:task_id>/comments/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(task_id: int, comment_id: int):
    task = task_service.get_task(current_user, task_id)
    task_service.delete_comment(current_user, task, comment_id)
    return _board(task, section="comments")
