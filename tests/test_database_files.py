"""deployment/database: the committed schema files match the models and build the schema they describe, and the
sample data loads through the services, completely, and only into an empty database."""
import copy
import json
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

import repositories
from cli import DATABASE_FILES, DIALECT_NAMES, SAMPLE_DATA
from extensions import db
from models import ActivityLog, Comment, Membership, Notification, Project, Role, Subtask, Task, User
from conftest import count_queries

SAMPLE = json.loads(SAMPLE_DATA.read_text(encoding="utf-8"))
SAMPLE_TASKS = [task for project in SAMPLE["projects"] for task in project["tasks"]]


def _cli(app, *args):
    return app.test_cli_runner().invoke(args=list(args))


def _count(model) -> int:
    return db.session.scalar(select(func.count()).select_from(model))


# ---------------------------------------------------------------- schema files
@pytest.mark.parametrize("dialect", sorted(DIALECT_NAMES))
def test_the_committed_schema_files_match_the_models(app, dialect):
    committed = DATABASE_FILES / f"schema_{dialect}.sql"
    result = _cli(app, "dump-schema", "--dialect", dialect)
    assert result.exit_code == 0
    assert result.output == committed.read_text(encoding="utf-8"), (
        f"{committed.name} no longer matches the models: regenerate it as its first lines say")


def test_dump_schema_writes_the_same_sql_to_a_file_with_unix_line_ends(app, tmp_path):
    output = tmp_path / "schema.sql"
    printed = _cli(app, "dump-schema", "--dialect", "sqlite").output
    result = _cli(app, "dump-schema", "--dialect", "sqlite", "--output", str(output))
    assert result.exit_code == 0 and result.output == f"Wrote the SQLite schema to {output}.\n"
    assert output.read_bytes() == printed.encode("utf-8")


def test_the_committed_schema_builds_what_the_models_describe(app):
    """The test database's schema file runs on an empty database and leaves the start-up schema step nothing to
    add: no table, column or index is missing."""
    repositories.drop_schema()
    sql = (DATABASE_FILES / f"schema_{db.engine.dialect.name}.sql").read_text(encoding="utf-8")
    code = "\n".join(line for line in sql.splitlines() if not line.startswith("--"))
    with db.engine.begin() as connection:
        for statement in filter(None, (part.strip() for part in code.split(";"))):
            connection.exec_driver_sql(statement)
    with count_queries() as statements:
        repositories.create_schema()
    assert [s for s in statements if s.lstrip().upper().startswith(("ALTER", "CREATE"))] == []


# ---------------------------------------------------------------- sample data
def test_the_sample_data_loads_through_the_services(app):
    repositories.drop_schema()                     # a new production database: the command creates the tables
    result = _cli(app, "load-sample-data")
    assert result.exit_code == 0, result.output
    projects = SAMPLE["projects"]
    assert {model.__name__: _count(model) for model in (User, Project, Membership, Task, Subtask, Comment)} == {
        "User": len(SAMPLE["users"]), "Project": len(projects),
        "Membership": sum(1 + len(project["members"]) for project in projects), "Task": len(SAMPLE_TASKS),
        "Subtask": sum(len(task.get("checklist", [])) for task in SAMPLE_TASKS),
        "Comment": sum(len(task.get("comments", [])) for task in SAMPLE_TASKS)}
    archived = sum(1 for task in SAMPLE_TASKS if task.get("archived"))
    assert archived and Task.query.filter_by(is_archived=True).count() == archived
    assert {membership.role for membership in Membership.query} == set(Role.ORDER)
    # The services recorded the work as people doing it would have: the log, invitations and @mentions.
    assert ActivityLog.query.filter_by(action="task.created").count() == len(SAMPLE_TASKS)
    assert Notification.query.filter_by(kind=Notification.INVITED).count() == sum(
        len(project["members"]) for project in projects)
    assert Notification.query.filter_by(kind=Notification.MENTIONED).count() > 0
    assert f"password {SAMPLE['password']}" in result.output
    assert all(user["email"] in result.output for user in SAMPLE["users"])
    assert result.output.count("system administrator") == 1


def test_every_sample_task_has_the_code_stage_labels_and_people_of_the_file(app):
    """Each task in the file resolves: its code follows the file's order, and its stage, labels, people,
    checklist and comments are the ones it names."""
    today = date.today()
    assert _cli(app, "load-sample-data").exit_code == 0
    for spec in SAMPLE["projects"]:
        project = db.session.scalar(select(Project).where(Project.key == spec["key"]))
        assert {(m.user.email, m.role) for m in project.memberships} == {
            (spec["owner"], Role.OWNER), *((member["email"], member["role"]) for member in spec["members"])}
        stages = {(stage.name, stage.wip_limit) for stage in project.stages}
        assert stages >= {(stage["name"], stage["wip_limit"]) for stage in spec["stages"]}
        labels = {(label.name, label.color) for label in project.labels}
        assert labels >= {(label["name"], label["color"]) for label in spec["labels"]}
        loaded = [(task.code, _as_loaded(task)) for task in sorted(project.tasks, key=lambda task: task.number)]
        assert loaded == [(f"{spec['key']}-{number}", _as_in_the_file(task, today))
                          for number, task in enumerate(spec["tasks"], start=1)]


def _as_loaded(task: Task) -> dict:
    return {
        "title": task.title, "description": task.description, "stage": task.stage.name, "priority": task.priority,
        "due_date": task.due_date, "estimate": task.estimate, "labels": sorted(label.name for label in task.labels),
        "assignees": sorted(user.email for user in task.assignees), "created_by": task.created_by.email,
        "checklist": [(item.title, item.is_done) for item in task.subtasks],
        "comments": [(comment.author.email, comment.body) for comment in task.comments],
        "archived": task.is_archived,
    }


def _as_in_the_file(spec: dict, today: date) -> dict:
    """A task of sample_data.json with every default filled in, as _as_loaded describes a task."""
    due_in_days = spec.get("due_in_days")
    return {
        "title": spec["title"], "description": spec.get("description", ""), "stage": spec["stage"],
        "priority": spec.get("priority", "medium"),
        "due_date": None if due_in_days is None else today + timedelta(days=due_in_days),
        "estimate": spec.get("estimate"), "labels": sorted(spec.get("labels", [])),
        "assignees": sorted(spec.get("assignees", [])), "created_by": spec["created_by"],
        "checklist": [(item["title"], item.get("done", False)) for item in spec.get("checklist", [])],
        "comments": [(comment["author"], comment["body"]) for comment in spec.get("comments", [])],
        "archived": spec.get("archived", False),
    }


def test_the_sample_data_is_only_loaded_into_an_empty_database(app):
    assert _cli(app, "load-sample-data").exit_code == 0
    counts = {model.__name__: _count(model) for model in (User, Project, Task, ActivityLog)}
    again = _cli(app, "load-sample-data")
    assert again.exit_code == 1 and "already has users" in again.output
    assert {model.__name__: _count(model) for model in (User, Project, Task, ActivityLog)} == counts


@pytest.mark.parametrize("field, value, problem", [
    ("stage", "Backlog", "{key} has no stage named “Backlog”."),
    ("labels", ["Ops"], "{key} has no label named “Ops”."),
    ("assignees", ["nobody@example.com"], "No sample user has the e-mail nobody@example.com."),
])
def test_a_sample_file_naming_something_unknown_loads_nothing(app, tmp_path, field, value, problem):
    """A mistake in the last task undoes everything before it, so the database stays empty for a corrected run."""
    data = copy.deepcopy(SAMPLE)
    project = data["projects"][-1]
    task = project["tasks"][-1]
    task[field] = value
    path = tmp_path / "sample.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = _cli(app, "load-sample-data", str(path))
    assert result.exit_code == 1
    assert f"{project['key']} task “{task['title']}”: {problem.format(key=project['key'])}" in result.output
    assert _count(User) == _count(Project) == _count(Task) == 0


def test_a_sample_file_that_is_not_json_is_refused(app, tmp_path):
    path = tmp_path / "sample.json"
    path.write_text("{", encoding="utf-8")
    result = _cli(app, "load-sample-data", str(path))
    assert result.exit_code == 1 and "is not valid JSON" in result.output
