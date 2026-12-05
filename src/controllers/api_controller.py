"""JSON endpoints used by the board's JavaScript (FR-12 drag-and-drop).

The CSRF token travels in the ``X-CSRFToken`` header.
"""
from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required

from services import task_service
from services.errors import ValidationError

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.route("/tasks/<int:task_id>")
@login_required
def task_detail(task_id: int):
    task = task_service.get_task(current_user, task_id)
    return jsonify(task.to_dict())


@bp.route("/tasks/<int:task_id>/move", methods=["POST"])
@login_required
def move(task_id: int):
    """Move the task to ``stage_id`` at ``position`` (SRS 3.5.3): the body must be a JSON object, and both values
    JSON integers. A body that is no valid JSON, or is nested too deeply to read, counts as missing."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or "stage_id" not in payload or "position" not in payload:
        raise ValidationError("stage_id and position are required.")
    task = task_service.get_task(current_user, task_id)
    stage_id, position = payload["stage_id"], payload["position"]
    if not (_is_integer(stage_id) and _is_integer(position)):
        raise ValidationError("stage_id and position must be integers.")
    task = task_service.move_task(current_user, task, stage_id, position)
    return jsonify({"task": task.to_dict(), "stage_counts": task_service.active_task_counts(task.project)})


def _is_integer(value) -> bool:
    """A JSON integer: not a string, a fraction, Infinity or NaN, nor true or false (which Python counts as ints)."""
    return isinstance(value, int) and not isinstance(value, bool)
