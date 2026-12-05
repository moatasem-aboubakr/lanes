"""Customizable Kanban stages, WIP limits and labels (FR-07, FR-08, FR-09).

Every change to the stages and labels takes the project's write lock first (permissions.changing) and only
then checks the rules (at most 12 stages, unique names, one done stage, a project that is not archived)
against the project as it is, so concurrent requests cannot break them (NFR-04). The database's unique
indexes are the last line of defence.
"""
import repositories
from models import LABEL_COLORS, Label, Project, Stage, utcnow
from . import permissions
from .errors import Conflict, NotFound, ValidationError
from .events import DomainEvent, publish
from .parsing import parse_id, parse_int

MAX_STAGES = 12
LABEL_TAKEN = "A label with that name already exists."
STAGE_TAKEN = "A stage with that name already exists."
STAGES_CHANGED = "The stages were changed by someone else at the same time. Reload the page and try again."


def _clean_name(name: str, limit: int = 40) -> str:
    name = (name or "").strip()
    if not 1 <= len(name) <= limit:
        raise ValidationError(f"Name must be between 1 and {limit} characters.")
    return name


def _parse_wip(value) -> int | None:
    """A WIP limit as typed: empty means no limit, anything else must be a whole number from 1 to 99 (FR-08).

    "0" is refused like any other number outside 1-99; it does not mean "no limit".
    """
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    wip = parse_int(text, 1, 99)
    if wip is None:
        raise ValidationError("WIP limit must be a whole number from 1 to 99 (leave it empty for no limit).")
    return wip


def get_stage(project: Project, stage_id) -> Stage:
    """The stage of ``project`` that ``stage_id`` names (an id, or its text from a form); NotFound otherwise."""
    number = parse_id(stage_id)
    stage = None if number is None else repositories.stages.get(number)
    if stage is None or stage.project_id != project.id:
        raise NotFound("Stage not found.")
    return stage


def _name_taken(project: Project, name: str, renamed: Stage | None = None) -> bool:
    """Another stage of ``project`` than ``renamed`` has ``name``, ignoring case."""
    return any(s is not renamed and s.name.lower() == name.lower() for s in project.stages)


def _renumber(project: Project) -> None:
    for index, stage in enumerate(sorted(project.stages, key=lambda s: s.position)):
        stage.position = index


def add_stage(actor, project: Project, name: str, wip_limit=None) -> Stage:
    permissions.require(actor, project, "stage:manage")
    name = _clean_name(name)
    wip = _parse_wip(wip_limit)
    try:
        with permissions.changing(project):
            if len(project.stages) >= MAX_STAGES:
                raise ValidationError(f"A board can have at most {MAX_STAGES} stages.")
            if _name_taken(project, name):
                raise Conflict(STAGE_TAKEN)
            # New stages go just before the "done" stage so the flow stays natural.
            done = next((s for s in project.stages if s.is_done), None)
            position = done.position if done else len(project.stages)
            for stage in project.stages:
                if stage.position >= position:
                    stage.position += 1
            stage = repositories.stages.add(Stage(project=project, name=name, position=position, wip_limit=wip))
            repositories.flush()  # the event records the new stage's id
            _renumber(project)
            publish(DomainEvent("stage.created", project, actor, f"added stage {name}", "stage", stage.id))
    except repositories.DuplicateError:  # the name index: taken by a request that did not wait for the lock
        raise Conflict(STAGE_TAKEN) from None
    return stage


def update_stage(actor, project: Project, stage_id: int, name: str, wip_limit=None,
                 is_done: bool | None = None) -> Stage:
    """Rename a stage, set its WIP limit, or make it the done stage (or not); a save that changes nothing is not
    recorded (FR-17)."""
    permissions.require(actor, project, "stage:manage")
    name = _clean_name(name)
    wip = _parse_wip(wip_limit)
    try:
        with permissions.changing(project):
            stage = get_stage(project, stage_id)
            if _name_taken(project, name, renamed=stage):
                raise Conflict(STAGE_TAKEN)
            moves_done_flag = is_done is not None and is_done != stage.is_done
            if name == stage.name and wip == stage.wip_limit and not moves_done_flag:
                return stage
            summary = f"renamed stage {stage.name} to {name}" if name != stage.name else f"updated stage {name}"
            stage.name, stage.wip_limit = name, wip
            if moves_done_flag:
                _set_done_stage(project, stage if is_done else None)
            publish(DomainEvent("stage.updated", project, actor, summary, "stage", stage.id))
    except repositories.DuplicateError:  # a unique index: a request that did not wait for the lock got there first
        raise Conflict(STAGES_CHANGED) from None
    return stage


def _set_done_stage(project: Project, done: Stage | None) -> None:
    """Make ``done`` the project's only done stage, or leave the project without one (FR-07).

    Completion follows the flag (FR-12): the tasks of a stage that stops being the done stage are no longer
    completed, and those of the new done stage are completed now unless they already have a completion time.
    """
    for stage in project.stages:
        if stage.is_done and stage is not done:
            stage.is_done = False
            for task in stage.tasks:
                task.completed_at = None
    repositories.flush()  # the database allows one done stage per project: clear the old flag before the new
    if done is not None:
        done.is_done = True
        now = utcnow()
        for task in done.tasks:
            task.completed_at = task.completed_at or now


def move_stage(actor, project: Project, stage_id: int, direction: int) -> None:
    permissions.require(actor, project, "stage:manage")
    with permissions.changing(project):
        stages = sorted(project.stages, key=lambda s: s.position)
        stage = get_stage(project, stage_id)
        index = stages.index(stage)
        target = index + (1 if direction > 0 else -1)
        if not 0 <= target < len(stages):
            return
        stages[index], stages[target] = stages[target], stages[index]
        for position, item in enumerate(stages):
            item.position = position
        publish(DomainEvent("stage.reordered", project, actor, f"moved stage {stage.name}", "stage", stage.id))


def delete_stage(actor, project: Project, stage_id: int, move_to_id=None) -> None:
    """Delete a stage; its tasks go to the end of the stage ``move_to_id`` (an id, or its text from the form),
    which must have room for them (FR-08)."""
    permissions.require(actor, project, "stage:manage")
    with permissions.changing(project):
        stage = get_stage(project, stage_id)
        if len(project.stages) <= 1:
            raise ValidationError("A board needs at least one stage.")
        tasks = list(stage.tasks)
        if tasks:
            if move_to_id in (None, ""):
                raise ValidationError("Choose where to move this stage's tasks.")
            target = get_stage(project, move_to_id)
            if target.id == stage.id:
                raise ValidationError("Choose a different stage for the tasks.")
            _check_room(target, sum(1 for task in tasks if not task.is_archived))
            start = len(target.tasks)
            for offset, task in enumerate(tasks):
                task.stage = target
                task.position = start + offset
                task.mark_stage_change()
                task.mark_changed()
        name = stage.name
        project.stages.remove(stage)
        repositories.stages.delete(stage)
        _renumber(project)
        publish(DomainEvent("stage.deleted", project, actor, f"deleted stage {name}", "stage", stage_id))


def _check_room(target: Stage, incoming: int) -> None:
    """Refuse to move ``incoming`` active tasks into ``target`` if they would put it over its WIP limit."""
    if incoming and target.wip_limit is not None and len(target.active_tasks) + incoming > target.wip_limit:
        tasks = f"{incoming} active task{'' if incoming == 1 else 's'}"
        raise ValidationError(
            f"“{target.name}” has no room for this stage's {tasks}: its WIP limit is {target.wip_limit} and it "
            f"already holds {len(target.active_tasks)}. Choose another stage, raise its limit or move tasks first.")


# ---------------------------------------------------------------- labels
def add_label(actor, project: Project, name: str, color: str) -> Label:
    permissions.require(actor, project, "label:manage")
    name = _clean_name(name, 24)
    with permissions.changing(project):
        if any(lbl.name.lower() == name.lower() for lbl in project.labels):
            raise Conflict(LABEL_TAKEN)
        label = repositories.labels.add(
            Label(project=project, name=name, color=color if color in LABEL_COLORS else LABEL_COLORS[0]))
        try:
            repositories.flush()
        except repositories.DuplicateError:  # created by a request that did not wait for the lock
            raise Conflict(LABEL_TAKEN) from None
        publish(DomainEvent("label.created", project, actor, f"created label {name}", "label", label.id))
    return label


def delete_label(actor, project: Project, label_id: int) -> None:
    """Delete a label; its tasks lose it, which makes their open task forms outdated (see Task.mark_changed)."""
    permissions.require(actor, project, "label:manage")
    with permissions.changing(project):
        label = repositories.labels.get(label_id)
        if label is None or label.project_id != project.id:
            raise NotFound("Label not found.")
        for task in repositories.tasks.labelled(label):
            task.mark_changed()
        repositories.labels.delete(label)  # tasks lose it too (task_labels: ON DELETE CASCADE)
        publish(DomainEvent("label.deleted", project, actor, f"deleted label {label.name}", "label", label_id))
