"""Repository layer (bonus 1C): unit of work, health check, id guard, LIKE escaping, task search,
foreign keys, races with concurrent requests, database error messages, eager loading and the schema helper."""
from datetime import date

import pytest
from sqlalchemy import delete, func, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError

import repositories
from app import create_app
from extensions import db
from models import (LABEL_COLORS, ActivityLog, Comment, Label, Membership, Notification, Project, Stage, Subtask,
                    Task, User, task_assignees, task_labels)
from repositories.base import escape_like
from services import activity_service, admin_service, auth_service, project_service, stage_service, task_service
from services.errors import Conflict
from services.task_service import TaskFilter
from conftest import ON_POSTGRESQL, PASSWORD, count_queries


def _user(n: int) -> User:
    return User(name=f"User {n}", email=f"uow{n}@lanes.test", password_hash="not-a-real-hash")


# ---------------------------------------------------------------- unit of work and health check
def test_nested_transactions_commit_once_at_the_outermost_block(app):
    with repositories.transaction():
        outer = _user(1)
        db.session.add(outer)
        with repositories.transaction():
            db.session.add(_user(2))
        assert outer in db.session.new                  # the inner block neither flushed nor committed
    assert not db.session().in_transaction()           # the outermost block committed
    assert User.query.count() == 2


def test_an_error_anywhere_rolls_back_the_whole_unit(app):
    with pytest.raises(RuntimeError):
        with repositories.transaction():
            db.session.add(_user(1))
            with repositories.transaction():
                db.session.add(_user(2))
                raise RuntimeError("boom")
    assert User.query.count() == 0
    with repositories.transaction():                   # the nesting depth was reset: this block commits
        db.session.add(_user(3))
    assert not db.session().in_transaction() and User.query.count() == 1


def test_ping_is_false_when_the_database_cannot_be_reached(tmp_path):
    unreachable = f"sqlite:///{tmp_path / 'missing-folder' / 'lanes.db'}"
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": unreachable, "AUTO_CREATE_SCHEMA": False})
    with app.app_context():
        assert repositories.ping() is False


def test_ping_recovers_once_a_broken_connection_is_replaced(app):
    """A connection lost mid-session (e.g. a database restart) must not leave /healthz stuck at 503."""
    db.session.connection().invalidate()
    assert repositories.ping() is False
    assert repositories.ping() is True


# ---------------------------------------------------------------- id guard
@pytest.mark.parametrize("entity_id", [0, -1, 2**31, 2**63])
def test_ids_outside_the_integer_range_are_not_found_without_a_query(project, entity_id):
    """Regression: 2**63 overflowed SQLite (a 500) and 2**31 raises DataError on PostgreSQL."""
    plain = [repositories.users, repositories.projects, repositories.stages, repositories.labels,
             repositories.tasks, repositories.subtasks, repositories.comments, repositories.activity_logs,
             repositories.notifications]
    with count_queries() as statements:
        assert all(repository.get(entity_id) is None for repository in plain)
        assert repositories.projects.get_with_board(entity_id) is None
        assert repositories.memberships.get_for(project, entity_id) is None
    assert statements == []
    assert repositories.tasks.get(2**31 - 1) is None   # the largest possible id is still looked up


# ---------------------------------------------------------------- text search
@pytest.mark.parametrize("value, escaped", [
    ("plain words", "plain words"), ("100%", "100\\%"), ("snake_case", "snake\\_case"),
    ("C:\\temp", "C:\\\\temp"), ("\\%_", "\\\\\\%\\_"),
])
def test_escape_like(value, escaped):
    assert escape_like(value) == escaped


def test_search_text_takes_like_wildcards_literally(project, owner):
    for title in ("100% done", "1000 rows", "snake_case name", "snakeXcase name", "back\\slash"):
        task_service.create_task(owner, project, title)

    def titles(q):
        return {t.title for t in task_service.search_all(owner, TaskFilter({"q": q}, owner))}

    assert titles("100%") == {"100% done"}
    assert titles("e_c") == {"snake_case name"}
    assert titles("\\") == {"back\\slash"}
    assert titles("%") == {"100% done"}


def test_user_search_takes_like_wildcards_literally(make_user):
    admin = make_user("Ada Admin", "ada@lanes.test")
    make_user("Under_score", "under_score@lanes.test")
    make_user("Rasmus Mars", "rasmus@lanes.test")      # "Ras" would match an unescaped "r_s"
    names = {row["user"].name for row in admin_service.list_users(admin, " r_s ")}
    assert names == {"Under_score"}
    assert len(admin_service.list_users(admin, "")) == 3


def test_task_code_search_matches_the_project_key_and_the_number(owner):
    web = project_service.create_project(owner, "Website", key="WEB")
    app_project = project_service.create_project(owner, "Mobile app", key="APP")
    for project in (web, app_project):
        for title in ("First", "Second"):
            task_service.create_task(owner, project, f"{project.key} {title}")

    def search(q):
        return {t.code for t in task_service.search_all(owner, TaskFilter({"q": q}, owner))}

    def board(project, q):
        grouped = task_service.board_tasks(project, TaskFilter({"q": q}, owner))
        return {t.code for tasks in grouped.values() for t in tasks}

    assert search("WEB-2") == {"WEB-2"}                 # not task #2 of every project
    assert search("app-1") == {"APP-1"}                 # keys ignore case
    assert search("#2") == search("2") == {"WEB-2", "APP-2"}
    assert search("web-١") == {"WEB-1"}            # any decimal digits: "١" from an Arabic keyboard is 1
    assert search("２") == {"WEB-2", "APP-2"}       # a full-width "2"
    assert search("NOPE-1") == set()
    assert board(web, "#1") == {"WEB-1"}
    assert board(web, "APP-1") == set()


# ---------------------------------------------------------------- foreign keys
@pytest.mark.skipif(ON_POSTGRESQL, reason="PRAGMA foreign_keys is SQLite's switch: PostgreSQL always enforces them")
def test_sqlite_enforces_foreign_keys(app):
    assert db.session.execute(text("PRAGMA foreign_keys")).scalar() == 1
    db.session.add(Stage(project_id=12345, name="Orphan"))
    with pytest.raises(IntegrityError):                # only unique violations become DuplicateError
        repositories.flush()
    db.session.rollback()


def test_every_delete_works_with_foreign_keys_enforced(team):
    """Labels, stages (moving their tasks), checklist items, comments, tasks and whole projects can be deleted,
    and what depends on them goes too, on SQLite exactly as on PostgreSQL."""
    project, owner, member = team["project"], team["owner"], team["member"]
    todo, doing, _done = sorted(project.stages, key=lambda s: s.position)
    bug, feature = (next(lbl for lbl in project.labels if lbl.name == name) for name in ("Bug", "Feature"))

    def full_task(title, stage):
        task = task_service.create_task(owner, project, title, stage.id, due_date=date.today().isoformat(),
                                        assignee_ids=[member.id], label_ids=[bug.id, feature.id])
        task_service.add_subtask(owner, task, "Step")
        task_service.add_comment(owner, task, "Over to you @mia")
        return task

    kept, deleted = full_task("Kept", doing), full_task("Deleted", todo)
    activity_service.generate_due_reminders(member)

    bug_id = bug.id
    stage_service.delete_label(owner, project, bug_id)
    assert db.session.scalar(select(func.count()).select_from(task_labels)
                             .where(task_labels.c.label_id == bug_id)) == 0
    task_service.delete_subtask(owner, kept, kept.subtasks[0].id)
    task_service.delete_comment(owner, kept, kept.comments[0].id)
    deleted_id = deleted.id
    task_service.delete_task(owner, deleted)
    stage_service.delete_stage(owner, project, doing.id, todo.id)
    assert ([lbl.name for lbl in kept.labels], kept.subtasks, kept.comments) == (["Feature"], [], [])
    assert kept.stage == todo and Task.query.count() == 1
    assert Notification.query.filter_by(task_id=deleted_id).count() == 0

    project_service.delete_project(owner, project, project.name)
    for model in (Project, Membership, Stage, Label, Task, Subtask, Comment, ActivityLog, Notification):
        assert db.session.scalar(select(func.count()).select_from(model)) == 0, model.__name__
    for table in (task_assignees, task_labels):
        assert db.session.scalar(select(func.count()).select_from(table)) == 0, table.name
    if db.engine.dialect.name == "sqlite":  # PostgreSQL checked every foreign key as the rows were written
        assert db.session.execute(text("PRAGMA foreign_key_check")).all() == []


# ---------------------------------------------------------------- unique-constraint races
def test_registering_an_email_taken_by_a_concurrent_request_is_a_conflict(client, monkeypatch):
    """Two sign-ups with one e-mail both pass the duplicate check; the second commit must not become a 500."""
    auth_service.register("First Racer", "race@lanes.test", PASSWORD)
    monkeypatch.setattr(repositories.users, "get_by_email", lambda email: None)  # the check ran before the commit
    with pytest.raises(Conflict, match="already exists"):
        auth_service.register("Second Racer", "race@lanes.test", PASSWORD)
    response = client.post("/register", data={"name": "Third Racer", "email": "race@lanes.test",
                                              "password": PASSWORD, "confirm": PASSWORD})
    assert response.status_code == 409 and b"already exists" in response.data
    assert User.query.filter_by(email="race@lanes.test").count() == 1


def test_adding_a_member_added_by_a_concurrent_request_is_a_conflict(team, monkeypatch):
    project, owner, member = team["project"], team["owner"], team["member"]
    check = Project.membership_for
    monkeypatch.setattr(Project, "membership_for",  # the duplicate check misses the member's new membership
                        lambda self, user: None if user.id == member.id else check(self, user))
    with pytest.raises(Conflict, match="already a member"):
        project_service.add_member(owner, project, member.email)
    assert Membership.query.filter_by(project_id=project.id, user_id=member.id).count() == 1


def test_a_label_name_taken_by_a_concurrent_request_is_a_conflict(project, owner):
    names = sorted(label.name for label in project.labels)  # the labels the duplicate check will look at...
    db.session.execute(insert(Label).values(project_id=project.id, name="Ops", color=LABEL_COLORS[0]))
    with pytest.raises(Conflict, match="already exists"):  # ...do not include the "Ops" written meanwhile
        stage_service.add_label(owner, project, "Ops", LABEL_COLORS[1])
    assert sorted(label.name for label in project.labels) == names


def test_a_task_save_colliding_with_a_concurrent_save_is_a_conflict(team, monkeypatch):
    """Two saves of the task form at once (a double-clicked Save): the second finds the label it adds already
    added, or the assignee it removes already removed, by the first. Both were a 500. Saves now wait for each
    other (the project lock), so this only happens with a write that does not wait, as simulated here."""
    project, owner, member = team["project"], team["owner"], team["member"]
    bug = next(lbl for lbl in project.labels if lbl.name == "Bug")
    task = task_service.create_task(owner, project, "Card", assignee_ids=[member.id])
    monkeypatch.setattr(repositories.projects, "lock", lambda project: None)  # this save does not wait either
    assert (task.labels, task.assignees) == ([], [member])  # what the second save read...
    db.session.execute(insert(task_labels).values(task_id=task.id, label_id=bug.id))  # ...before the first wrote
    with pytest.raises(Conflict, match="changed by someone else"):
        task_service.update_task(owner, task, "Card", "", "medium", None, [member.id], [bug.id])
    assert (task.labels, task.assignees) == ([], [member])  # nothing was saved
    db.session.execute(delete(task_assignees).where(task_assignees.c.task_id == task.id))
    with pytest.raises(Conflict, match="changed by someone else"):
        task_service.update_task(owner, task, "Card", "", "medium", None, [], [])


# ---------------------------------------------------------------- database errors
# A constraint that refuses every new user. PostgreSQL's error names it and, in its DETAIL line, would repeat the
# whole row; SQLite cannot add a constraint to a table, so a trigger refuses the row there.
REFUSE_NEW_USERS = {
    "sqlite": "CREATE TRIGGER refused BEFORE INSERT ON users BEGIN SELECT RAISE(ABORT, 'refused'); END",
    "postgresql": "ALTER TABLE users ADD CONSTRAINT refused CHECK (id < 0)",
}


def test_database_errors_do_not_carry_the_values_being_written(app):
    """Flask logs an unhandled database error with its message and the driver error it was raised from; neither
    may reveal a password hash or e-mail."""
    db.session.execute(text(REFUSE_NEW_USERS[db.engine.dialect.name]))
    with pytest.raises(IntegrityError) as excinfo:
        auth_service.register("Hidden Hash", "hidden@lanes.test", PASSWORD)
    for message in (str(excinfo.value), str(excinfo.value.orig)):
        assert "refused" in message and "pbkdf2:" not in message and "hidden@lanes.test" not in message


# ---------------------------------------------------------------- eager loading
def test_board_query_gives_each_stage_its_tasks_with_their_card_data_loaded(team):
    project, owner, member = team["project"], team["owner"], team["member"]
    todo, doing, done = sorted(project.stages, key=lambda s: s.position)
    bug = next(lbl for lbl in project.labels if lbl.name == "Bug")
    first = task_service.create_task(owner, project, "First", todo.id, assignee_ids=[member.id],
                                     label_ids=[bug.id])
    task_service.add_subtask(owner, first, "Step")
    task_service.add_comment(owner, first, "Comment")
    task_service.create_task(owner, project, "Second", todo.id)
    task_service.create_task(owner, project, "Finished", done.id)
    archived = task_service.create_task(owner, project, "Archived", doing.id)
    task_service.set_archived(owner, archived, True)
    project_id, owner_id = project.id, owner.id
    db.session.remove()                                # start from an empty session, like a new request

    owner = db.session.get(User, owner_id)
    project = project_service.get_project_with_board(owner, project_id)
    grouped = task_service.board_tasks(project, TaskFilter({}, owner))
    with count_queries() as statements:                # everything the board shows is already loaded
        cards = {stage.name: [(t.code, t.title, [lbl.name for lbl in t.labels], [u.name for u in t.assignees],
                               t.subtask_progress, len(t.comments), t.is_done) for t in grouped[stage.id]]
                 for stage in project.stages}
        counts = [len(stage.active_tasks) for stage in project.stages]
        filters = [user.name for user in project.members], [label.name for label in project.labels]
    assert statements == []
    assert filters == (["Olivia Owner", "Adam Admin", "Mia Member", "Victor Viewer"],
                       ["Bug", "Design", "Feature"])
    assert cards == {
        "To Do": [("WEB-1", "First", ["Bug"], ["Mia Member"], (0, 1), 1, False),
                  ("WEB-2", "Second", [], [], (0, 0), 0, False)],
        "In Progress": [],
        "Done": [("WEB-3", "Finished", [], [], (0, 0), 0, True)],
    }
    assert counts == [2, 0, 1]


# ---------------------------------------------------------------- schema helper
ACTIVITY_LOGS_V0 = ("CREATE TABLE activity_logs (id INTEGER PRIMARY KEY, "
                    "project_id INTEGER NOT NULL REFERENCES projects (id), "
                    "actor_id INTEGER NOT NULL REFERENCES users (id), action VARCHAR(40) NOT NULL, "
                    "entity_type VARCHAR(20) NOT NULL, {columns}created_at TIMESTAMP NOT NULL)")


def _replace_activity_logs(columns: str) -> None:
    """Swap the activity_logs table for an older version without some of today's columns and its indexes."""
    with db.engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE activity_logs")
        connection.exec_driver_sql(ACTIVITY_LOGS_V0.format(columns=columns))


def test_create_schema_adds_missing_columns_and_indexes(app):
    _replace_activity_logs("summary VARCHAR(255) NOT NULL, ")   # no entity_id column, no indexes
    repositories.create_schema()
    inspector = inspect(db.engine)
    assert "entity_id" in {column["name"] for column in inspector.get_columns("activity_logs")}
    assert {index["name"] for index in inspector.get_indexes("activity_logs")} == {
        "ix_activity_logs_action", "ix_activity_logs_created_at", "ix_activity_logs_project_id"}
    with count_queries() as statements:
        repositories.create_schema()
    assert [s for s in statements if s.lstrip().upper().startswith(("ALTER", "CREATE", "DROP"))] == []


def test_create_schema_refuses_to_add_a_required_column_without_a_default(app):
    _replace_activity_logs("entity_id INTEGER, ")              # no summary column: NOT NULL, no server default
    with pytest.raises(RuntimeError, match="activity_logs.summary"):
        repositories.create_schema()
