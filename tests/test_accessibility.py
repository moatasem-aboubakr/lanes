"""Keyboard use, focus and contrast (NFR-03 "keyboard operable with visible focus"; SRS 2.6 "usable by keyboard
and readable in light and dark themes"; WCAG 2.1 AA). These tests check the markup and the style rules that the
pages' scripts and the browser rely on; tests/test_browser.py checks the behaviour itself in a real browser."""
import re
from pathlib import Path

import pytest

from models import AVATAR_COLORS, LABEL_COLORS, PROJECT_COLORS
from services import task_service
from conftest import login

STYLESHEET = Path(__file__).resolve().parents[1] / "src" / "static" / "css" / "app.css"
PHONE = "@media (max-width: 900px)"
MOUSE = "@media (hover: hover) and (pointer: fine)"


# ---------------------------------------------------------------- reading app.css
def _rules(css: str, context: str = "") -> list[tuple[str, list[str], dict[str, str]]]:
    """Every style rule of ``css`` as (the at-rule around it or "", its selectors, its declarations)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules, depth, head, start, body_start = [], 0, "", 0, 0
    for index, char in enumerate(css):
        if char == "{":
            if depth == 0:
                head, body_start = css[start:index].strip(), index + 1
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                body = css[body_start:index]
                if head.startswith("@"):
                    rules += _rules(body, " ".join(head.split()))
                else:
                    declarations = (item.partition(":") for item in body.split(";"))
                    rules.append((context, [" ".join(s.split()) for s in head.split(",")],
                                  {name.strip(): value.strip() for name, _, value in declarations if value.strip()}))
                start = index + 1
    return rules


RULES = _rules(STYLESHEET.read_text(encoding="utf-8"))


def style(selector: str, context: str = "") -> dict[str, str]:
    """The declarations the stylesheet gives ``selector`` (one selector of a rule) inside ``context``."""
    merged = {}
    for at, selectors, declarations in RULES:
        if at == context and selector in selectors:
            merged.update(declarations)
    return merged


THEMES = {"light": style(":root"), "dark": style(':root[data-theme="dark"]')}


# ---------------------------------------------------------------- colours as WCAG measures them
def _colour(value: str, tokens: dict[str, str], tint: str = "") -> tuple[float, ...]:
    """An sRGB colour (0..1 channels) from a hex value, var(--token) or color-mix(in srgb, A p%, B)."""
    value = value.strip()
    if value == "var(--c)":
        value = tint
    if variable := re.fullmatch(r"var\((--[\w-]+)\)", value):
        return _colour(tokens[variable.group(1)], tokens, tint)
    if mix := re.fullmatch(r"color-mix\(in srgb, (.+) (\d+)%, (.+)\)", value):
        first, second = _colour(mix.group(1), tokens, tint), _colour(mix.group(3), tokens, tint)
        share = int(mix.group(2)) / 100
        return tuple(a * share + b * (1 - share) for a, b in zip(first, second))
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _luminance(colour: tuple[float, ...]) -> float:
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in colour)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


# ---------------------------------------------------------------- contrast
@pytest.mark.parametrize("theme", THEMES)
def test_text_reads_at_4_5_to_1_on_every_surface_in_both_themes(theme):
    """Regression: --ink-3 (task codes, due dates, column counts, labels, timestamps) gave 2.86-4.26:1; and in the
    light theme amber, green and red text dropped below 4.5:1 on the lanes and on their own tints."""
    tokens = THEMES[theme]
    surfaces = ("--bg", "--rail", "--lane", "--hover")
    for text in ("--ink", "--ink-2", "--ink-3", "--danger", "--warn", "--ok"):
        for surface in surfaces:
            ratio = contrast(_colour(tokens[text], tokens), _colour(tokens[surface], tokens))
            assert ratio >= 4.5, (theme, text, surface, round(ratio, 2))
    for surface in surfaces[:3]:  # links and mentions sit on pages, cards and lanes
        assert contrast(_colour(tokens["--accent"], tokens), _colour(tokens[surface], tokens)) >= 4.5, (theme, surface)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("selector", [".tag", ".tag.warn", ".tag.danger", ".tag.ok", ".tag.accent", ".btn.primary",
                                      ".toast", ".toast.error", ".prio.urgent", ".avatar.more", ".sb-link .count",
                                      ".badge-dot"])
def test_text_on_its_own_background_reads_at_4_5_to_1(theme, selector):
    """Regression: a dark-theme error toast was white on light salmon (2.7:1); the light theme's state tags
    were below 4.5:1 too. Each of these rules sets both its text colour and its background."""
    tokens, rule = THEMES[theme], style(selector)
    ratio = contrast(_colour(rule["color"], tokens), _colour(rule["background"], tokens))
    assert ratio >= 4.5, (theme, selector, round(ratio, 2))


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("selector, colours", [(".label-pill", LABEL_COLORS), (".pcard-band", PROJECT_COLORS),
                                               (".project-badge", PROJECT_COLORS)])
def test_text_in_a_label_or_project_colour_reads_on_its_tint(theme, selector, colours):
    """Regression: label pills (Bug 4.21, Feature 4.15, Design 4.00 in the dark theme), the project key on Home
    and the project badge (about 3.1:1) were drawn in the raw colour on a tint of it."""
    tokens, rule = THEMES[theme], style(selector)
    for tint in colours:
        ratio = contrast(_colour(rule["color"], tokens, tint), _colour(rule["background"], tokens, tint))
        assert ratio >= 4.5, (theme, selector, tint, round(ratio, 2))


def test_the_system_dark_theme_uses_the_dark_theme_colours():
    """Without a choice of their own, users whose system is dark get the same (checked) colours."""
    system = style(':root:not([data-theme="light"])', "@media (prefers-color-scheme: dark)")
    assert system == THEMES["dark"]


def test_avatar_initials_read_on_every_avatar_colour(app):
    """White initials on the green and amber avatars gave 4.28:1 and 3.73:1. The initials now take white or
    black, whichever contrasts more, which reaches 4.5:1 on any colour, stored ones of older versions included."""
    on_color = app.jinja_env.filters["on_color"]
    greys = [f"#{level:02x}{level:02x}{level:02x}" for level in range(0, 256, 5)]
    for background in [*AVATAR_COLORS, *greys, "#2f8a5b", "#b07a10"]:
        text = on_color(background)
        assert contrast(_colour(text, {}), _colour(background, {})) >= 4.5, (background, text)


def test_avatars_on_pages_use_their_readable_initials(logged_in, team):
    page = logged_in.get(f"/projects/{team['project'].id}/settings").get_data(as_text=True)
    avatars = {name: (background, text) for background, text, name
               in re.findall(r'style="background: (#\w+); color: (#\w+)" title="([^"]+)"', page)}
    assert avatars["Olivia Owner"] == ("#3567c9", "#ffffff")
    assert avatars["Adam Admin"] == ("#2f8a5b", "#000000") and avatars["Mia Member"] == ("#b07a10", "#000000")


# ---------------------------------------------------------------- chips
def test_chip_styles_reach_only_the_chip_not_the_avatar_inside_it():
    """Regression: ".chip-toggle span" also matched the avatar inside an assignee chip, which then got grey,
    off-centre initials (1.2-2.3:1)."""
    selectors = [selector for _, selectors, _ in RULES for selector in selectors if ".chip-toggle" in selector]
    assert ".chip-toggle > span" in selectors
    assert not [s for s in selectors if re.search(r"\.chip-toggle(?:\s+[^\s>+~]+)*\s+span\b", s)]


# ---------------------------------------------------------------- filters
def test_filters_have_an_apply_button_for_the_keyboard_and_without_javascript(logged_in, project):
    """Regression: the filters applied themselves on every change, which arrow keys fire, and had no button
    (Activity's was inside <noscript>). Picks with the mouse still apply at once; the keyboard applies with
    Enter or the Apply button."""
    board = logged_in.get(f"/projects/{project.id}").get_data(as_text=True)
    filterbar = re.search(r'<form class="filterbar".*?</form>', board, re.S).group(0)
    assert '<button class="btn sm" type="submit">Apply</button>' in filterbar
    activity = logged_in.get(f"/projects/{project.id}/activity").get_data(as_text=True)
    assert '<button class="btn sm" type="submit">Apply</button>' in activity and "<noscript>" not in activity


# ---------------------------------------------------------------- task panel
def test_the_task_panel_is_a_focusable_dialog_that_closes_back_to_its_card(logged_in, project, owner):
    """Regression: nothing moved focus into the panel (38 Tab presses to reach it), its backdrop was an
    invisible tab stop, and closing it left focus at the top of the page."""
    task = task_service.create_task(owner, project, "Opened")
    page = logged_in.get(f"/projects/{project.id}?task={task.id}&priority=medium").get_data(as_text=True)
    assert re.search(r'<a class="drawer-backdrop" href="[^"]+" tabindex="-1" aria-hidden="true" data-close-drawer>',
                     page)
    assert ('<div class="drawer" role="dialog" aria-modal="true" aria-labelledby="task-title" tabindex="-1" '
            "data-drawer>") in page
    closing = re.findall(r'href="([^"]+)"[^>]*data-close-drawer', page)
    assert closing == [f"/projects/{project.id}?priority=medium#task-{task.id}"] * 2
    assert f'id="task-{task.id}"' in page


def test_every_deletion_in_the_task_panel_asks_first(logged_in, project, owner):
    """Regression: deleting a checklist item had no confirmation, unlike every other deletion."""
    task = task_service.create_task(owner, project, "Careful")
    task_service.add_subtask(owner, task, "Step")
    task_service.add_comment(owner, task, "Note")
    page = logged_in.get(f"/projects/{project.id}?task={task.id}").get_data(as_text=True)
    deletions = re.findall(r'<form[^>]*action="[^"]*/delete"[^>]*>', page)
    assert len(deletions) == 3 and all("data-confirm=" in form for form in deletions)
    assert 'data-confirm="Delete the checklist item “Step”?"' in page and 'aria-label="Delete Step"' in page


# ---------------------------------------------------------------- phone navigation
def test_the_closed_phone_navigation_is_out_of_the_tab_order():
    """Regression: below 900 px the closed drawer was only moved off screen, so its 9 links were invisible tab
    stops. Hidden, it leaves the tab order; it stays visible while it slides out."""
    assert style(".sidebar", PHONE)["visibility"] == "hidden"
    assert style(".shell.nav-open .sidebar", PHONE)["visibility"] == "visible"


def test_the_phone_navigation_button_says_whether_the_drawer_is_open(logged_in, project):
    page = logged_in.get("/home").get_data(as_text=True)
    assert 'data-nav-open aria-label="Open navigation" aria-controls="sidebar" aria-expanded="false"' in page
    assert 'data-nav-close aria-label="Close navigation"' in page


# ---------------------------------------------------------------- long words, row actions
USER_TEXT = (".project-title h1", ".page-head h1", ".task-title", ".task-row .sub", ".timeline .what", ".comment-body",
             ".checklist li > span", ".chips", ".toast", ".column-head h2")


def test_long_words_wrap_without_letting_ordinary_words_split():
    """Regression: a URL in a task title made Home, Activity and the Inbox 73-126 px wider than a 360 px phone. Its
    first fix, overflow-wrap: anywhere on the whole page, let every flex item and table column shrink below its
    words: on phones the Settings sections read "Gener|al", "Membe|rs", and the administration table broke names
    and e-mail addresses mid-word up to 1024 px. Now the page breaks a word only when it is longer than its line,
    and only the containers of user text may shrink around such a word (tests/test_browser.py measures both)."""
    assert style("body")["overflow-wrap"] == "break-word"
    for container in USER_TEXT:
        assert style(container)["overflow-wrap"] == "anywhere", container
    for token in (".task-code", ".column-count", ".task-meta .meta", ".mono"):  # codes, counts and dates stay whole
        assert style(token)["white-space"] == "nowrap", token
    assert style(".settings-nav a")["white-space"] == "nowrap" and style(".settings-nav a")["flex"] == "none"


def test_row_actions_hide_only_where_a_mouse_can_hover_and_show_on_keyboard_focus():
    """Regression: "Delete comment" stayed invisible (opacity 0) when focused with the keyboard, and on touch
    screens, which cannot hover, it was never visible."""
    assert "opacity" not in style(".hover-actions")
    assert style(".hover-actions", MOUSE)["opacity"] == "0"
    for reveal in (".comment:hover .hover-actions", ".comment:focus-within .hover-actions",
                   "li:hover .hover-actions", "li:focus-within .hover-actions"):
        assert style(reveal, MOUSE)["opacity"] == "1", reveal


# ---------------------------------------------------------------- names and headings
def test_link_names_contain_their_visible_text(logged_in, owner):
    """A speech-input user says what they see: "Inbox 3" must be part of the link's name, which an aria-label
    of "Inbox (3 unread)" was not (WCAG 2.5.3)."""
    page = logged_in.get("/home").get_data(as_text=True)
    assert 'aria-label="Inbox' not in page and 'aria-label="Account menu"' not in page
    assert '<span class="sr-only">Account menu</span>' in page


def test_a_skip_link_leads_past_the_navigation_to_the_content(logged_in, project):
    """Keyboard users tabbed through the whole sidebar (9 stops plus one per project) on every page before
    reaching its content (WCAG 2.4.1). The skip link is the first control, shown when it has the focus."""
    for path in ("/home", f"/projects/{project.id}", f"/projects/{project.id}/settings"):
        body = logged_in.get(path).get_data(as_text=True).split("<body", 1)[1]
        first_control = re.search(r"<(a|button|input|select|textarea)\b[^>]*>", body).group(0)
        assert first_control == '<a class="skip-link" href="#main" data-skip-link>', path
        assert '<main id="main" tabindex="-1">' in body
    assert style(".skip-link")["transform"] == "translateY(-160%)" and style(".skip-link:focus")["transform"] == "none"
    assert "skip-link" not in logged_in.application.test_client().get("/login").get_data(as_text=True)


def test_the_board_s_scrolling_lanes_are_a_named_region_the_keyboard_reaches(logged_in, project):
    """axe (scrollable-region-focusable): with no card or control in it, as in an archived or empty project, the
    keyboard could not scroll the lanes on a phone."""
    page = logged_in.get(f"/projects/{project.id}").get_data(as_text=True)
    assert '<div class="board-wrap" data-board-scroll tabindex="0" role="region" aria-label="Board columns">' in page


@pytest.mark.parametrize("theme", THEMES)
def test_unread_notifications_are_marked_in_both_themes(logged_in, team, theme):
    """Unread rows differed from read ones only by a tint of 1.08:1 (light) and 1.03:1 (dark). They now have a
    bar in the accent colour (WCAG 1.4.11 asks 3:1 of such a cue), a bold message and, for screen readers, a word."""
    tokens, row = THEMES[theme], style(".timeline li.unread")
    bar = re.fullmatch(r"inset 3px 0 0 (var\(--[\w-]+\))", row["box-shadow"]).group(1)
    assert contrast(_colour(bar, tokens), _colour(row["background"], tokens)) >= 3
    assert style(".timeline li.unread .what")["font-weight"] == "600"
    task_service.create_task(team["owner"], team["project"], "For Olivia", assignee_ids=[team["owner"].id])
    task_service.create_task(team["admin"], team["project"], "From Adam", assignee_ids=[team["owner"].id])
    page = logged_in.get("/notifications").get_data(as_text=True)
    assert page.count('<li class="unread">') == 1 and page.count('<span class="sr-only">Unread: </span>') == 1


def test_small_selects_keep_room_for_their_arrow():
    """".input.sm, .select.sm { padding: 5px 10px }" outranked ".select { padding-right: 32px }", so the arrow of
    every small select ("Any label", "All activity", the role selects) sat on or under its text."""
    assert style(".select.sm")["padding-right"] == "30px" and style(".select.sm")["background-position"] == (
        "right 9px center")
    small = [rule for rule in RULES if ".select.sm" in rule[1]]
    assert "padding-right" in small[-1][2]  # after the shorthand, so it wins


def test_fields_that_cannot_be_changed_look_read_only(browser, team):
    """A viewer's task panel (and an archived project) showed its disabled fields like editable ones, the
    description with its "Add details…" placeholder and the selects with their arrow."""
    disabled = style(".input:disabled")
    assert (disabled["background-color"], disabled["color"], disabled["cursor"], disabled["opacity"]) == (
        "var(--rail)", "var(--ink-2)", "default", "1")
    assert style(".select:disabled")["background-image"] == "none"
    task = task_service.create_task(team["owner"], team["project"], "Read me")
    viewer, member = browser(), browser()
    login(viewer, team["viewer"].email)
    login(member, team["member"].email)
    panel = f"/projects/{team['project'].id}?task={task.id}"
    assert "Add details, links or acceptance criteria" not in viewer.get(panel).get_data(as_text=True)
    assert "Add details, links or acceptance criteria" in member.get(panel).get_data(as_text=True)


@pytest.mark.parametrize("path", ["/home", "/my-tasks?done=1", "/notifications", "/search"])
def test_headings_go_down_one_level_at_a_time(logged_in, project, path):
    """The empty states of My tasks ("You're all clear"), the Inbox ("Inbox zero") and Search ("Start typing")
    went from the page's h1 straight to an h3 (axe: heading-order)."""
    page = logged_in.get(path).get_data(as_text=True)
    levels = [int(level) for level in re.findall(r"<h([1-6])[\s>]", page.split('<main id="main"', 1)[1])]
    assert levels[0] == 1 and all(later - earlier <= 1 for earlier, later in zip(levels, levels[1:])), levels
