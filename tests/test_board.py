"""FR-07 Customizable stages, FR-08 WIP limits, FR-12 Drag-and-drop moves, FR-09 Labels."""
import re
from datetime import date, timedelta

import pytest

from services import stage_service, task_service
from services.errors import Conflict, PermissionDenied, ValidationError


def stage(project, name):
    return next(s for s in project.stages if s.name == name)


def column(page: str, of_stage) -> str:
    """The markup of ``of_stage``'s column on a rendered board."""
    return re.search(rf'<section class="column[^"]*" data-stage-id="{of_stage.id}".*?</section>', page, re.S).group(0)


def test_a_full_column_offers_no_quick_add_but_says_why(logged_in, project, owner):
    """Quick add was offered in a column at its WIP limit: the server refused the task, the form closed and the
    typed title was lost. Such a column (at-limit, which board.js keeps up to date) shows a note instead."""
    todo, doing = stage(project, "To Do"), stage(project, "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 1)
    task_service.create_task(owner, project, "Fills the column", doing.id)
    page = logged_in.get(f"/projects/{project.id}").get_data(as_text=True)
    full, free = column(page, doing), column(page, todo)
    assert full.startswith('<section class="column at-limit"') and free.startswith('<section class="column"')
    assert "WIP limit reached: finish or move a task to add one here." in full
    task_service.set_archived(owner, doing.tasks[0], True)            # archived tasks do not count
    page = logged_in.get(f"/projects/{project.id}").get_data(as_text=True)
    assert column(page, doing).startswith('<section class="column"')


def test_add_stage_goes_before_done(project, owner):
    stage_service.add_stage(owner, project, "Review", 3)
    names = [s.name for s in sorted(project.stages, key=lambda s: s.position)]
    assert names == ["To Do", "In Progress", "Review", "Done"]
    with pytest.raises(Conflict):
        stage_service.add_stage(owner, project, "review")


def test_rename_reorder_and_done_flag(project, owner):
    todo = stage(project, "To Do")
    stage_service.update_stage(owner, project, todo.id, "Backlog", "", False)
    assert todo.name == "Backlog"
    stage_service.move_stage(owner, project, todo.id, 1)
    assert [s.name for s in sorted(project.stages, key=lambda s: s.position)][:2] == ["In Progress", "Backlog"]
    # only one "done" stage at a time
    stage_service.update_stage(owner, project, todo.id, "Backlog", "", True)
    assert [s.name for s in project.stages if s.is_done] == ["Backlog"]


def test_delete_stage_moves_tasks(project, owner):
    task = task_service.create_task(owner, project, "Move me", stage(project, "In Progress").id)
    with pytest.raises(ValidationError):
        stage_service.delete_stage(owner, project, stage(project, "In Progress").id, None)
    stage_service.delete_stage(owner, project, stage(project, "In Progress").id, stage(project, "To Do").id)
    assert task.stage.name == "To Do"
    assert len(project.stages) == 2


def test_cannot_delete_last_stage(project, owner):
    stage_service.delete_stage(owner, project, stage(project, "Done").id, None)
    stage_service.delete_stage(owner, project, stage(project, "In Progress").id, None)
    with pytest.raises(ValidationError):
        stage_service.delete_stage(owner, project, stage(project, "To Do").id, None)


def test_member_cannot_manage_stages(team):
    with pytest.raises(PermissionDenied):
        stage_service.add_stage(team["member"], team["project"], "Hack")


def test_wip_limit_blocks_create_and_move(project, owner):
    doing = stage(project, "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 2)
    task_service.create_task(owner, project, "A", doing.id)
    task_service.create_task(owner, project, "B", doing.id)
    with pytest.raises(ValidationError, match="WIP limit"):
        task_service.create_task(owner, project, "C", doing.id)
    waiting = task_service.create_task(owner, project, "D")
    with pytest.raises(ValidationError, match="WIP limit"):
        task_service.move_task(owner, waiting, doing.id, 0)
    # reordering inside the full column is still allowed
    first = doing.tasks[0]
    task_service.move_task(owner, first, doing.id, 1)


def test_invalid_wip_values(project, owner):
    doing = stage(project, "In Progress")
    for bad in ("abc", "-1", "100", "0", 0, "00", "1.5", "3_0"):
        with pytest.raises(ValidationError, match="from 1 to 99"):
            stage_service.update_stage(owner, project, doing.id, doing.name, bad)
    assert doing.wip_limit == 5                                  # every refusal kept the old limit


def test_a_wip_limit_of_zero_is_refused_and_only_an_empty_one_means_no_limit(logged_in, project, owner):
    """Regression: "0" was saved as "no limit" (the opposite of freezing the column), while "00" was refused."""
    doing = stage(project, "In Progress")
    for empty in ("", "  ", None):
        stage_service.update_stage(owner, project, doing.id, doing.name, 5)
        assert stage_service.update_stage(owner, project, doing.id, doing.name, empty).wip_limit is None
    assert stage_service.update_stage(owner, project, doing.id, doing.name, " 3 ").wip_limit == 3
    response = logged_in.post(f"/projects/{project.id}/stages/{doing.id}", data={"name": doing.name, "wip_limit": "0"},
                              follow_redirects=True)
    assert "WIP limit must be a whole number from 1 to 99" in response.get_data(as_text=True)
    assert doing.wip_limit == 3
    settings = logged_in.get(f"/projects/{project.id}/settings").get_data(as_text=True)
    assert settings.count('name="wip_limit" type="number" min="1" max="99"') == len(project.stages) + 1


def test_moving_the_done_flag_moves_the_completion_of_the_tasks(project, owner):
    """Regression: the tasks of the old done stage stayed completed, so they still counted as done."""
    todo, done = stage(project, "To Do"), stage(project, "Done")
    finished = task_service.create_task(owner, project, "Finished", done.id)
    waiting = task_service.create_task(owner, project, "Waiting", todo.id)
    assert finished.completed_at is not None and waiting.completed_at is None
    stage_service.update_stage(owner, project, todo.id, todo.name, "", True)
    assert (finished.is_done, finished.completed_at) == (False, None)
    assert waiting.is_done and waiting.completed_at is not None
    stage_service.update_stage(owner, project, todo.id, todo.name, "", False)     # no done stage at all
    assert waiting.completed_at is None and [s for s in project.stages if s.is_done] == []


def test_restoring_a_task_into_a_full_stage_is_refused(project, owner):
    """Regression: restoring brought the task back into the stage's count, past its WIP limit."""
    doing = stage(project, "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 1)
    parked = task_service.create_task(owner, project, "Parked", doing.id)
    task_service.set_archived(owner, parked, True)
    task_service.create_task(owner, project, "Fills the column", doing.id)
    with pytest.raises(ValidationError, match="has reached its WIP limit of 1"):
        task_service.set_archived(owner, parked, False)
    assert parked.is_archived and len(doing.active_tasks) == 1


def test_deleting_a_stage_cannot_overfill_the_stage_that_takes_its_tasks(project, owner):
    """Regression: all of the deleted stage's tasks were moved in, whatever the receiving stage's WIP limit."""
    doing = stage(project, "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 2)
    task_service.create_task(owner, project, "Already in progress", doing.id)
    review = stage_service.add_stage(owner, project, "Review")
    first, _second, shelved = (task_service.create_task(owner, project, title, review.id)
                               for title in ("First", "Second", "Shelved"))
    task_service.set_archived(owner, shelved, True)            # archived tasks do not count
    with pytest.raises(ValidationError, match="“In Progress” has no room for this stage's 2 active tasks: its "
                                              "WIP limit is 2 and it already holds 1"):
        stage_service.delete_stage(owner, project, review.id, doing.id)
    assert [t.title for t in review.tasks] == ["First", "Second", "Shelved"]
    task_service.set_archived(owner, first, True)
    stage_service.delete_stage(owner, project, review.id, doing.id)
    assert len(doing.active_tasks) == 2 and len(doing.tasks) == 4


def test_archived_tasks_do_not_count_towards_a_wip_limit_when_moved(project, owner):
    """Regression: moving an archived task into a full stage was refused, although it takes no slot."""
    todo, doing = stage(project, "To Do"), stage(project, "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 1)
    task_service.create_task(owner, project, "Fills the column", doing.id)
    shelved = task_service.create_task(owner, project, "Shelved", todo.id)
    task_service.set_archived(owner, shelved, True)
    task_service.move_task(owner, shelved, doing.id)
    assert shelved.stage == doing and len(doing.active_tasks) == 1


def test_move_task_reorders_and_marks_done(project, owner):
    todo, done = stage(project, "To Do"), stage(project, "Done")
    a, b, c = (task_service.create_task(owner, project, t) for t in "ABC")
    task_service.move_task(owner, c, todo.id, 0)
    assert [t.title for t in sorted(todo.tasks, key=lambda t: t.position)] == ["C", "A", "B"]
    task_service.move_task(owner, a, done.id, 0)
    assert a.is_done and a.completed_at is not None
    assert [t.position for t in sorted(todo.tasks, key=lambda t: t.position)] == [0, 1]
    task_service.move_task(owner, a, todo.id, 99)               # clamped to the end
    assert a.completed_at is None and a.position == 2


@pytest.mark.parametrize("limit", [12, 14, 99])
def test_the_wip_meter_turns_amber_when_full_and_red_when_over_for_every_limit(logged_in, project, owner, limit):
    """Regression (FR-08): above 12 slots the meter is a bar, which had no full or over state and no hook for
    board.js to update it after a drag, so it stayed teal at 15/15 and at 14/13. (A limit lowered to 12 or less
    draws segments again, so each case keeps its shape.)"""
    review = stage_service.add_stage(owner, project, "Review", limit)
    for n in range(limit):
        task_service.create_task(owner, project, f"Task {n}", review.id)
    meter = re.compile(r'<div class="(wip|wip-bar) ?(\w*)" data-wip-meter\s+role="img" aria-label="(\d+) of (\d+) ')
    board = f"/projects/{project.id}"
    shape = "wip" if limit <= 12 else "wip-bar"
    assert meter.search(column(logged_in.get(board).get_data(as_text=True), review)).groups() == (
        shape, "full", str(limit), str(limit))
    stage_service.update_stage(owner, project, review.id, review.name, limit - 1)
    assert meter.search(column(logged_in.get(board).get_data(as_text=True), review)).groups() == (
        shape, "over", str(limit), str(limit - 1))


def test_cards_and_columns_carry_the_servers_order_and_counts(logged_in, project, owner):
    """Regression: board.js counted the cards it could see. With a filter or archived tasks a drop then
    landed elsewhere than it was made, and the WIP check let moves through that the server refused. Cards now
    carry their place in the stage's full order, and columns the stage's active and total task counts."""
    todo, doing = stage(project, "To Do"), stage(project, "In Progress")
    titles = (("A", "high"), ("B", "high"), ("Hidden by the filter", "low"), ("D", "high"))
    first, shelved, hidden, last = (task_service.create_task(owner, project, title, todo.id, priority=priority)
                                    for title, priority in titles)
    task_service.set_archived(owner, shelved, True)
    for title in ("Busy", "Busier"):
        task_service.create_task(owner, project, title, doing.id, priority="low")
    page = logged_in.get(f"/projects/{project.id}?priority=high").get_data(as_text=True)
    todo_column, doing_column = column(page, todo), column(page, doing)
    assert re.findall(r'data-task-id="(\d+)" data-position="(\d+)"', todo_column) == [
        (str(first.id), "0"), (str(last.id), "3")]
    assert 'data-active-count="3" data-task-count="4"' in todo_column
    assert 'data-active-count="2" data-task-count="2"' in doing_column and "task-card" not in doing_column
    assert f'id="task-{first.id}"' in todo_column and hidden.title not in page


def test_due_dates_carry_the_hook_the_board_script_recolours(logged_in, project, owner):
    """Regression (FR-14): after a drag into or out of Done the card kept its old due-state colour; board.js now
    sets the state the server answers on the card's [data-due-chip]."""
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    task_service.create_task(owner, project, "Late", due_date=yesterday)
    page = logged_in.get(f"/projects/{project.id}").get_data(as_text=True)
    assert re.search(r'<span class="meta overdue"\s+title="Due [\d-]+" data-due-chip>', page)


def test_move_api(logged_in, project, owner):
    task = task_service.create_task(owner, project, "API move")
    done = stage(project, "Done")
    response = logged_in.post(f"/api/tasks/{task.id}/move", json={"stage_id": done.id, "position": 0})
    assert response.status_code == 200
    assert response.get_json()["task"]["stage_id"] == done.id
    bad = logged_in.post(f"/api/tasks/{task.id}/move", json={"stage_id": "x", "position": 0})
    assert bad.status_code == 400 and "error" in bad.get_json()


def test_labels(project, owner):
    label = stage_service.add_label(owner, project, "Urgent fix", "#c0462f")
    task = task_service.create_task(owner, project, "Labelled", label_ids=[label.id])
    assert label in task.labels
    with pytest.raises(Conflict):
        stage_service.add_label(owner, project, "urgent FIX", "#c0462f")
    stage_service.delete_label(owner, project, label.id)
    assert task.labels == []
