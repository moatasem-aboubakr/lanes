"""Tasks: create, edit, estimate, duplicate, move, assign, subtasks, comments, search and the board's order
(FR-10 … FR-16, FR-18, FR-19, FR-23, FR-24, FR-25, FR-27)."""
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from flask import current_app

import repositories
from models import ESTIMATE_CHOICES, MAX_INTEGER, Comment, Label, Priority, Project, Stage, Subtask, Task, User
from repositories import TaskCriteria
from . import permissions
from .board_sorting import DEFAULT_SORT, get_sort_strategy
from .errors import Conflict, NotFound, PermissionDenied, ValidationError
from .events import DomainEvent, publish
from .formatting import story_points
from .mentions import mentioned_members
from .parsing import clean_description, clean_text, parse_id, parse_int

MAX_DESCRIPTION = 5000
MAX_COMMENT = 2000
MAX_TITLE = 140
TASK_CHANGED = "This task was changed by someone else at the same time. Reload it and try again."
BOARD_CHANGED = "The board was changed by someone else at the same time. Reload it and try again."
EDITED_MEANWHILE = "{code} was changed by someone else while you were editing, so your edits were not saved."
NOT_MEMBERS = "Tasks can only be assigned to project members."
UNKNOWN_LABEL = "Unknown label for this project."
UNKNOWN_ESTIMATE = "Estimate must be one of 1, 2, 3, 5, 8, 13 or 21 points."
REORDER_SORTED = "Cards are reordered in manual order only: switch the board to Manual order first."
# A task code: "WEB-12" (project key and number), "#12" or "12", with the digits parse_id accepts, e.g. "١٢".
TASK_CODE_RE = re.compile(r"(?:(?P<key>[A-Za-z][A-Za-z0-9]{1,5})-|#)?(?P<number>\d+)")
DUE_FILTERS = ("overdue", "soon", "week", "none")
REORDER_MOVES = ("top", "up", "down", "bottom")


# ---------------------------------------------------------------- lookups
def get_task(user, task_id: int, permission: str = "project:view") -> Task:
    """The task ``task_id``, if ``user`` holds ``permission`` on its project.

    A task of a project the user is no member of is not found, exactly like a task that does not exist, so
    task ids cannot be probed (FR-06).
    """
    task = repositories.tasks.get(task_id)
    if task is None or permissions.role_of(user, task.project) is None:
        raise NotFound("Task not found.")
    permissions.require(user, task.project, permission)
    return task


def _stage(project: Project, stage_id) -> Stage:
    """The stage of ``project`` that ``stage_id`` names (an id, or its text from a form); NotFound otherwise."""
    number = parse_id(stage_id)
    stage = next((s for s in project.stages if s.id == number), None)
    if stage is None:
        raise NotFound("Stage not found.")
    return stage


def _parse_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except ValueError:
        raise ValidationError("Due date must be in YYYY-MM-DD format.") from None


def _clean_title(title: str) -> str:
    title = (title or "").strip()
    if not 1 <= len(title) <= MAX_TITLE:
        raise ValidationError(f"Title is required and must be at most {MAX_TITLE} characters.")
    return title


def _parse_estimate(value) -> int | None:
    """An estimate as chosen (FR-23): empty means no estimate, anything else must be one of ESTIMATE_CHOICES
    (as a number or its digits)."""
    if value in (None, ""):
        return None
    points = parse_int(value, 1, max(ESTIMATE_CHOICES))
    if points not in ESTIMATE_CHOICES:
        raise ValidationError(UNKNOWN_ESTIMATE)
    return points


def _ids(values, message: str) -> set[int]:
    """The ids a form submitted (ids, or their text); a value that is no id is refused with ``message``."""
    ids = {parse_id(value) for value in values or []}
    if None in ids:
        raise ValidationError(message)
    return ids


def _members_by_ids(project: Project, ids) -> list[User]:
    """The members ``ids`` name (UC-14 E1): anything else is refused, never silently dropped."""
    wanted = _ids(ids, NOT_MEMBERS)
    members = [m.user for m in project.memberships if m.user_id in wanted]
    if len(members) != len(wanted):
        raise ValidationError(NOT_MEMBERS)
    return members


def _labels_by_ids(project: Project, ids) -> list[Label]:
    """The labels of ``project`` that ``ids`` name: anything else is refused, never silently dropped."""
    wanted = _ids(ids, UNKNOWN_LABEL)
    labels = [lbl for lbl in project.labels if lbl.id in wanted]
    if len(labels) != len(wanted):
        raise ValidationError(UNKNOWN_LABEL)
    return labels


def _check_wip(stage: Stage, incoming: Task | None = None) -> None:
    if stage.wip_limit is None:
        return
    current = [t for t in stage.active_tasks if t is not incoming]
    if len(current) >= stage.wip_limit:
        raise ValidationError(
            f"“{stage.name}” has reached its WIP limit of {stage.wip_limit}. "
            "Finish or move a task first, or raise the limit.")


def _notify_assigned(task: Task, actor, users) -> None:
    if users:
        publish(DomainEvent("task.assigned", task.project, actor,
                            f"assigned {', '.join(u.name for u in users)} to {task.code}",
                            "task", task.id, {"task": task, "users": list(users)}))


@contextmanager
def _board_change(project: Project, collision: str) -> Iterator[None]:
    """A unit of work that changes tasks on ``project``'s board: their fields, places, checklists or comments.

    It first takes the project's write lock (permissions.changing), so task numbers, positions, WIP limits and
    task versions are checked against what concurrent requests committed (NFR-04), and an archived project
    refuses it (FR-04). A write that still collides with one, such as a task deleted meanwhile, is a Conflict
    with the message ``collision``.
    """
    try:
        with permissions.changing(project):
            yield
    except (repositories.DuplicateError, repositories.ConcurrentChangeError):
        raise Conflict(collision) from None


# ---------------------------------------------------------------- create / edit
def create_task(actor, project: Project, title: str, stage_id=None, description: str = "",
                priority: str = Priority.MEDIUM, due_date=None, assignee_ids=None, label_ids=None,
                estimate=None) -> Task:
    """Create a task at the end of the stage ``stage_id`` (an id, or its text from a form; by default the first
    stage), with its assignees, labels and estimate chosen at once (UC-12 alternative flows 1a and 1b)."""
    permissions.require(actor, project, "task:create")
    title = _clean_title(title)
    description = clean_description(description, MAX_DESCRIPTION)
    if priority not in Priority.ALL:
        raise ValidationError("Choose a valid priority.")
    due = _parse_date(due_date)
    points = _parse_estimate(estimate)
    with _board_change(project, BOARD_CHANGED):
        if stage_id in (None, ""):
            stage = min(project.stages, key=lambda s: s.position)
        else:
            stage = _stage(project, stage_id)
        _check_wip(stage)
        # Resolve everything that queries the DB *before* building the Task, so
        # autoflush never sees a half-initialised object.
        assignees = _members_by_ids(project, assignee_ids)
        labels = _labels_by_ids(project, label_ids)
        number, position = project.next_task_number(), len(stage.tasks)
        task = repositories.tasks.add(Task(
            project=project, stage=stage, title=title, number=number, description=description, priority=priority,
            due_date=due, estimate=points, position=position, created_by=actor, assignees=assignees, labels=labels))
        task.mark_stage_change()
        repositories.flush()  # the events record the new task's id
        publish(DomainEvent("task.created", project, actor, f"created {task.code} “{task.title}” in {stage.name}",
                            "task", task.id))
        _notify_assigned(task, actor, [u for u in task.assignees if u.id != actor.id])
        project.updated_at = task.created_at
    return task


def duplicate_task(actor, task: Task) -> Task:
    """Copy ``task`` to the end of its stage (FR-24): the next code of the project, the title "Copy of <title>"
    (cut to the title's limit), the same description, priority, due date, estimate, labels and assignees, and
    its checklist items unticked in their order. Comments and history stay with the original; the copy is not
    archived and ``actor`` is its creator.

    A stage at its WIP limit refuses the copy (FR-08), as does an archived project (FR-04). The assignees other
    than ``actor`` are notified as for any assignment (FR-13).
    """
    project = task.project
    permissions.require(actor, project, "task:create")
    with _board_change(project, BOARD_CHANGED):
        stage = task.stage
        _check_wip(stage)
        copy = repositories.tasks.add(Task(
            project=project, stage=stage, number=project.next_task_number(), position=len(stage.tasks),
            title=f"Copy of {task.title}"[:MAX_TITLE].rstrip(), description=task.description,
            priority=task.priority, due_date=task.due_date, estimate=task.estimate, created_by=actor,
            assignees=list(task.assignees), labels=list(task.labels),
            subtasks=[Subtask(title=item.title, position=index) for index, item in enumerate(task.subtasks)]))
        copy.mark_stage_change()
        repositories.flush()  # the events record the copy's id
        publish(DomainEvent("task.duplicated", project, actor, f"duplicated {task.code} as {copy.code}",
                            "task", copy.id))
        _notify_assigned(copy, actor, [u for u in copy.assignees if u.id != actor.id])
        project.updated_at = copy.created_at
    return copy


def update_task(actor, task: Task, title: str, description: str, priority: str, due_date,
                assignee_ids=None, label_ids=None, stage_id=None, version: int | None = None,
                estimate=None) -> Task:
    """Save the task form; a ``stage_id`` (an id, or its text from the form) other than the task's stage also
    moves it to the end of that column. Like the assignees and labels, the estimate stays as it is when
    ``estimate`` is None; "" removes it (FR-23).

    The edits and the move are one unit of work: if the move is refused (e.g. by a WIP limit), nothing is saved.
    ``version`` is the task's version when the form was opened: if someone else changed the task since,
    nothing is saved, so their change is never undone unseen (Conflict). That is also the answer when such a
    form names a stage, member or label that is gone meanwhile. A save that would change nothing (such as the
    second click of a double-clicked Save) saves nothing and is no conflict. A save that still collides with a
    concurrent change, such as the task being deleted meanwhile, is a Conflict too.
    """
    permissions.require(actor, task.project, "task:edit")
    title = _clean_title(title)
    description = clean_description(description, MAX_DESCRIPTION)
    if priority not in Priority.ALL:
        raise ValidationError("Choose a valid priority.")
    new_due = _parse_date(due_date)
    points = _parse_estimate(estimate)
    with _board_change(task.project, TASK_CHANGED):
        stale = version is not None and version != task.version
        try:
            target = None if stage_id in (None, "") else _stage(task.project, stage_id)
            new_assignees = task.assignees if assignee_ids is None else _members_by_ids(task.project, assignee_ids)
            new_labels = task.labels if label_ids is None else _labels_by_ids(task.project, label_ids)
        except (NotFound, ValidationError):
            if stale:  # the form offered a stage, member or label that was deleted or removed since
                raise Conflict(EDITED_MEANWHILE.format(code=task.code)) from None
            raise
        new_estimate = task.estimate if estimate is None else points
        changes = [change for change, changed in (
            ("title", title != task.title),
            ("description", description != clean_text(task.description)),
            (f"priority → {priority}", priority != task.priority),
            (f"due date → {new_due.isoformat() if new_due else 'none'}", new_due != task.due_date),
            (f"estimate → {story_points(new_estimate) if new_estimate else 'none'}", new_estimate != task.estimate),
            ("assignees", set(new_assignees) != set(task.assignees)),
            ("labels", set(new_labels) != set(task.labels)),
        ) if changed]
        moves = target is not None and target.id != task.stage_id
        if not changes and not moves:
            return task
        if stale:
            raise Conflict(EDITED_MEANWHILE.format(code=task.code))
        if changes:
            added = [u for u in new_assignees if u not in task.assignees and u.id != actor.id]
            task.title, task.description, task.priority, task.due_date = title, description, priority, new_due
            task.estimate, task.assignees, task.labels = new_estimate, new_assignees, new_labels
            task.mark_changed()
            _notify_assigned(task, actor, added)
            publish(DomainEvent("task.updated", task.project, actor,
                                f"updated {task.code}: {', '.join(changes)}", "task", task.id))
        if moves:
            move_task(actor, task, target.id)
    return task


def move_task(actor, task: Task, stage_id, position: int | None = None) -> Task:
    """Move a task to the stage ``stage_id`` at index ``position`` of the stage's full order, archived tasks
    included (FR-12): 0 is the top, and None or an index past the last task the end of the column.

    Positions in the source and target columns are renumbered 0..n so the
    order stays consistent even after concurrent moves (NFR-04).
    """
    project = task.project
    permissions.require(actor, project, "task:move")
    with _board_change(project, TASK_CHANGED):
        target = _stage(project, stage_id)
        if position is not None and not 0 <= position <= MAX_INTEGER:
            raise ValidationError(f"position must be a whole number from 0 to {MAX_INTEGER}.")
        source = task.stage
        if target.id != source.id and not task.is_archived:  # archived tasks do not count towards a limit
            _check_wip(target, incoming=task)

        source_list = sorted(source.tasks, key=lambda t: t.position)
        old_index = source_list.index(task)
        source_list.remove(task)
        target_list = source_list if target.id == source.id else \
            [t for t in sorted(target.tasks, key=lambda t: t.position) if t.id != task.id]
        position = len(target_list) if position is None else min(position, len(target_list))
        target_list.insert(position, task)

        task.stage = target
        for index, item in enumerate(target_list):
            item.position = index
        if target.id != source.id:
            for index, item in enumerate(source_list):
                item.position = index
            task.mark_stage_change()
            task.mark_changed()
            publish(DomainEvent("task.moved", project, actor,
                                f"moved {task.code} from {source.name} to {target.name}", "task", task.id))
        elif position != old_index:  # reordered within its column; the other cards only got renumbered
            task.touch()
    return task


def reorder_task(actor, task: Task, move: str, task_filter: "TaskFilter") -> Task:
    """Move ``task`` within its column without dragging it (FR-12, NFR-03): to the "top" or the "bottom", or
    "up" or "down" past the neighbouring card that the board shows with ``task_filter``.

    Like a drop next to that card, the move names the task's place in the column's full order, archived and
    filtered-out tasks included (see move_task); with no card to pass, nothing changes. Like dragging, it needs
    a board in an order that allows reordering, the manual one (FR-27).
    """
    permissions.require(actor, task.project, "task:move")
    if move not in REORDER_MOVES:
        raise ValidationError("Choose whether to move the task to the top, up, down or to the bottom.")
    if not task_filter.sort.allows_reorder:
        raise ValidationError(REORDER_SORTED)
    with _board_change(task.project, TASK_CHANGED):
        column = sorted(task.stage.tasks, key=lambda t: t.position)
        index = column.index(task)
        shown = {t.id for t in board_tasks(task.project, task_filter)[task.stage_id]}
        above = [i for i, t in enumerate(column) if i < index and t.id in shown]
        below = [i for i, t in enumerate(column) if i > index and t.id in shown]
        place = {"top": 0, "up": above[-1] if above else index, "down": below[0] if below else index,
                 "bottom": len(column) - 1}[move]
        move_task(actor, task, task.stage_id, place)
    return task


def active_task_counts(project: Project) -> dict[int, int]:
    """How many unarchived tasks each stage of ``project`` holds (its column counter), by stage id."""
    return repositories.tasks.active_counts(project)


def set_archived(actor, task: Task, archived: bool) -> Task:
    """Archive or restore a task (FR-11); repeating either changes nothing. A restored task counts towards its
    stage's WIP limit again, so a full stage refuses it (FR-08)."""
    permissions.require(actor, task.project, "task:edit")
    with _board_change(task.project, TASK_CHANGED):
        if task.is_archived == archived:  # e.g. a second click, or another member was quicker
            return task
        if not archived:
            _check_wip(task.stage)
        task.is_archived = archived
        task.mark_changed()
        verb = "archived" if archived else "restored"
        publish(DomainEvent(f"task.{verb}", task.project, actor, f"{verb} {task.code}", "task", task.id))
    return task


def delete_task(actor, task: Task) -> None:
    project = task.project
    permissions.require(actor, project, "task:edit")
    if task.created_by_id != actor.id and not permissions.can(actor, project, "task:delete_any"):
        raise PermissionDenied("Only the task creator or a project admin can delete this task.")
    with _board_change(project, TASK_CHANGED):
        code, title, stage = task.code, task.title, task.stage
        repositories.tasks.delete(task)  # its notifications go too (ON DELETE CASCADE)
        remaining = sorted((t for t in stage.tasks if t is not task), key=lambda t: t.position)
        for index, item in enumerate(remaining):
            item.position = index
        publish(DomainEvent("task.deleted", project, actor, f"deleted {code} “{title}”", "task", None))


# ---------------------------------------------------------------- subtasks
def add_subtask(actor, task: Task, title: str) -> Subtask:
    """Add an item at the end of the task's checklist (FR-15). It comes back with its id, so it can be ticked at
    once, also inside a larger unit of work (such as loading the sample data)."""
    permissions.require(actor, task.project, "task:edit")
    title = _clean_title(title)
    with _board_change(task.project, TASK_CHANGED):
        # After the last item, also when earlier items were deleted: positions are not renumbered on delete.
        position = max((s.position for s in task.subtasks), default=-1) + 1
        subtask = repositories.subtasks.add(Subtask(task=task, title=title, position=position))
        task.touch()
        repositories.flush()
    return subtask


def _get_subtask(task: Task, subtask_id: int) -> Subtask:
    subtask = repositories.subtasks.get(subtask_id)
    if subtask is None or subtask.task_id != task.id:
        raise NotFound("Checklist item not found.")
    return subtask


def toggle_subtask(actor, task: Task, subtask_id: int) -> Subtask:
    permissions.require(actor, task.project, "task:edit")
    subtask = _get_subtask(task, subtask_id)
    with _board_change(task.project, TASK_CHANGED):
        subtask.is_done = not subtask.is_done
        task.touch()
        done, total = task.subtask_progress
        if subtask.is_done and done == total:
            publish(DomainEvent("task.checklist_done", task.project, actor,
                                f"completed every checklist item on {task.code}", "task", task.id))
    return subtask


def delete_subtask(actor, task: Task, subtask_id: int) -> None:
    permissions.require(actor, task.project, "task:edit")
    subtask = _get_subtask(task, subtask_id)
    with _board_change(task.project, TASK_CHANGED):
        repositories.subtasks.delete(subtask)
        task.touch()


# ---------------------------------------------------------------- comments
def _clean_comment(body: str) -> str:
    """A comment's text as typed (FR-16): 1–2,000 characters, counting a line break once as the browser does."""
    body = clean_text(body)
    if not 1 <= len(body) <= MAX_COMMENT:
        raise ValidationError("Comment must be between 1 and 2000 characters.")
    return body


def _get_comment(task: Task, comment_id: int) -> Comment:
    comment = repositories.comments.get(comment_id)
    if comment is None or comment.task_id != task.id:
        raise NotFound("Comment not found.")
    return comment


def add_comment(actor, task: Task, body: str) -> Comment:
    """Post a comment (FR-16); the members it @mentions are notified, never its author (see services.mentions)."""
    permissions.require(actor, task.project, "task:comment")
    body = _clean_comment(body)
    mentioned = [u for u in mentioned_members(task.project, body) if u.id != actor.id]
    with _board_change(task.project, TASK_CHANGED):
        comment = repositories.comments.add(Comment(task=task, author=actor, body=body))
        task.touch()
        publish(DomainEvent("comment.created", task.project, actor, f"commented on {task.code}", "task", task.id,
                            {"task": task, "mentioned": mentioned, "comment": comment}))
    return comment


def can_edit_comment(user, comment: Comment) -> bool:
    """Whether ``user`` may edit ``comment``, exactly as edit_comment decides: its author, while they may comment
    on the project and the project is not archived. The task panel offers the Edit control only then (FR-06)."""
    return comment.author_id == user.id and permissions.allowed(user, comment.task.project, "task:comment")


def edit_comment(actor, task: Task, comment_id: int, body: str) -> Comment:
    """Change the text of ``actor``'s own comment (FR-25); nobody else may, not even an admin, who may delete it.

    The new text follows the rules of a new comment (FR-16), and saving the same text again changes nothing.
    Of the members the new text mentions, only those the old text did not mention are notified, never the author.
    """
    permissions.require(actor, task.project, "task:comment")
    comment = _get_comment(task, comment_id)
    if comment.author_id != actor.id:
        raise PermissionDenied("You can only edit your own comments.")
    body = _clean_comment(body)
    with _board_change(task.project, TASK_CHANGED):  # the text is read afresh under the project's lock
        before = clean_text(comment.body)
        if body == before:  # e.g. Save without a change, or the second click of a double click
            return comment
        mentioned_before = mentioned_members(task.project, before)
        newly = [u for u in mentioned_members(task.project, body) if u not in mentioned_before and u.id != actor.id]
        comment.edit(body)
        task.touch()
        publish(DomainEvent("comment.edited", task.project, actor, f"edited a comment on {task.code}", "task",
                            task.id, {"task": task, "mentioned": newly, "comment": comment}))
    return comment


def _authors_or_admins(user, comment: Comment) -> bool:
    """Authors of any role may delete their own comments, project admins anyone's."""
    return comment.author_id == user.id or permissions.can(user, comment.task.project, "task:delete_any")


def can_delete_comment(user, comment: Comment) -> bool:
    """Whether ``user`` may delete ``comment``, exactly as delete_comment decides: the task panel offers the
    control only then (FR-06), so never in an archived project (FR-04)."""
    return _authors_or_admins(user, comment) and not comment.task.project.is_archived


def delete_comment(actor, task: Task, comment_id: int) -> None:
    comment = _get_comment(task, comment_id)
    if not _authors_or_admins(actor, comment):
        raise PermissionDenied("You can only delete your own comments.")
    with _board_change(task.project, TASK_CHANGED):  # refused while the project is archived
        repositories.comments.delete(comment)
        task.touch()


# ---------------------------------------------------------------- search & filter
class TaskFilter:
    """Parsed board / search filters (FR-18) and the board's order (FR-27), built from request args.

    Each filter attribute holds a choice as the filter bar shows it, or "" when there is none: a value that is
    no valid choice (an unknown priority, an assignee or label that is no id) is ignored. ``sort`` is the
    board's sort strategy, manual order unless the args name another one. ``criteria()`` turns the filters into
    the task repository's search criteria, ``as_args()`` the filters and the order into the query of links that
    keep them.
    """

    def __init__(self, args=None, current_user=None):
        args = args or {}
        self.q = (args.get("q") or "").strip()[:100]
        assignee = args.get("assignee") or ""
        self.assignee = assignee if assignee in ("me", "none") else _id_text(assignee)
        self.label = _id_text(args.get("label"))
        self.priority = _choice(args.get("priority"), Priority.ALL)
        self.due = _choice(args.get("due"), DUE_FILTERS)
        self.show_archived = args.get("archived") == "1"
        self.sort = get_sort_strategy(args.get("sort"))
        self.current_user = current_user

    @property
    def active(self) -> bool:
        """Whether a filter narrows the tasks (an order narrows none)."""
        return any(name != "sort" for name in self.as_args())

    def as_args(self) -> dict[str, str]:
        """The chosen filters and order as query arguments, for links and redirects that keep the board as it is
        shown (FR-18, FR-27); the default order is left out.

        Only these keys, never the rest of a request's query: there "project_id", "endpoint" or "_method"
        would clash with url_for's own arguments.
        """
        args = {"q": self.q, "assignee": self.assignee, "label": self.label, "priority": self.priority,
                "due": self.due, "archived": "1" if self.show_archived else "",
                "sort": "" if self.sort is DEFAULT_SORT else self.sort.key}
        return {name: value for name, value in args.items() if value}

    def criteria(self) -> TaskCriteria:
        """The filters as repository criteria."""
        code = TASK_CODE_RE.fullmatch(self.q)
        number = parse_id(code["number"]) if code else None
        first_due, last_due = self._due_window()
        return TaskCriteria(
            text=self.q,
            project_key=code["key"].upper() if number is not None and code["key"] else None,
            number=number,
            assignee_id=self._assignee_id(),
            unassigned=self.assignee == "none",
            label_id=parse_id(self.label),
            priority=self.priority or None,
            first_due=first_due,
            last_due=last_due,
            without_due_date=self.due == "none",
            open_only=self.due in ("overdue", "soon", "week"),  # a task in a done stage is not due any more
            include_archived=self.show_archived,
        )

    def _assignee_id(self) -> int | None:
        if self.assignee == "me":
            return self.current_user.id if self.current_user else None
        return parse_id(self.assignee)

    def _due_window(self) -> tuple[date | None, date | None]:
        """The first and last due date (both included) the due filter asks for."""
        today = date.today()
        if self.due == "overdue":
            return None, today - timedelta(days=1)
        if self.due == "soon":
            return today, today + timedelta(days=current_app.config.get("DUE_SOON_DAYS", 2))
        if self.due == "week":
            return today, today + timedelta(days=7)
        return None, None


def _id_text(value) -> str:
    """The id ``value`` names, written in ASCII digits ("١٢" becomes "12"), or "" when it names none."""
    number = parse_id(value)
    return "" if number is None else str(number)


def _choice(value, choices) -> str:
    return value if value in choices else ""


def board_tasks(project: Project, task_filter: TaskFilter) -> dict[int, list[Task]]:
    """The tasks the filters let through, grouped by stage id, each column in the filter's order (FR-27)."""
    grouped: dict[int, list[Task]] = {s.id: [] for s in project.stages}
    for task in repositories.tasks.for_board(project, task_filter.criteria()):
        grouped.setdefault(task.stage_id, []).append(task)
    return {stage_id: task_filter.sort.sort(tasks) for stage_id, tasks in grouped.items()}


def search_all(user, task_filter: TaskFilter, limit: int = 100) -> list[Task]:
    return repositories.tasks.search(user, task_filter.criteria(), limit)


def my_tasks(user, include_done: bool = False) -> dict[str, list[Task]]:
    """Tasks assigned to ``user`` across active projects, grouped by urgency (FR-19)."""
    groups = {"overdue": [], "soon": [], "later": [], "none": [], "done": []}
    for task in repositories.tasks.assigned_to(user):
        if task.is_done:
            if include_done:
                groups["done"].append(task)
            continue
        groups[task.due_status or "none"].append(task)
    for key, items in groups.items():
        items.sort(key=lambda t: (t.due_date or date.max, Priority.WEIGHT.get(t.priority, 9)))
    return groups
