"""The pages' scripts in a real browser (NFR-03): the keyboard on filters, roles, the task panel, its comment edit
forms and the phone navigation; unsaved panel input; long words on a phone and busy cards in their columns; and
drag-and-drop positions, WIP limits, meters and story points.

The app is served from a thread on a database of its own (see conftest.threaded_app), with CSRF protection on, and
Microsoft Edge, Chrome or Playwright's own Chromium drives it headless. Where Playwright or such a browser is not
installed the tests are skipped (to run them: pip install -r requirements-dev.txt; python -m playwright install
chromium), except where LANES_REQUIRE_BROWSER=1, as in CI: there a missing Playwright or browser fails the run.
"""
import importlib
import os
import threading
from datetime import date, timedelta

import pytest
from werkzeug.serving import make_server

import repositories
from models import Role, Task
from services import auth_service, project_service, stage_service, task_service
from conftest import threaded_app

REQUIRED = os.environ.get("LANES_REQUIRE_BROWSER") == "1"
sync_api = importlib.import_module("playwright.sync_api") if REQUIRED else pytest.importorskip("playwright.sync_api")

PASSWORD = "Password123"
DISCARD = "You have unsaved changes in this task. Discard them?"
URL = "https://faculty.university.edu.eg/en/departments/computational-sciences/staff-directory"


@pytest.fixture(scope="module")
def chromium():
    """A headless Chromium-based browser: Edge or Chrome when installed, otherwise Playwright's Chromium."""
    with sync_api.sync_playwright() as playwright:
        for channel in ("msedge", "chrome", None):
            try:
                browser = playwright.chromium.launch(channel=channel)
                break
            except sync_api.Error:
                continue
        else:
            if REQUIRED:
                pytest.fail("Playwright has no Chromium-based browser to run.")
            pytest.skip("Playwright has no Chromium-based browser to run.")
        yield browser
        browser.close()


class Site:
    """The app served from a thread. Each database step runs in an app context of its own, so it sees what
    the browser's requests committed, and no transaction stays open while the browser works."""

    def __init__(self, app, base: str):
        self.app, self.base, self.contexts = app, base, []

    def run(self, step):
        with self.app.app_context():
            return step()

    def open(self, browser, email: str, width: int = 1280, height: int = 800):
        """A new browser tab of ``width`` x ``height``, signed in as ``email``."""
        context = browser.new_context(viewport={"width": width, "height": height})
        self.contexts.append(context)
        page = context.new_page()
        page.goto(self.base + "/login")
        page.fill("#email", email)
        page.fill("#password", PASSWORD)
        with page.expect_navigation():
            page.click("button[type=submit]")
        return page


@pytest.fixture()
def site(tmp_path):
    app = threaded_app(tmp_path, {"WTF_CSRF_ENABLED": True})
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    served = Site(app, f"http://127.0.0.1:{server.server_port}")
    yield served
    for context in served.contexts:
        context.close()
    server.shutdown()
    thread.join()
    with app.app_context():
        repositories.dispose()


def _team() -> dict:
    """Olivia (owner), Adam (admin), Mia (member) and Victor (viewer) on the project "Website Relaunch", whose
    stages are todo, doing and done."""
    owner = auth_service.register("Olivia Owner", "owner@lanes.test", PASSWORD)
    project = project_service.create_project(owner, "Website Relaunch", key="WEB")
    team = {"owner": owner, "project": project}
    for role, name in ((Role.ADMIN, "Adam Admin"), (Role.MEMBER, "Mia Member"), (Role.VIEWER, "Victor Viewer")):
        team[role] = auth_service.register(name, f"{role}@lanes.test", PASSWORD)
        project_service.add_member(owner, project, team[role].email, role)
    team["todo"], team["doing"], team["done"] = sorted(project.stages, key=lambda s: s.position)
    return team


def _documents(page) -> list[str]:
    """The pages the tab loads from now on: form posts and navigations, not the scripts' requests."""
    loads = []
    page.on("request", lambda request: loads.append(request.url) if request.resource_type == "document" else None)
    return loads


def _focused(page, selector: str) -> bool:
    return page.evaluate("selector => document.activeElement.matches(selector)", selector)


def _titles(page, stage_id: int) -> list[str]:
    return page.locator(f".column[data-stage-id='{stage_id}'] .task-card .task-title").all_inner_texts()


def _card(page, task_id: int):
    return page.locator(f".task-card[data-task-id='{task_id}']")


# ---------------------------------------------------------------- keyboard-safe selects
def test_arrow_keys_browse_roles_and_filters_without_submitting_them(chromium, site):
    """Regression: one ArrowDown on a member's role (or a board filter) submitted it, since Edge and Chrome change
    a closed select on every arrow key: the member became an admin, and each filter step reloaded the page."""
    def build():
        team = _team()
        return team["project"].id, team[Role.MEMBER].id
    project_id, member_id = site.run(build)

    def role():
        return repositories.memberships.get_for(repositories.projects.get(project_id), member_id).role
    page = site.open(chromium, "owner@lanes.test")
    loads = _documents(page)
    page.goto(f"{site.base}/projects/{project_id}/settings")
    page.get_by_label("Role for Mia Member").focus()
    loads.clear()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")
    page.wait_for_timeout(300)
    assert loads == [] and site.run(role) == Role.MEMBER
    page.get_by_label("Role for Mia Member").select_option(Role.ADMIN)
    with page.expect_navigation():
        page.get_by_role("button", name="Save the role of Mia Member").click()
    assert site.run(role) == Role.ADMIN

    page.goto(f"{site.base}/projects/{project_id}")
    filters = page.locator(".filterbar")
    due = filters.get_by_label("Due date")
    due.focus()
    loads.clear()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(300)
    assert loads == []  # an arrow key never submits the filter
    if due.input_value() != "soon":  # macOS Chromium opens the list on an arrow key instead of changing the value
        page.keyboard.press("Escape")
        due.evaluate("select => { select.value = 'soon'; }")
    with page.expect_navigation():
        page.keyboard.press("Enter")
    assert "due=soon" in page.url
    with page.expect_navigation():  # a pick with the mouse still applies at once
        page.locator(".filterbar").get_by_label("Priority").select_option("high")
    assert "due=soon" in page.url and "priority=high" in page.url


# ---------------------------------------------------------------- task panel: Escape and unsaved edits
def _task_panel(site, title="Release blocker"):
    def build():
        team = _team()
        return team["project"].id, task_service.create_task(team["owner"], team["project"], title).id
    project_id, task_id = site.run(build)
    return project_id, task_id, f"{site.base}/projects/{project_id}?task={task_id}"


def test_escape_leaves_a_panel_field_first_and_asks_before_typed_text_is_lost(chromium, site):
    """Regression: Esc closed the task panel from inside the comment box and threw the typed text away."""
    _project_id, _task_id, panel = _task_panel(site)
    page = site.open(chromium, "member@lanes.test")
    page.goto(panel)
    with page.expect_navigation():  # nothing typed: Esc closes it at once (SRS 3.5.1)
        page.keyboard.press("Escape")
    assert "task=" not in page.url

    page.goto(panel)
    comment = page.get_by_label("Comment", exact=True)
    comment.fill("Half-written comment")
    page.keyboard.press("Escape")
    assert page.url == panel and _focused(page, "[role=dialog]")
    questions = []
    page.once("dialog", lambda dialog: (questions.append(dialog.message), dialog.dismiss()))
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert questions == [DISCARD] and page.url == panel and comment.input_value() == "Half-written comment"
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_navigation():
        page.keyboard.press("Escape")
    assert "task=" not in page.url


def test_another_panel_form_asks_before_unsaved_task_edits_are_lost(chromium, site):
    """Regression: each panel form posts only its own fields, so commenting after changing the priority saved
    the comment and silently dropped the priority."""
    _project_id, task_id, panel = _task_panel(site)
    page = site.open(chromium, "member@lanes.test")
    page.goto(panel)
    posts = []
    page.on("request", lambda request: posts.append(request.url) if request.method == "POST" else None)
    priority = page.locator("#task-form select[name=priority]")
    priority.select_option("urgent")
    page.get_by_label("Comment", exact=True).fill("Assigned to Mia")
    questions = []
    page.once("dialog", lambda dialog: (questions.append(dialog.message), dialog.dismiss()))
    page.get_by_role("button", name="Comment", exact=True).click()
    page.wait_for_timeout(300)
    assert questions == [DISCARD] and posts == [] and priority.input_value() == "urgent"
    page.once("dialog", lambda dialog: dialog.accept())  # Save changes asks about the comment draft the same way
    with page.expect_navigation():
        page.get_by_role("button", name="Save changes").click()
    assert site.run(lambda: repositories.tasks.get(task_id).priority) == "urgent"


# ---------------------------------------------------------------- task panel focus
def test_the_panel_takes_the_focus_keeps_it_and_gives_it_back_to_its_card(chromium, site):
    """Regression: opening a task left focus at the top of the page (38 Tab presses through hidden controls to
    reach the panel), and closing it lost the place on the board."""
    def build():
        team = _team()
        return team["project"].id, [task_service.create_task(team["owner"], team["project"], f"Task {n}")
                                    for n in range(3)][1].id
    project_id, task_id = site.run(build)
    page = site.open(chromium, "member@lanes.test")
    page.goto(f"{site.base}/projects/{project_id}")
    _card(page, task_id).focus()
    with page.expect_navigation():
        page.keyboard.press("Enter")
    assert _focused(page, "[role=dialog]")
    page.keyboard.press("Tab")
    assert _focused(page, "[role=dialog] [aria-label=Close]")
    for _ in range(30):  # the page behind the dialog is inert: Tab stays in it (or goes to the browser itself)
        page.keyboard.press("Tab")
        assert page.evaluate("!document.activeElement.closest('.shell') || "
                             "!!document.activeElement.closest('[role=dialog]')")
    page.locator("[role=dialog]").focus()
    with page.expect_navigation():
        page.keyboard.press("Escape")
    assert page.url.endswith(f"#task-{task_id}") and _focused(page, f".task-card[data-task-id='{task_id}']")


# ---------------------------------------------------------------- phone navigation
def test_the_closed_phone_navigation_is_out_of_reach_and_opening_it_moves_the_focus_in(chromium, site):
    """Regression: below 900 px the closed drawer's links were the first nine (invisible) tab stops, and opening
    it left focus on the covered menu button."""
    site.run(_team)
    page = site.open(chromium, "owner@lanes.test", 360, 740)
    page.goto(f"{site.base}/home")
    page.keyboard.press("Tab")
    assert _focused(page, "[data-skip-link]")  # the skip link comes first, then the menu button: no hidden link
    page.keyboard.press("Tab")
    assert _focused(page, "[data-nav-open]")
    page.keyboard.press("Enter")
    assert _focused(page, "#sidebar a") and page.get_attribute("[data-nav-open]", "aria-expanded") == "true"
    page.keyboard.press("Shift+Tab")              # the page behind the drawer is out of reach, the skip link too
    assert page.evaluate("!!document.activeElement.closest('#sidebar') || document.activeElement === document.body")
    page.keyboard.press("Escape")
    assert _focused(page, "[data-nav-open]") and page.get_attribute("[data-nav-open]", "aria-expanded") == "false"


# ---------------------------------------------------------------- long words, row actions and chips
def test_long_words_do_not_widen_any_page_on_a_phone(chromium, site):
    """Regression: a task title with a URL made Home, Activity and the Inbox 73-126 px wider than a 360 px
    phone, so the whole page scrolled sideways."""
    def build():
        team = _team()
        task = task_service.create_task(team["owner"], team["project"], f"Fix {URL} redirect",
                                        assignee_ids=[team[Role.MEMBER].id])
        task_service.add_comment(team["owner"], task, f"See {URL}?from=newsletter")
        return team["project"].id, task.id
    project_id, task_id = site.run(build)
    pages = {"member@lanes.test": ["/home", f"/projects/{project_id}/activity", "/notifications",
                                   f"/projects/{project_id}?task={task_id}", "/my-tasks", "/search?q=redirect"],
             "owner@lanes.test": ["/admin", f"/projects/{project_id}/settings"]}  # the owner is the site admin
    for email, paths in pages.items():
        page = site.open(chromium, email, 360, 740)
        for path in paths:
            page.goto(site.base + path)
            widths = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
            assert widths[0] <= widths[1], (path, widths)


def test_row_actions_show_on_keyboard_focus_and_chip_avatars_keep_their_own_style(chromium, site):
    """Regression: a keyboard-focused "Delete comment" button stayed at opacity 0, and the assignee chips
    restyled the avatar inside them, which got grey, off-centre initials."""
    def build():
        team = _team()
        task = task_service.create_task(team["owner"], team["project"], "Discussed", assignee_ids=[team["owner"].id])
        task_service.add_comment(team["owner"], task, "Remove me later")
        return team["project"].id, task.id
    project_id, task_id = site.run(build)
    page = site.open(chromium, "owner@lanes.test")
    page.goto(f"{site.base}/projects/{project_id}?task={task_id}")
    actions = page.locator(".comment .hover-actions")
    assert actions.evaluate("form => getComputedStyle(form).opacity") == "0"  # hidden until hovered or focused
    page.get_by_role("button", name="Delete comment").focus()
    page.wait_for_timeout(400)  # past the fade-in
    assert actions.evaluate("form => getComputedStyle(form).opacity") == "1"
    avatar = page.locator(".chip-toggle .avatar").first.evaluate(
        "a => [getComputedStyle(a).color, getComputedStyle(a).paddingLeft, getComputedStyle(a).borderRadius]")
    assert avatar == ["rgb(255, 255, 255)", "0px", "50%"]


# ---------------------------------------------------------------- FR-25
def test_a_comment_is_edited_in_place_with_the_keyboard(chromium, site):
    """FR-25 (UC-25): Edit opens the form with the focus in the text; Esc and Cancel close it in place with the
    text as it was, and Ctrl+Enter saves it, after which the panel shows the comment marked "edited"."""
    def build():
        team = _team()
        task = task_service.create_task(team["owner"], team["project"], "Discussed")
        return team["project"].id, task.id, task_service.add_comment(team[Role.MEMBER], task, "Frist draft").id
    project_id, task_id, comment_id = site.run(build)
    page = site.open(chromium, "member@lanes.test")
    page.goto(f"{site.base}/projects/{project_id}?task={task_id}")
    loads = _documents(page)
    comment = page.locator(f"#comment-{comment_id}")
    edit, text = comment.locator("summary"), comment.get_by_label("Comment text")
    body = comment.locator(".comment-body")
    edit.click()
    sync_api.expect(text).to_be_focused()
    assert not body.is_visible()                                   # the form takes the text's place
    page.keyboard.type(" that I regret")
    page.keyboard.press("Escape")
    sync_api.expect(edit).to_be_focused()
    sync_api.expect(text).to_have_value("Frist draft")
    assert not text.is_visible() and body.inner_text() == "Frist draft"
    page.keyboard.press("Enter")                                   # the keyboard opens it again
    sync_api.expect(text).to_be_focused()
    page.keyboard.type(" again")
    comment.get_by_role("link", name="Cancel").click()
    sync_api.expect(text).to_have_value("Frist draft")
    assert loads == [] and not text.is_visible()                   # neither Esc nor Cancel left the page
    edit.click()
    sync_api.expect(text).to_be_focused()                          # the caret is at the end: fill replaces it all
    text.fill("First draft")
    with page.expect_navigation():
        page.keyboard.press("Control+Enter")
    assert site.run(lambda: repositories.comments.get(comment_id).body) == "First draft"
    assert page.url.endswith(f"#comment-{comment_id}") and _focused(page, f"#comment-{comment_id}")
    assert body.inner_text() == "First draft" and comment.get_by_title("Edited just now").inner_text() == "edited"


def test_escape_elsewhere_keeps_a_comment_correction_and_asks_before_it_is_lost(chromium, site):
    """FR-25 review: Esc anywhere in the panel closed every open comment edit form and silently threw away the
    correction typed into it: Esc in the description, the comment box or another edit form. Esc now closes only
    the form it is pressed in, and elsewhere a correction is unsaved input like any other."""
    def build():
        team = _team()
        task = task_service.create_task(team["owner"], team["project"], "Discussed")
        return team["project"].id, task.id, [task_service.add_comment(team[Role.MEMBER], task, text).id
                                             for text in ("It fails on iOS 17.", "Also on Android.")]
    project_id, task_id, comment_ids = site.run(build)
    panel = f"{site.base}/projects/{project_id}?task={task_id}"
    page = site.open(chromium, "member@lanes.test")
    page.goto(panel)
    first, second = (page.locator(f"#comment-{comment_id}") for comment_id in comment_ids)
    correction, other = first.get_by_label("Comment text"), second.get_by_label("Comment text")
    first.locator("summary").click()
    sync_api.expect(correction).to_be_focused()
    page.keyboard.type(" Not on iOS 16.")
    typed = "It fails on iOS 17. Not on iOS 16."
    for field in (page.locator("#description"), page.get_by_label("Comment", exact=True)):
        field.focus()
        page.keyboard.press("Escape")                             # leaves the field, and only that
        assert _focused(page, "[role=dialog]") and correction.is_visible() and correction.input_value() == typed
    second.locator("summary").click()
    sync_api.expect(other).to_be_focused()
    page.keyboard.press("Escape")                                 # closes the form it is pressed in, no other
    sync_api.expect(second.locator("summary")).to_be_focused()
    assert not other.is_visible() and correction.is_visible() and correction.input_value() == typed
    questions = []
    page.once("dialog", lambda dialog: (questions.append(dialog.message), dialog.dismiss()))
    page.keyboard.press("Escape")                                 # closing the panel asks first
    page.wait_for_timeout(300)
    assert questions == [DISCARD] and page.url == panel and correction.input_value() == typed
    correction.focus()
    page.keyboard.press("Escape")                                 # in the form itself Esc cancels the edit
    sync_api.expect(first.locator("summary")).to_be_focused()
    sync_api.expect(correction).to_have_value("It fails on iOS 17.")
    with page.expect_navigation():                                # nothing unsaved now: the panel closes at once
        page.keyboard.press("Escape")
    assert "task=" not in page.url


# ---------------------------------------------------------------- drag and drop
def test_a_drop_lands_where_it_was_made_also_with_hidden_tasks_and_survives_a_reload(chromium, site):
    """Regression: the drop position counted only the cards on screen, but the server counts every task of
    the stage. With an archived and a filtered-out task, dragging A above E saved it above C instead."""
    def build():
        team = _team()
        tasks = {title: task_service.create_task(team["owner"], team["project"], title, team["todo"].id,
                                                 priority="low" if title == "D" else "high") for title in "ABCDE"}
        task_service.set_archived(team["owner"], tasks["B"], True)
        task_service.create_task(team["owner"], team["project"], "Doing", team["doing"].id, priority="high")
        return (team["project"].id, team["todo"].id, team["doing"].id,
                {title: task.id for title, task in tasks.items()})
    project_id, todo, doing, ids = site.run(build)
    page = site.open(chromium, "member@lanes.test", 1500, 900)
    page.goto(f"{site.base}/projects/{project_id}?priority=high")
    last = _card(page, ids["E"])
    with page.expect_response("**/move"):
        _card(page, ids["A"]).drag_to(last, target_position={"x": 40, "y": 4})
    assert _titles(page, todo) == ["C", "A", "E"]
    with page.expect_response("**/move"):  # again, from the positions the first drop renumbered
        _card(page, ids["C"]).drag_to(last, target_position={"x": 40, "y": 4})
    with page.expect_response("**/move"):  # and to the end of another column
        last.drag_to(page.locator(f".column[data-stage-id='{doing}'] [data-dropzone]"))
    seen = (_titles(page, todo), _titles(page, doing))
    page.reload()
    assert seen == (_titles(page, todo), _titles(page, doing)) == (["A", "C"], ["Doing", "E"])
    order = site.run(lambda: [t.title for t in Task.query.filter_by(stage_id=todo).order_by(Task.position)])
    assert order == ["B", "D", "A", "C"]


def test_the_wip_check_counts_the_tasks_the_filters_hide(chromium, site):
    """Regression: the browser counted the visible cards, so with a filter it let a drop into a full stage
    through (the server then refused it). It now uses the stage's own count, and says why it refuses."""
    def build():
        team = _team()
        owner, project, doing = team["owner"], team["project"], team["doing"]
        stage_service.update_stage(owner, project, doing.id, doing.name, 2)
        task_service.create_task(owner, project, "Shown", doing.id, priority="high")
        task_service.create_task(owner, project, "Filtered out", doing.id, priority="low")
        return project.id, doing.id, task_service.create_task(owner, project, "Waiting", team["todo"].id,
                                                              priority="high").id
    project_id, doing, waiting = site.run(build)
    page = site.open(chromium, "member@lanes.test", 1500, 900)
    page.goto(f"{site.base}/projects/{project_id}?priority=high")
    moves = []
    page.on("request", lambda request: moves.append(request.url) if "/move" in request.url else None)
    _card(page, waiting).drag_to(page.locator(f".column[data-stage-id='{doing}'] [data-dropzone]"))
    page.wait_for_timeout(500)
    assert moves == [] and _titles(page, doing) == ["Shown"]
    assert "has reached its WIP limit of 2" in page.locator(".toast").inner_text()


def test_a_drop_updates_the_wip_meter_and_the_due_date_colour(chromium, site):
    """Regression: after a drag the bar meter (limits above 12) kept its old width and label, and it never
    turned amber or red, and a card dragged into Done kept its red "overdue" date."""
    def build():
        team = _team()
        review = stage_service.add_stage(team["owner"], team["project"], "Review", 13)
        late = (date.today() - timedelta(days=1)).isoformat()
        tasks = [task_service.create_task(team["owner"], team["project"], f"Review {n}", review.id,
                                          due_date=late if n == 0 else None) for n in range(13)]
        return team["project"].id, review.id, team["done"].id, tasks[0].id
    project_id, review, done, late_task = site.run(build)
    page = site.open(chromium, "member@lanes.test", 1700, 900)
    page.goto(f"{site.base}/projects/{project_id}")
    meter = page.locator(f".column[data-stage-id='{review}'] .wip-bar")
    assert meter.get_attribute("class") == "wip-bar full"
    quick_add = page.locator(f".column[data-stage-id='{review}'] .quick-add")
    note = page.locator(f".column[data-stage-id='{review}'] .wip-note")
    assert not quick_add.is_visible() and note.is_visible()  # a full column offers no quick add
    card = _card(page, late_task)
    due = card.locator(".task-meta .meta").first  # the due date comes first
    assert due.get_attribute("class").split() == ["meta", "overdue"]
    with page.expect_response("**/move"):
        card.drag_to(page.locator(f".column[data-stage-id='{done}'] [data-dropzone]"))
    page.wait_for_timeout(100)
    assert meter.get_attribute("class").split() == ["wip-bar"]
    assert meter.get_attribute("aria-label") == "12 of 13 work-in-progress slots used"
    assert meter.locator("i").evaluate("bar => bar.style.width").startswith("92.3")
    assert due.get_attribute("class").split() == ["meta", "complete"]
    assert page.locator(f".column[data-stage-id='{review}'] [data-count]").inner_text() == "12/13"
    assert quick_add.is_visible() and not note.is_visible()  # room again: the quick add is back


def test_only_a_card_released_on_a_full_stage_is_refused_with_a_message(chromium, site):
    """A card that passed over a full column and was then released where the board takes no card (the filter
    bar, the page head) or the drag cancelled there showed "“In Progress” has reached its WIP limit": only a
    move over another column cleared the full column's mark, which also stayed red outside the board."""
    def build():
        team = _team()
        stage_service.update_stage(team["owner"], team["project"], team["doing"].id, team["doing"].name, 1)
        task_service.create_task(team["owner"], team["project"], "Busy", team["doing"].id)
        card = task_service.create_task(team["owner"], team["project"], "Card A", team["todo"].id)
        return team["project"].id, team["doing"].id, card.id
    project_id, doing, card_id = site.run(build)
    page = site.open(chromium, "member@lanes.test", 1500, 900)
    moves = []
    page.on("request", lambda request: moves.append(request.url) if "/move" in request.url else None)

    def drag(*points, cancel=False):
        page.goto(f"{site.base}/projects/{project_id}")
        start = _card(page, card_id).bounding_box()
        page.mouse.move(start["x"] + 20, start["y"] + 10)
        page.mouse.down()
        page.mouse.move(start["x"] + 30, start["y"] + 30, steps=4)
        for x, y in points:
            page.mouse.move(x, y, steps=6)
            page.wait_for_timeout(100)  # moves sent faster than the browser's drag events are lost
        page.mouse.move(x + 4, y + 2, steps=2)  # a hand never rests quite still: the browser's last dragover
        page.wait_for_timeout(200)
        marked = page.locator(".column.drag-blocked").count()
        if cancel:
            page.keyboard.press("Escape")
        page.mouse.up()
        page.wait_for_timeout(400)
        return marked, page.locator(".toast").all_inner_texts()

    page.goto(f"{site.base}/projects/{project_id}")
    full = page.locator(f".column[data-stage-id='{doing}']").bounding_box()
    priority = page.locator(".filterbar select[name=priority]").bounding_box()
    over_full = (full["x"] + 60, full["y"] + 120)
    on_the_bar = (priority["x"] + priority["width"] / 2, priority["y"] + priority["height"] / 2)
    assert drag(over_full, on_the_bar) == (0, [])
    assert drag(over_full, on_the_bar, cancel=True) == (0, [])
    marked, toasts = drag(over_full)
    assert marked == 1 and len(toasts) == 1 and "“In Progress” has reached its WIP limit of 1" in toasts[0]
    assert moves == []


# ---------------------------------------------------------------- FR-23
def _points(page, stage_id: int) -> tuple[str, bool, str]:
    """A column's story points: their number, whether they show, and their text."""
    total = page.locator(f".column[data-stage-id='{stage_id}'] .column-points")
    return total.get_attribute("data-points"), total.is_visible(), total.text_content()


def test_a_drop_carries_the_estimate_from_one_column_total_to_the_other(chromium, site):
    """FR-23 with FR-12 ("the board updates immediately"): a dragged card's story points leave the total of its old
    column for that of its new one at once, a total shows only above zero, and a reload shows the same."""
    def build():
        team = _team()
        five, one = (task_service.create_task(team["owner"], team["project"], title, team["todo"].id, estimate=points)
                     for title, points in (("Five", 5), ("One", 1)))
        return team["project"].id, team["todo"].id, team["doing"].id, five.id, one.id
    project_id, todo, doing, five, one = site.run(build)
    page = site.open(chromium, "member@lanes.test", 1500, 900)
    page.goto(f"{site.base}/projects/{project_id}")
    assert (_points(page, todo), _points(page, doing)) == (("6", True, "6 pts"), ("0", False, "0 pts"))
    target = page.locator(f".column[data-stage-id='{doing}'] [data-dropzone]")
    doing_points = page.locator(f".column[data-stage-id='{doing}'] .column-points")
    with page.expect_response("**/move"):
        _card(page, five).drag_to(target)
    sync_api.expect(doing_points).to_have_attribute("data-points", "5")
    assert (_points(page, todo), _points(page, doing)) == (("1", True, "1 pt"), ("5", True, "5 pts"))
    with page.expect_response("**/move"):
        _card(page, one).drag_to(target)
    sync_api.expect(doing_points).to_have_attribute("data-points", "6")
    shown = (_points(page, todo), _points(page, doing))
    assert shown == (("0", False, "0 pts"), ("6", True, "6 pts"))
    page.reload()
    assert (_points(page, todo), _points(page, doing)) == shown


CARD_SPILL = r"""cards => cards.map(card => {
  // How far anything on a card reaches past its content box: into its padding, or out of the card.
  const box = card.getBoundingClientRect(), style = getComputedStyle(card);
  const left = box.left + parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft);
  const right = box.right - parseFloat(style.borderRightWidth) - parseFloat(style.paddingRight);
  const parts = [...card.querySelectorAll("*")].map(part => part.getBoundingClientRect()).filter(r => r.width);
  return Math.round(Math.max(0, ...parts.map(r => Math.max(left - r.left, r.right - right))));
})"""


def test_a_card_with_every_detail_stays_inside_its_column(chromium, site):
    """FR-23 review: with an estimate, the details row of a card that also has a due date, a checklist, comments and
    four assignees got wider than the card. It pushed the avatars and the priority past the card's right edge,
    where the column cut them off and scrolled sideways, on phones and desktops alike."""
    def build():
        team = _team()
        owner, project = team["owner"], team["project"]
        everyone = [owner.id] + [team[role].id for role in (Role.ADMIN, Role.MEMBER, Role.VIEWER)]
        task = task_service.create_task(owner, project, "Fully loaded", priority="urgent", estimate=13,
                                        due_date=date(date.today().year + 1, 12, 20), assignee_ids=everyone)
        for step in ("Draft", "Review"):
            task_service.add_subtask(owner, task, step)
        for n in range(3):
            task_service.add_comment(owner, task, f"Comment {n}")
        return project.id
    project_id = site.run(build)
    for width in (360, 1280):
        page = site.open(chromium, "member@lanes.test", width, 800)
        page.goto(f"{site.base}/projects/{project_id}")
        meta = page.locator(".task-card .task-meta").inner_text()
        assert "Dec 20, " in meta and "0/2" in meta and "13 pts" in meta and "+1" in meta    # every detail shows
        assert page.locator(".task-card").evaluate_all(CARD_SPILL) == [0], width
        assert page.locator(".column-body").first.evaluate("body => body.scrollWidth - body.clientWidth") == 0, width


# ---------------------------------------------------------------- skip link, word breaks, refused forms
def test_the_skip_link_takes_the_keyboard_past_the_navigation(chromium, site):
    """The keyboard went through the whole sidebar (9 stops, plus one per project) before each page's content
    (WCAG 2.4.1). The first Tab now shows a link to the content, which takes the focus there."""
    site.run(_team)
    page = site.open(chromium, "owner@lanes.test")
    page.goto(f"{site.base}/home")
    link = page.locator("[data-skip-link]")
    assert link.bounding_box()["y"] + link.bounding_box()["height"] <= 0       # out of sight until focused
    page.keyboard.press("Tab")
    page.wait_for_timeout(100)
    assert _focused(page, "[data-skip-link]") and link.bounding_box()["y"] >= 0
    page.keyboard.press("Enter")
    assert _focused(page, "#main")
    page.keyboard.press("Tab")
    assert page.evaluate("!!document.activeElement.closest('#main')")       # the content's first control


SPLIT_WORDS = r"""() => {
  // Words of up to 30 characters split across lines (a break right after a hyphen is no split).
  const found = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const element = node.parentElement;
    if (!element || element.closest("script, style, .sr-only, option, textarea") || !element.getClientRects().length)
      continue;
    for (const chunk of node.data.matchAll(/\S+/g)) {
      if (chunk[0].length > 30) continue;
      for (const part of chunk[0].matchAll(/[^\s-]{2,}/g)) {
        const range = document.createRange();
        range.setStart(node, chunk.index + part.index);
        range.setEnd(node, chunk.index + part.index + part[0].length);
        const lines = new Set([...range.getClientRects()].filter(r => r.width).map(r => Math.round(r.top)));
        if (lines.size > 1) found.push(part[0]);
      }
    }
  }
  return found;
}"""


def test_ordinary_words_stay_whole_on_phones_and_desktops(chromium, site):
    """Regression: the first long-word fix (overflow-wrap: anywhere on the whole page) let flex items and table columns shrink below their
    words: from 320 to 390 px the Settings sections read "Gener|al", "Membe|rs", "Stag|es", and up to 1024 px the
    administration table broke names and e-mail addresses ("owner@x.t|est", "Alexanderson-|Feather|stone")."""
    def build():
        team = _team()
        owner, project = team["owner"], team["project"]
        long_name = auth_service.register("Maximilian Alexanderson-Featherstonehaugh", "maximilian@lanes.test",
                                          PASSWORD)
        project_service.add_member(owner, project, long_name.email, Role.MEMBER)
        task = task_service.create_task(owner, project, "Prepare the internationalization documentation",
                                        description="Responsibilities and acknowledgements",
                                        assignee_ids=[owner.id, long_name.id, team[Role.MEMBER].id])
        task_service.add_subtask(owner, task, "Characteristically comprehensive checklist")
        task_service.add_comment(team[Role.MEMBER], task, f"Unfortunately, see {URL} first.")
        return project.id, task.id
    project_id, task_id = site.run(build)
    for width in (320, 360, 1024):
        page = site.open(chromium, "owner@lanes.test", width, 800)
        for path in (f"/projects/{project_id}/settings", "/admin", "/home", f"/projects/{project_id}?task={task_id}",
                     f"/projects/{project_id}/activity", f"/projects/{project_id}/insights"):
            page.goto(site.base + path)
            assert page.evaluate(SPLIT_WORDS) == [], (width, path)
            widths = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
            assert widths[0] <= widths[1], (width, path, widths)


def test_a_refused_settings_form_opens_at_its_section_with_what_was_typed(chromium, site):
    """At 360 px a refused "Add member" came back at the top of Settings, screens above the Members section, and
    the e-mail typed into it was gone."""
    project_id = site.run(lambda: _team()["project"].id)
    page = site.open(chromium, "owner@lanes.test", 360, 740)
    page.goto(f"{site.base}/projects/{project_id}/settings")
    email = page.get_by_label("Email", exact=True)
    email.fill("nobody@lanes.test")
    with page.expect_navigation():
        page.get_by_role("button", name="Add member").click()
    assert page.url.endswith("#members") and "No Lanes account uses that email" in page.locator(".toast").inner_text()
    assert _focused(page, "input[name=email]") and email.input_value() == "nobody@lanes.test"
    box = email.bounding_box()
    assert 0 <= box["y"] and box["y"] + box["height"] <= 740                 # in view on the phone


def test_a_refused_task_save_keeps_what_was_typed_and_asks_before_it_is_lost(chromium, site):
    """A save refused by a WIP limit reloaded the panel from the database: the description typed with it was gone,
    without a way back. The panel now holds the draft, and closing it asks first, like any unsaved input."""
    def build():
        team = _team()
        stage_service.update_stage(team["owner"], team["project"], team["doing"].id, team["doing"].name, 1)
        task = task_service.create_task(team["owner"], team["project"], "Set up analytics", team["todo"].id)
        return team["project"].id, team["doing"].id, task.id
    project_id, doing, task_id = site.run(build)
    page = site.open(chromium, "member@lanes.test")
    page.goto(f"{site.base}/projects/{project_id}?task={task_id}")
    site.run(lambda: task_service.create_task(repositories.users.get_by_email("owner@lanes.test"),
                                              repositories.projects.get(project_id), "Fills it", doing))
    description = page.locator("#description")
    description.fill("A long description typed while In Progress filled up")
    page.locator("#task-form select[name=stage_id]").select_option(str(doing))
    with page.expect_navigation():
        page.get_by_role("button", name="Save changes").click()
    assert "has reached its WIP limit of 1" in page.locator(".toast").inner_text()
    assert description.input_value() == "A long description typed while In Progress filled up"
    assert page.locator(f"#task-form select[name=stage_id] option[value='{doing}']").is_disabled()
    questions = []
    page.once("dialog", lambda dialog: (questions.append(dialog.message), dialog.dismiss()))
    page.locator("[role=dialog]").focus()
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert questions == [DISCARD] and description.input_value().startswith("A long description")

def test_the_sort_control_is_browsed_with_arrows_and_applied_with_enter(chromium, site):
    """The bonus Sort control follows the same keyboard rule as the filters: an arrow key never reloads the page
    (Windows Chromium changes the value, macOS Chromium opens the list), and Enter applies the choice."""
    project_id = site.run(lambda: _team()["project"].id)
    page = site.open(chromium, "member@lanes.test")
    loads = _documents(page)
    page.goto(f"{site.base}/projects/{project_id}")
    sort = page.locator(".filterbar select[name=sort]")
    sort.focus()
    first = sort.input_value()
    loads.clear()
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(300)
    assert loads == []
    if sort.input_value() == first:  # macOS: the arrow opened the list, so close it and choose another option
        page.keyboard.press("Escape")
        sort.evaluate("select => { select.selectedIndex = select.selectedIndex === 0 ? 1 : 0; }")
    assert sort.input_value() != first
    with page.expect_navigation():
        page.keyboard.press("Enter")
    assert "sort=" in page.url
