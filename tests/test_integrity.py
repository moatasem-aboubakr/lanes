"""NFR-04 data integrity under concurrent requests.

Changes to a project's board take the project's write lock and check their rules afterwards, so
simultaneous requests cannot hand out one task code twice, overfill a WIP limit, duplicate a stage
or flag two done stages. The database's unique indexes back this up, and a write that collides
with a concurrent one is a Conflict, never a 500.
"""
import logging
import threading
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, text, update

import repositories
from extensions import db
from models import Comment, Project, Role, Stage, Subtask, Task, User
from services import activity_service, auth_service, permissions, project_service, stage_service, task_service
from services.errors import Conflict, ServiceError, ValidationError
from conftest import PASSWORD, database_indexes

RACERS = 5


@pytest.fixture()
def board(file_app):
    """A project with RACERS admins, on a database that gives every racer a connection of its own (file_app):
    To Do holding one card per racer, In Progress (WIP limit 2) holding one task, and Done."""
    with file_app.app_context():
        owner = auth_service.register("Olivia Owner", "owner@lanes.test", PASSWORD)
        project = project_service.create_project(owner, "Race", key="RACE")
        racers = [auth_service.register(f"Racer {i}", f"racer{i}@lanes.test", PASSWORD) for i in range(RACERS)]
        for racer in racers:
            project_service.add_member(owner, project, racer.email, Role.ADMIN)
        todo, doing, done = sorted(project.stages, key=lambda s: s.position)
        stage_service.update_stage(owner, project, doing.id, doing.name, 2)
        task_service.create_task(owner, project, "Already in progress", doing.id)
        cards = [task_service.create_task(owner, project, f"Card {i}", todo.id).id for i in range(RACERS)]
        return SimpleNamespace(project=project.id, todo=todo.id, doing=doing.id, done=done.id, cards=cards,
                               racers=[racer.id for racer in racers])


def race(app, board, action) -> list:
    """Every racer loads the board as a request does, waits until all of them have, then runs
    ``action(user, project, index)`` in an app context (so a session and connection) of its own.
    Returns what each action returned or raised."""
    loaded = threading.Barrier(RACERS, timeout=10)
    outcomes = [None] * RACERS

    def racer(index):
        with app.app_context():
            user = db.session.get(User, board.racers[index])
            project = project_service.get_project_with_board(user, board.project)
            loaded.wait()
            try:
                outcomes[index] = action(user, project, index)
            except Exception as error:  # any error other than a refusal fails the assertion below
                outcomes[index] = error

    threads = [threading.Thread(target=racer, args=(index,)) for index in range(RACERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [o for o in outcomes if isinstance(o, Exception) and not isinstance(o, ServiceError)] == []
    return outcomes


def refusals(outcomes) -> list[str]:
    return [outcome.message for outcome in outcomes if isinstance(outcome, ServiceError)]


def columns(app, board) -> dict[str, list[tuple[int, int]]]:
    """Each stage's tasks as (number, position), in board order."""
    with app.app_context():
        stages = db.session.scalars(db.select(Stage).where(Stage.project_id == board.project)
                                    .order_by(Stage.position)).all()
        return {s.name: [(t.number, t.position) for t in s.tasks] for s in stages}


def contiguous(column) -> bool:
    return [position for _, position in column] == list(range(len(column)))


# ---------------------------------------------------------------- concurrent requests
def test_simultaneous_new_tasks_get_codes_of_their_own_and_places_in_order(file_app, board):
    """Regression: the requests all read the same task counter, so their tasks shared one code and one
    position."""
    race(file_app, board, lambda user, project, i: task_service.create_task(user, project, f"New {i}", board.todo))
    todo = columns(file_app, board)["To Do"]
    assert sorted(number for number, _ in todo) == list(range(2, 2 + 2 * RACERS))   # 1 is in In Progress
    assert contiguous(todo)


def test_simultaneous_new_tasks_never_overfill_a_wip_limit(file_app, board):
    """Regression: all of them passed the WIP check (7 tasks in a stage limited to 2)."""
    outcomes = race(file_app, board,
                    lambda user, project, i: task_service.create_task(user, project, f"Doing {i}", board.doing))
    assert len(refusals(outcomes)) == RACERS - 1
    assert all("has reached its WIP limit of 2" in message for message in refusals(outcomes))
    doing = columns(file_app, board)["In Progress"]
    assert len(doing) == 2 and contiguous(doing)


def test_simultaneous_moves_never_overfill_a_wip_limit_and_keep_both_columns_in_order(file_app, board):
    """Regression: every drag into the stage with one free slot was accepted, leaving positions like 0, 0, 0, 1."""
    def drag_own_card_to_the_top(user, project, i):
        return task_service.move_task(user, task_service.get_task(user, board.cards[i]), board.doing, 0)

    outcomes = race(file_app, board, drag_own_card_to_the_top)
    assert len(refusals(outcomes)) == RACERS - 1
    board_now = columns(file_app, board)
    assert len(board_now["In Progress"]) == 2 and len(board_now["To Do"]) == RACERS - 1
    assert contiguous(board_now["In Progress"]) and contiguous(board_now["To Do"])


def test_simultaneous_stage_changes_keep_names_unique_and_one_done_stage(file_app, board):
    """Regression: a double-clicked "Add stage" made two "Review" columns, and two admins flagging different
    stages left both of them done."""
    outcomes = race(file_app, board, lambda user, project, i: stage_service.add_stage(user, project, "Review"))
    assert refusals(outcomes) == ["A stage with that name already exists."] * (RACERS - 1)
    flagged = [(board.todo, "To Do"), (board.doing, "In Progress")]
    race(file_app, board, lambda user, project, i: stage_service.update_stage(
        user, project, flagged[i % 2][0], flagged[i % 2][1], 2 if i % 2 else None, True))
    with file_app.app_context():
        stages = db.session.scalars(db.select(Stage).where(Stage.project_id == board.project)).all()
        assert sorted(s.name for s in stages) == ["Done", "In Progress", "Review", "To Do"]
        assert len([s for s in stages if s.is_done]) == 1


def test_simultaneous_new_stages_stop_at_twelve(file_app, board):
    """Regression: with 11 stages, each of several simultaneous additions passed the "at most 12" check."""
    with file_app.app_context():
        owner = auth_service.authenticate("owner@lanes.test", PASSWORD)
        project = project_service.get_project(owner, board.project)
        for k in range(stage_service.MAX_STAGES - 4):
            stage_service.add_stage(owner, project, f"Step {k}")
    outcomes = race(file_app, board, lambda user, project, i: stage_service.add_stage(user, project, f"Last {i}"))
    assert refusals(outcomes) == [f"A board can have at most {stage_service.MAX_STAGES} stages."] * (RACERS - 1)
    with file_app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(Stage)
                                 .where(Stage.project_id == board.project)) == stage_service.MAX_STAGES


def test_simultaneous_saves_of_one_task_form_save_only_the_first(file_app, board):
    """Regression: several saves of forms opened at the same version all went through, each one undoing the
    previous one."""
    with file_app.app_context():
        opened = db.session.get(Task, board.cards[0]).version

    def save(user, project, i):
        task = task_service.get_task(user, board.cards[0])
        return task_service.update_task(user, task, f"Title {i}", "", "medium", None, version=opened)

    outcomes = race(file_app, board, save)
    assert refusals(outcomes) == ["RACE-2 was changed by someone else while you were editing, so your edits were "
                                  "not saved."] * (RACERS - 1)
    with file_app.app_context():
        assert db.session.get(Task, board.cards[0]).version == opened + 1


@pytest.mark.parametrize("change", ["duplicate the task", "create a task"])
def test_a_task_assigned_to_a_member_while_they_leave_is_unassigned_too(file_app, monkeypatch, change):
    """Review of FR-24: leaving a project took no project lock, so it missed a task assigned to the member that a
    teammate's request was saving (a copy of a task assigned to them, or since 1.0 a new task): that task kept
    them as an assignee, in their My tasks and reminders, of a project they had left. Leaving now waits for the
    lock, so it finds the task once the teammate's request has committed it."""
    with file_app.app_context():
        owner = auth_service.register("Olivia Owner", "owner@lanes.test", PASSWORD)
        mia = auth_service.register("Mia Member", "member@lanes.test", PASSWORD)
        project = project_service.create_project(owner, "Race", key="RACE")
        project_service.add_member(owner, project, mia.email, Role.MEMBER)
        task = task_service.create_task(owner, project, "Roadmap item", due_date=date.today(), assignee_ids=[mia.id])
        ids = SimpleNamespace(owner=owner.id, mia=mia.id, project=project.id, task=task.id)
    assigning = {
        "duplicate the task": lambda owner, task: task_service.duplicate_task(owner, task),
        "create a task": lambda owner, task: task_service.create_task(owner, task.project, "Assigned meanwhile",
                                                                      due_date=date.today(), assignee_ids=[ids.mia]),
    }
    written, leaving = threading.Event(), threading.Event()
    flush, lock, assigned_in = repositories.flush, repositories.projects.lock, repositories.tasks.assigned_in

    def flush_then_wait_for_the_leave():                 # the teammate's task is written, not yet committed
        flush()
        if threading.current_thread().name == "assign" and not written.is_set():
            written.set()
            leaving.wait(10)

    def lock_once_the_leave_asks(locked):               # the leave asks for the lock: the teammate's request goes on
        if threading.current_thread().name == "leave":
            leaving.set()
        lock(locked)

    def assigned_in_then_go_on(project, user):          # a leave without the lock has read the assignments
        tasks = assigned_in(project, user)
        leaving.set()
        return tasks

    outcomes = {}

    def run(name, action):
        try:
            with file_app.app_context():
                outcomes[name] = action()
        except Exception as error:  # fails the assertion below
            outcomes[name] = error

    def assign():
        owner = repositories.users.get(ids.owner)
        return assigning[change](owner, task_service.get_task(owner, ids.task)).id

    def leave():
        written.wait(10)
        mia = repositories.users.get(ids.mia)
        project_service.remove_member(mia, project_service.get_project(mia, ids.project), mia.id)

    monkeypatch.setattr(repositories, "flush", flush_then_wait_for_the_leave)
    monkeypatch.setattr(repositories.projects, "lock", lock_once_the_leave_asks)
    monkeypatch.setattr(repositories.tasks, "assigned_in", assigned_in_then_go_on)
    threads = [threading.Thread(target=run, args=(name, action), name=name)
               for name, action in (("assign", assign), ("leave", leave))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [outcome for outcome in outcomes.values() if isinstance(outcome, Exception)] == []
    with file_app.app_context():
        project, mia = repositories.projects.get(ids.project), repositories.users.get(ids.mia)
        assert project.membership_for(mia) is None and outcomes["assign"] in {t.id for t in project.tasks}
        assert [t.code for t in project.tasks if mia in t.assignees] == []
        assert task_service.my_tasks(mia)["soon"] == [] and activity_service.generate_due_reminders(mia) == 0


# ---------------------------------------------------------------- the database's guarantees
def test_the_database_refuses_a_task_code_twice(project, owner):
    task_service.create_task(owner, project, "First")
    db.session.add(Task(project_id=project.id, stage_id=project.stages[0].id, number=1, title="Copy",
                        created_by_id=owner.id))
    with pytest.raises(repositories.DuplicateError):
        repositories.flush()
    db.session.rollback()


def test_the_database_refuses_a_stage_name_twice_and_a_second_done_stage(project):
    for duplicate in (Stage(project_id=project.id, name="to do", position=9),
                      Stage(project_id=project.id, name="Shipped", position=9, is_done=True)):
        db.session.add(duplicate)
        with pytest.raises(repositories.DuplicateError):
            repositories.flush()
        db.session.rollback()


def test_a_task_code_taken_by_a_request_that_did_not_wait_is_a_conflict(project, owner, monkeypatch):
    """Should two requests ever read the same task counter, the second one's task is refused, not duplicated."""
    task_service.create_task(owner, project, "First")
    monkeypatch.setattr(repositories.projects, "lock", lambda project: None)
    project.task_counter = 0                             # what a request that read the counter earlier holds
    with pytest.raises(Conflict, match="The board was changed by someone else"):
        task_service.create_task(owner, project, "Second")
    assert [task.number for task in db.session.scalars(db.select(Task))] == [1]


def test_a_stage_name_taken_by_a_request_that_did_not_wait_is_a_conflict(project, owner, monkeypatch):
    monkeypatch.setattr(stage_service, "_name_taken", lambda *args, **kwargs: False)  # the check saw no "Review"
    stage_service.add_stage(owner, project, "Review")
    with pytest.raises(Conflict, match="A stage with that name already exists"):
        stage_service.add_stage(owner, project, "review")
    todo = next(s for s in project.stages if s.name == "To Do")
    with pytest.raises(Conflict, match="The stages were changed by someone else"):
        stage_service.update_stage(owner, project, todo.id, "REVIEW")
    assert sorted(s.name for s in project.stages) == ["Done", "In Progress", "Review", "To Do"]


def commit_elsewhere(*statements) -> None:
    """Run ``statements`` as another request would: on a connection of their own, committed at once, while
    this test's session keeps what it read before."""
    with db.engine.begin() as connection:
        for statement in statements:
            connection.execute(statement)


def test_a_done_flag_set_by_a_request_that_did_not_wait_is_a_conflict(project, owner, monkeypatch):
    todo, doing, done = sorted(project.stages, key=lambda s: s.position)
    monkeypatch.setattr(repositories.projects, "lock", lambda project: None)
    assert done.is_done                                  # what this request read, before another one flagged To Do
    commit_elsewhere(update(Stage).where(Stage.id == done.id).values(is_done=False),
                     update(Stage).where(Stage.id == todo.id).values(is_done=True))
    with pytest.raises(Conflict, match="The stages were changed by someone else"):
        stage_service.update_stage(owner, project, doing.id, doing.name, 5, True)
    assert [s.name for s in project.stages if s.is_done] == ["To Do"]


def test_changing_a_task_deleted_meanwhile_is_a_conflict(project, owner, monkeypatch):
    task = task_service.create_task(owner, project, "Short lived")
    done = next(s for s in project.stages if s.is_done)
    lock = repositories.projects.lock

    def lock_after_another_request_deleted_it(locked):
        commit_elsewhere(delete(Task).where(Task.id == task.id))
        lock(locked)

    monkeypatch.setattr(repositories.projects, "lock", lock_after_another_request_deleted_it)
    with pytest.raises(Conflict, match="This task was changed by someone else"):
        task_service.move_task(owner, task, done.id)


def test_a_change_already_on_its_way_when_the_project_is_archived_is_refused(team, make_user, monkeypatch):
    """Regression, archived projects under concurrency: the archived flag was checked as the request had loaded it, before the
    project's lock, so a change on its way while an admin archived the project was written into it anyway (9 of
    40 task edits, 13 of 40 stage renames). The lock reads the project afresh; the flag is checked again under it."""
    project, owner, member, viewer = team["project"], team["owner"], team["member"], team["viewer"]
    todo, doing, done = sorted(project.stages, key=lambda s: s.position)
    task = task_service.create_task(member, project, "In flight")
    step = task_service.add_subtask(member, task, "Step")
    comment = task_service.add_comment(member, task, "My own comment")
    label = project.labels[0]
    newcomer = make_user()
    lock = repositories.projects.lock

    def lock_after_an_admin_archived_the_project(locked):
        commit_elsewhere(update(Project).where(Project.id == project.id).values(is_archived=True))
        lock(locked)

    changes = {
        "create a task": lambda: task_service.create_task(member, project, "New"),
        "edit a task": lambda: task_service.update_task(member, task, "Edited", "", "high", None),
        "move a task": lambda: task_service.move_task(member, task, done.id),
        "reorder a task": lambda: task_service.reorder_task(member, task, "bottom", task_service.TaskFilter()),
        "archive a task": lambda: task_service.set_archived(member, task, True),
        "delete a task": lambda: task_service.delete_task(member, task),
        "add a checklist item": lambda: task_service.add_subtask(member, task, "Another step"),
        "tick a checklist item": lambda: task_service.toggle_subtask(member, task, step.id),
        "delete a checklist item": lambda: task_service.delete_subtask(member, task, step.id),
        "comment": lambda: task_service.add_comment(member, task, "Hello?"),
        "delete one's own comment": lambda: task_service.delete_comment(member, task, comment.id),
        "add a stage": lambda: stage_service.add_stage(owner, project, "Review"),
        "edit a stage": lambda: stage_service.update_stage(owner, project, todo.id, "Backlog"),
        "reorder the stages": lambda: stage_service.move_stage(owner, project, todo.id, 1),
        "delete a stage": lambda: stage_service.delete_stage(owner, project, doing.id, None),
        "add a label": lambda: stage_service.add_label(owner, project, "Ops", "#3567c9"),
        "delete a label": lambda: stage_service.delete_label(owner, project, label.id),
        "add a member": lambda: project_service.add_member(owner, project, newcomer.email),
        "change a role": lambda: project_service.change_role(owner, project, member.id, Role.VIEWER),
        "remove a member": lambda: project_service.remove_member(owner, project, viewer.id),
        "edit the settings": lambda: project_service.update_project(owner, project, "Renamed", "", None, None),
    }
    for name, change in changes.items():
        monkeypatch.setattr(repositories.projects, "lock", lock_after_an_admin_archived_the_project)
        with pytest.raises(ValidationError, match=permissions.READ_ONLY):
            change()
        monkeypatch.setattr(repositories.projects, "lock", lock)
        commit_elsewhere(update(Project).where(Project.id == project.id).values(is_archived=False))
        db.session.expire_all()
        assert not project.is_archived, name
    assert (task.title, task.stage, task.is_archived, [s.title for s in task.subtasks], len(task.comments)) == (
        "In flight", todo, False, ["Step"], 1)
    assert (len(project.tasks), len(project.stages), len(project.labels), len(project.memberships)) == (1, 3, 3, 4)
    assert (project.name, project.membership_for(member).role) == ("Website Relaunch", Role.MEMBER)
    monkeypatch.setattr(repositories.projects, "lock", lock_after_an_admin_archived_the_project)
    project_service.remove_member(viewer, project, viewer.id)      # members may still leave an archived project
    assert project.membership_for(viewer) is None


@pytest.mark.parametrize("change", ["comment", "add a checklist item", "tick a checklist item",
                                    "delete a checklist item", "delete a comment"])
def test_a_comment_or_checklist_change_to_a_task_deleted_meanwhile_is_a_conflict(project, owner, change):
    """Unlike the board's changes, comments and checklist changes did not turn a collision with a concurrent
    deletion of their task into a Conflict: the request ended in a 500 (ConcurrentChangeError, or IntegrityError)."""
    task = task_service.create_task(owner, project, "Short lived")
    item = task_service.add_subtask(owner, task, "Step")
    comment = task_service.add_comment(owner, task, "Note")
    changes = {
        "comment": lambda: task_service.add_comment(owner, task, "Still there?"),
        "add a checklist item": lambda: task_service.add_subtask(owner, task, "Next step"),
        "tick a checklist item": lambda: task_service.toggle_subtask(owner, task, item.id),
        "delete a checklist item": lambda: task_service.delete_subtask(owner, task, item.id),
        "delete a comment": lambda: task_service.delete_comment(owner, task, comment.id),
    }
    assert (task.title, item.title, comment.body) == ("Short lived", "Step", "Note")  # what the request loaded
    commit_elsewhere(delete(Subtask).where(Subtask.task_id == task.id),
                     delete(Comment).where(Comment.task_id == task.id), delete(Task).where(Task.id == task.id))
    with pytest.raises(Conflict, match="This task was changed by someone else at the same time"):
        changes[change]()


def test_the_lock_rereads_what_concurrent_requests_committed(project, owner):
    """What the session read before the lock may be stale: the lock makes it read the project afresh, and it
    never loses this unit of work's own pending changes."""
    todo = next(s for s in project.stages if s.name == "To Do")
    assert project.task_counter == 0
    commit_elsewhere(update(Project).where(Project.id == project.id).values(task_counter=7))
    todo.name = "Backlog"                                                       # pending in this unit of work
    with repositories.transaction():
        repositories.projects.lock(project)
        assert (project.task_counter, todo.name) == (7, "Backlog")


def test_create_schema_adds_the_unique_indexes_to_an_existing_database(app, owner, caplog):
    """The start-up schema step creates the new indexes; rows that already break one (written by the old races)
    leave it out with a warning instead of stopping the application."""
    project = project_service.create_project(owner, "Old board", key="OLD")
    for _ in range(2):
        task_service.create_task(owner, project, "Twin")
    indexes = ("uq_tasks_project_number", "uq_stages_project_name", "uq_stages_one_done")
    with db.engine.begin() as connection:
        for name in indexes:
            connection.exec_driver_sql(f"DROP INDEX {name}")
        connection.exec_driver_sql("UPDATE tasks SET number = 1")              # two tasks share a code

    def present():
        return database_indexes() & set(indexes)

    with caplog.at_level(logging.WARNING, logger="repositories.base"):
        repositories.create_schema()
    assert present() == {"uq_stages_project_name", "uq_stages_one_done"}
    assert "uq_tasks_project_number was not created" in caplog.text
    db.session.execute(text("UPDATE tasks SET number = id"))
    db.session.commit()
    repositories.create_schema()
    assert present() == set(indexes)
