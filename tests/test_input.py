"""NFR-04 at the input boundary: whole numbers in query strings, forms and JSON are read strictly and never
crash a page, the move API takes only a JSON object with integer stage_id and position, and links are built
from the known filters only, never from the raw query string."""
import re
from urllib.parse import parse_qs, quote, urlsplit

import pytest

from services import activity_service, task_service
from conftest import login

# Not whole numbers from 1 to 2**31 - 1: a superscript and a circled digit (str.isdigit() accepts both, int()
# does not), numbers beyond the integer range (25 digits, and 5,000, more than int() reads), signs, an
# underscore and a space.
NOT_IDS = ["²", "①", "9" * 25, "9" * 5000, "-1", "+1", "1_0", " 1"]


def stage(project, name):
    return next(s for s in project.stages if s.name == name)


# ---------------------------------------------------------------- query strings
@pytest.mark.parametrize("value", NOT_IDS)
def test_query_values_that_are_no_ids_are_ignored_and_never_crash_a_page(logged_in, project, owner, value):
    """Regression: "²" passed isdigit() and crashed int(); a 5,000-digit value crashed int() too."""
    task_service.create_task(owner, project, "Visible card")
    pid, value = project.id, quote(value)
    for path in (f"/projects/{pid}?assignee={value}", f"/projects/{pid}?label={value}",
                 f"/projects/{pid}?task={value}", f"/projects/{pid}/activity?actor={value}",
                 f"/projects/{pid}/activity?page={value}", f"/search?q=card&assignee={value}",
                 f"/search?q=card&label={value}"):
        response = logged_in.get(path)
        page = response.get_data(as_text=True)
        assert response.status_code == 200 and "Visible card" in page and 'class="drawer"' not in page, path


def test_an_arabic_indic_id_is_read_like_its_ascii_digits(logged_in, project, owner):
    """Decimal digits of any script count, as int() reads them: "١" typed on an Arabic keyboard is 1."""
    task = task_service.create_task(owner, project, "First card")
    assert task.id == 1
    page = logged_in.get(f"/projects/{project.id}?task=١&assignee=١").get_data(as_text=True)
    assert 'class="drawer"' in page and f'<option value="{owner.id}" selected>' in page


@pytest.mark.parametrize("page_number, expected", [
    ("2147483647", 2), ("99", 2), ("2", 2), ("1", 1), ("9223372036854775808", 1), ("0", 1), ("-3", 1), ("x", 1)])
def test_activity_pages_past_the_end_show_the_last_page(app, logged_in, project, owner, page_number, expected):
    """Found in the refactor: ?page=9223372036854775808 overflowed SQLite's OFFSET (a 500); a page past the end
    showed "Page 99 of 2" with no entries. A value that is no page number (more than ten digits, a sign) means
    the first page."""
    app.config["ACTIVITY_PAGE_SIZE"] = 2
    for title in "ABC":                                    # with "project created": 4 entries, 2 pages
        task_service.create_task(owner, project, title)
    response = logged_in.get(f"/projects/{project.id}/activity?page={page_number}")
    page = response.get_data(as_text=True)
    assert response.status_code == 200 and f"Page {expected} of 2" in page
    assert page.count('class="what"') == 2


def test_an_activity_page_number_beyond_the_integer_range_is_the_last_page(team):
    page = activity_service.project_activity(team["project"], page=2**63)
    assert (page.page, page.pages, page.has_next, page.prev_num) == (1, 1, False, None) and page.items


# ---------------------------------------------------------------- forms
@pytest.mark.parametrize("value", ["abc", "²", "9" * 5000, "-1", " 1"])
def test_assignees_and_labels_that_are_no_ids_are_refused_not_dropped(logged_in, team, value):
    """Regression: such values were dropped (or crashed int()), so "abc" silently unassigned everyone and a
    task was created without the assignee the form named (UC-14 E1)."""
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Assigned", assignee_ids=[member.id])
    pid, board = project.id, f"http://localhost/projects/{project.id}"
    cases = [(f"/tasks/{task.id}", {"title": "Assigned", "assignees": [value]}, "Tasks can only be assigned"),
             (f"/tasks/{task.id}", {"title": "Assigned", "labels": [value]}, "Unknown label for this project."),
             (f"/projects/{pid}/tasks", {"title": "New", "assignees": [value]}, "Tasks can only be assigned"),
             (f"/projects/{pid}/tasks", {"title": "New", "labels": [value]}, "Unknown label for this project.")]
    for path, form, message in cases:
        response = logged_in.post(path, data={"priority": "medium", **form}, headers={"Referer": board},
                                  follow_redirects=True)
        assert message in response.get_data(as_text=True), (path, form)
    assert task.assignees == [member] and len(project.tasks) == 1


@pytest.mark.parametrize("value", [" 2", "2_0", "+2", "²", "9" * 25])
def test_a_stage_id_that_is_no_id_moves_nothing(logged_in, project, owner, value):
    """int() read " 2" and "+2" as 2, so they moved the task (and deleted a stage); now a stage id must be one."""
    todo, doing = stage(project, "To Do"), stage(project, "In Progress")
    assert doing.id == 2
    task = task_service.create_task(owner, project, "Stays", todo.id)
    for path, form in ((f"/tasks/{task.id}", {"title": "Stays", "priority": "medium", "stage_id": value}),
                       (f"/projects/{project.id}/tasks", {"title": "Lost", "stage_id": value}),
                       (f"/projects/{project.id}/stages/{todo.id}/delete", {"move_to": value})):
        response = logged_in.post(path, data=form, headers={"Accept": "application/json"})
        assert response.status_code == 404 and response.get_json() == {"error": "Stage not found."}, path
    assert task.stage == todo and len(project.tasks) == 1 and len(project.stages) == 3
    arabic = logged_in.post(f"/tasks/{task.id}", data={"title": "Stays", "priority": "medium", "stage_id": "٢"})
    assert arabic.status_code == 302 and task.stage == doing  # "٢" is 2


def test_a_notification_id_that_is_no_id_marks_nothing_read(client, team):
    """It was read as "no id", which marks every notification read."""
    project, owner, member = team["project"], team["owner"], team["member"]
    login(client, member.email)
    task_service.create_task(owner, project, "For Mia", assignee_ids=[member.id])
    assert activity_service.unread_count(member) == 2              # invited, assigned
    for value in ("abc", "²", "9" * 25, "-1", " 1"):
        assert client.post("/notifications/read", data={"id": value}).status_code == 302
    assert activity_service.unread_count(member) == 2
    first = activity_service.notifications_for(member)[0]
    client.post("/notifications/read", data={"id": str(first.id)})
    assert activity_service.unread_count(member) == 1
    client.post("/notifications/read")
    assert activity_service.unread_count(member) == 0


# ---------------------------------------------------------------- the move API
@pytest.mark.parametrize("body, message", [
    ('{"stage_id": %(done)d, "position": 1e400}', "stage_id and position must be integers."),
    ('{"stage_id": Infinity, "position": 0}', "stage_id and position must be integers."),
    ('{"stage_id": %(done)d, "position": -Infinity}', "stage_id and position must be integers."),
    ('{"stage_id": %(done)d, "position": NaN}', "stage_id and position must be integers."),
    ('{"stage_id": %(done)d, "position": 1.5}', "stage_id and position must be integers."),
    ('{"stage_id": %(done)d, "position": true}', "stage_id and position must be integers."),
    ('{"stage_id": "%(done)d", "position": 0}', "stage_id and position must be integers."),
    ('{"stage_id": %(done)d, "position": null}', "stage_id and position must be integers."),
    ('{"stage_id": %(done)d, "position": -1}', "position must be a whole number from 0 to 2147483647."),
    ('{"stage_id": %(done)d, "position": 2147483648}', "position must be a whole number from 0 to 2147483647."),
    ("5", "stage_id and position are required."),
    ('"stage_id position"', "stage_id and position are required."),
    ("[1, 2]", "stage_id and position are required."),
    ('{"stage_id": %(done)d}', "stage_id and position are required."),
    ('{"stage_id": %(done)d, "position": ', "stage_id and position are required."),
])
def test_the_move_api_takes_a_json_object_with_integer_stage_id_and_position(logged_in, project, owner, body,
                                                                             message):
    """Regression: Infinity and 1e400 overflowed int() and a body that is no object (5) raised a
    TypeError: 500s instead of the documented 400. 1.5, true and "2" were coerced into moves."""
    task = task_service.create_task(owner, project, "Card")
    response = logged_in.post(f"/api/tasks/{task.id}/move", data=body % {"done": stage(project, "Done").id},
                              content_type="application/json")
    assert response.status_code == 400 and response.get_json() == {"error": message}
    assert task.stage.name == "To Do"


def test_a_move_body_nested_too_deeply_to_parse_is_refused(logged_in, project, owner):
    """Regression: 100,000 nested arrays (100 KB, below the size limit) raised a RecursionError: a 500."""
    task = task_service.create_task(owner, project, "Card")
    response = logged_in.post(f"/api/tasks/{task.id}/move", data="[" * 100_000, content_type="application/json")
    assert response.status_code == 400 and response.get_json() == {"error": "stage_id and position are required."}


def test_a_move_body_nested_as_deeply_as_json_allows_is_still_read(logged_in, project, owner):
    """The NUL check walked bodies by recursion, so 600 nested arrays (parsed fine) crashed it: a 500."""
    task = task_service.create_task(owner, project, "Card")
    done = stage(project, "Done")
    body = '{"stage_id": %d, "position": 0, "note": %s}' % (done.id, "[" * 600 + "]" * 600)
    response = logged_in.post(f"/api/tasks/{task.id}/move", data=body, content_type="application/json")
    assert response.status_code == 200 and task.stage == done
    nul = '{"stage_id": %d, "position": 0, "note": %s}' % (done.id, "[" * 600 + '"\\u0000"' + "]" * 600)
    response = logged_in.post(f"/api/tasks/{task.id}/move", data=nul, content_type="application/json")
    assert response.status_code == 400 and "NUL" in response.get_json()["error"]


@pytest.mark.parametrize("stage_id", [0, -1, 2**31, 10**30])
def test_the_move_api_answers_stage_ids_of_no_stage_with_404(logged_in, project, owner, stage_id):
    task = task_service.create_task(owner, project, "Card")
    response = logged_in.post(f"/api/tasks/{task.id}/move", json={"stage_id": stage_id, "position": 0})
    assert response.status_code == 404 and response.get_json() == {"error": "Stage not found."}


def test_the_move_api_reports_every_stage_s_active_tasks(logged_in, project, owner):
    todo, doing, done = (stage(project, name) for name in ("To Do", "In Progress", "Done"))
    task = task_service.create_task(owner, project, "Moving", todo.id)
    task_service.set_archived(owner, task_service.create_task(owner, project, "Archived", doing.id), True)
    response = logged_in.post(f"/api/tasks/{task.id}/move", json={"stage_id": doing.id, "position": 0})
    assert response.get_json()["stage_counts"] == {str(todo.id): 0, str(doing.id): 1, str(done.id): 0}


# ---------------------------------------------------------------- links
JUNK = "project_id=999&endpoint=x&_method=POST&_external=1&_anchor=x&_scheme=https&task_id=7"


def _hrefs(page: str, prefix: str) -> list[str]:
    """The links and form actions of ``page`` that start with ``prefix``."""
    return [href.replace("&amp;", "&") for href in re.findall(r'(?:href|action)="([^"]+)"', page)
            if href.startswith(prefix)]


def test_board_links_keep_the_filters_and_nothing_else_of_the_query(logged_in, project, owner):
    """Regression: every key of the query went into url_for, so ?project_id= and ?endpoint= raised a
    TypeError and ?_method=POST a BuildError (500s), and ?_external= and ?_anchor= changed every card link."""
    task = task_service.create_task(owner, project, "Card", priority="high")
    for path in (f"/projects/{project.id}?priority=high&{JUNK}",
                 f"/projects/{project.id}?task={task.id}&priority=high&{JUNK}"):
        response = logged_in.get(path)
        page = response.get_data(as_text=True)
        assert response.status_code == 200, path
        assert not re.search(r'(?:href|action)="(?:https?:)?//', page.replace("https://fonts.", ""))
        links = [urlsplit(link) for link in _hrefs(page, "/") if "?" in link and not link.startswith("/static/")]
        # ?_anchor=x reaches no link: the only fragment is the one closing the panel, back to its card.
        assert links and all(link.fragment in ("", f"task-{task.id}") for link in links)
        assert all(parse_qs(link.query).get("priority") == ["high"] for link in links)
        assert set().union(*(parse_qs(link.query) for link in links)) == {"priority", "task", "stage_id"}
    panel = logged_in.get(f"/projects/{project.id}?task={task.id}&priority=high&{JUNK}").get_data(as_text=True)
    assert f'href="/projects/{project.id}?priority=high#task-{task.id}" aria-label="Close"' in panel


def test_activity_pager_links_keep_the_filters_and_nothing_else_of_the_query(app, logged_in, project, owner):
    app.config["ACTIVITY_PAGE_SIZE"] = 1
    task_service.create_task(owner, project, "A")
    task_service.create_task(owner, project, "B")
    pid = project.id
    response = logged_in.get(f"/projects/{pid}/activity?type=task&actor={owner.id}&{JUNK}")
    assert response.status_code == 200
    assert _hrefs(response.get_data(as_text=True), f"/projects/{pid}/activity?") == [
        f"/projects/{pid}/activity?page=2&type=task&actor={owner.id}"]
    response = logged_in.get(f"/projects/{pid}/activity?page=2&{JUNK}")
    assert _hrefs(response.get_data(as_text=True), f"/projects/{pid}/activity?") == [
        f"/projects/{pid}/activity?page=1", f"/projects/{pid}/activity?page=3"]


def test_filters_keep_only_valid_choices(team):
    """What the filter bar shows is what filters: values that are no valid choice are left out."""
    member = team["member"]
    args = {"q": " WEB-1 ", "assignee": "٣", "label": "x", "priority": "critical", "due": "soon",
            "archived": "1", "project_id": "9"}
    assert task_service.TaskFilter(args).as_args() == {"q": "WEB-1", "assignee": "3", "due": "soon",
                                                       "archived": "1"}
    assert task_service.TaskFilter({"assignee": "me", "label": str(member.id)}).as_args() == {
        "assignee": "me", "label": str(member.id)}
    assert not task_service.TaskFilter({"assignee": "²", "priority": "x", "due": "later"}).active
