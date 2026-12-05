"""Data access for tasks, their checklists and comments, including the translation of search criteria to SQL."""
from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import selectinload

from extensions import db
from models import Comment, Label, Membership, Project, Stage, Subtask, Task, User
from .base import BaseRepository, contains, id_equals

# What a board card shows (its project and stage come with the board).
CARD = (selectinload(Task.labels), selectinload(Task.assignees), selectinload(Task.subtasks),
        selectinload(Task.comments))
# What a task row on the search, My tasks and Home pages shows.
ROW = (selectinload(Task.project), selectinload(Task.stage), selectinload(Task.labels),
       selectinload(Task.assignees))
# What the project statistics and the CSV export read.
REPORT = (selectinload(Task.stage), selectinload(Task.assignees), selectinload(Task.labels))


@dataclass(frozen=True)
class TaskCriteria:
    """Which tasks a board filter or search asks for; ``task_service.TaskFilter`` builds it from request args."""

    text: str = ""                    # in the title or description, or the task code it spells:
    project_key: str | None = None    # "WEB-12" is project key WEB and number 12, "#12" and "12" number 12
    number: int | None = None
    assignee_id: int | None = None
    unassigned: bool = False
    label_id: int | None = None
    priority: str | None = None
    first_due: date | None = None     # due-date window, both ends included
    last_due: date | None = None
    without_due_date: bool = False
    open_only: bool = False           # leave out the tasks in a done stage
    include_archived: bool = False


class TaskRepository(BaseRepository[Task]):
    model = Task

    def for_board(self, project: Project, criteria: TaskCriteria) -> list[Task]:
        """``project``'s tasks that match ``criteria``, in board order, with what their cards show."""
        query = (select(Task).where(Task.project_id == project.id, *_conditions(criteria))
                 .order_by(Task.position, Task.id).options(*CARD))
        return list(db.session.scalars(query))

    def search(self, member: User, criteria: TaskCriteria, limit: int) -> list[Task]:
        """Tasks that match ``criteria`` in the projects ``member`` belongs to, most recently updated first."""
        their_projects = select(Membership.project_id).where(Membership.user_id == member.id)
        query = (select(Task).where(Task.project_id.in_(their_projects), *_conditions(criteria))
                 .order_by(Task.updated_at.desc(), Task.id.desc()).limit(limit).options(*ROW))
        return list(db.session.scalars(query))

    def assigned_to(self, user: User) -> list[Task]:
        """Unarchived tasks assigned to ``user`` in projects that are not archived, oldest first (without an
        order, PostgreSQL returns them in a different one after an update)."""
        query = (select(Task).where(_assigned(user), Task.is_archived.is_(False),
                                    Task.project.has(Project.is_archived.is_(False)))
                 .order_by(Task.id).options(*ROW))
        return list(db.session.scalars(query))

    def assigned_in(self, project: Project, user: User) -> list[Task]:
        """``project``'s tasks that have ``user`` among their assignees."""
        query = (select(Task).where(Task.project_id == project.id, _assigned(user))
                 .options(selectinload(Task.assignees)))
        return list(db.session.scalars(query))

    def labelled(self, label: Label) -> list[Task]:
        """The tasks that carry ``label``."""
        return list(db.session.scalars(select(Task).where(Task.labels.any(Label.id == label.id))))

    def due_for_reminder(self, user: User, due_by: date) -> list[Task]:
        """Open tasks assigned to ``user`` in active projects that are due on or before ``due_by``, oldest first."""
        query = (select(Task).where(_assigned(user), Task.is_archived.is_(False), Task.due_date <= due_by,
                                    Task.stage.has(Stage.is_done.is_(False)),
                                    Task.project.has(Project.is_archived.is_(False)))
                 .order_by(Task.id).options(selectinload(Task.project)))
        return list(db.session.scalars(query))

    def active_counts(self, project: Project) -> dict[int, int]:
        """How many unarchived tasks each stage of ``project`` holds, by stage id (0 for an empty stage), in one
        grouped query."""
        query = (select(Stage.id, func.count(Task.id))
                 .outerjoin(Task, and_(Task.stage_id == Stage.id, Task.is_archived.is_(False)))
                 .where(Stage.project_id == project.id).group_by(Stage.id))
        return {stage_id: count for stage_id, count in db.session.execute(query)}

    def in_projects(self, projects: list[Project], include_archived: bool = False) -> list[Task]:
        """The tasks of ``projects`` with their stage, assignees and labels."""
        query = select(Task).where(Task.project_id.in_([project.id for project in projects]))
        if not include_archived:
            query = query.where(Task.is_archived.is_(False))
        return list(db.session.scalars(query.order_by(Task.id).options(*REPORT)))


class SubtaskRepository(BaseRepository[Subtask]):
    model = Subtask


class CommentRepository(BaseRepository[Comment]):
    model = Comment


def _assigned(user: User) -> ColumnElement[bool]:
    return Task.assignees.any(User.id == user.id)


def _conditions(criteria: TaskCriteria) -> list[ColumnElement[bool]]:
    """The WHERE conditions that select the tasks ``criteria`` asks for."""
    conditions = []
    if criteria.text:
        conditions.append(_text_matches(criteria))
    if criteria.unassigned:
        conditions.append(~Task.assignees.any())
    elif criteria.assignee_id is not None:
        conditions.append(Task.assignees.any(id_equals(User.id, criteria.assignee_id)))
    if criteria.label_id is not None:
        conditions.append(Task.labels.any(id_equals(Label.id, criteria.label_id)))
    if criteria.priority:
        conditions.append(Task.priority == criteria.priority)
    if criteria.without_due_date:
        conditions.append(Task.due_date.is_(None))
    if criteria.first_due is not None:
        conditions.append(Task.due_date >= criteria.first_due)
    if criteria.last_due is not None:
        conditions.append(Task.due_date <= criteria.last_due)
    if criteria.open_only:
        conditions.append(Task.stage.has(Stage.is_done.is_(False)))
    if not criteria.include_archived:
        conditions.append(Task.is_archived.is_(False))
    return conditions


def _text_matches(criteria: TaskCriteria) -> ColumnElement[bool]:
    """The title or description contains the text, or the task has the code the text spells."""
    matches = [contains(Task.title, criteria.text), contains(Task.description, criteria.text)]
    if criteria.number is not None:
        code = Task.number == criteria.number
        if criteria.project_key:
            code = and_(code, Task.project.has(Project.key == criteria.project_key))
        matches.append(code)
    return or_(*matches)
