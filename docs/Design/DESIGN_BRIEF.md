# Lanes: Front-End Design Specification

This document describes **what the interface of Lanes contains**: the product, its users, every screen, the
components on each screen, every state, and the rules the design follows. It matches the application as built
(release 2.0) and is the reference for anyone who redraws the screens, for example as mockups in Figma. The visual
values (colours, type, radii) are listed in section 9 and defined in `src/static/css/app.css`.

---

## 1. Product in one paragraph

**Lanes** is a web app where small project teams (2–10 people, such as student project groups) manage work on a
shared **Kanban board**. A user creates a project, adds teammates with a role, and organises tasks into **stages**
(columns). Stages start as *To Do → In Progress → Done*, and admins can add, rename, reorder and delete them. Each
stage can have a **WIP limit** (the most tasks allowed at once). Tasks have a code (e.g. `WEB-12`), title,
description, priority, story-point estimate, due date, labels, assignees, a checklist and comments with @mentions.
Every change is written to an **activity log**, and the people concerned get **in-app notifications**, which each
user can switch off by kind.

**Audience:** university students and small teams, on a laptop or a phone. Desktop is the primary target, and every
page works down to 360 px wide.

---

## 2. Hard constraints

1. **No sample data in the shipped interface.** Every list has a designed **empty state** that explains how to add
   the first item. Demo content exists only when it is loaded on purpose (`flask --app wsgi load-sample-data`).
2. **Server-rendered MVC application** (Flask and Jinja templates). Every action also works as a plain HTML form;
   JavaScript only enhances (drag-and-drop, the task panel, menus, the theme switch). Nothing needs a client-side
   framework.
3. **Light and dark themes**, both built from the same colour tokens (section 9). Light is the default.
4. **Accessibility:** WCAG 2.1 AA contrast in both themes, a visible keyboard focus everywhere, a text label (visible,
   `aria-label` or tooltip) on every icon button. Drag-and-drop has non-drag alternatives: the *Stage* field and the
   *Top / Up / Down / Bottom* buttons in the task panel.
5. **Responsive:** 360 px to 1600 px. No page scrolls sideways; only the board scrolls horizontally, inside its own
   area.
6. **A distinct look:** no purple-to-blue gradients, no glass effects, no emoji as icons, no centred hero with three
   feature cards, no identical rounded shadowed boxes everywhere.
7. **State colours carry meaning only:** red = overdue, over the WIP limit or destructive; amber = due soon or a stage
   at its WIP limit; green = done. The brand accent (teal) is a different hue from all three.

---

## 3. Users and roles (permissions change the interface)

| Role | Scope | Can |
|---|---|---|
| Guest | not signed in | Landing, Sign in, Create account |
| Viewer | per project | See the board, activity and insights; export CSV. **Read-only interface**: no add, drag or edit controls, and a "Viewer · read-only" pill |
| Member | per project | Viewer plus create, edit, estimate, duplicate, move, assign, archive and comment on tasks; edit and delete their own comments; delete tasks they created |
| Admin | per project | Member plus manage stages, WIP limits, labels, members and project settings; delete any task or comment |
| Owner | per project | Admin plus delete the project (cannot be removed or demoted) |
| System administrator | whole installation | The first registered account. Sees **Administration** in the account menu |

Every project screen exists in **two variants**: editable (Member and above) and read-only (Viewer, or any role in an
archived project).

---

## 4. Information architecture

```text
Public (no sidebar)
├── Landing              /
├── Sign in              /login
└── Create account       /register

App shell (left sidebar + content)
├── Home                 /home
├── My tasks             /my-tasks
├── Inbox                /notifications
├── Search               /search
├── New project          /projects/new
├── Project              /projects/<id>
│   ├── Board            (default tab; the task panel opens over it: ?task=<id>)
│   ├── New task         /projects/<id>/tasks/new
│   ├── Activity         /projects/<id>/activity
│   ├── Insights         /projects/<id>/insights   (+ Export CSV)
│   └── Settings         /projects/<id>/settings   (General · Members · Stages · Labels · Danger zone)
├── Profile              /profile   (profile · notifications · password)
├── Administration       /admin     (system administrators only)
└── Error pages          400 · 403 · 404 · 405 · 500
```

---

## 5. App shell (all signed-in pages)

**Left sidebar (248 px, fixed, full height)**
- Top: logo mark and the word "Lanes".
- Main navigation (icon and label, active state): Home · My tasks · Inbox (**unread count badge**, "99+" above 99) ·
  Search.
- Section "Projects" with a **+** button (New project), then the user's projects as rows: colour swatch, name
  (truncated), key in monospace (e.g. `WEB`). The current project is highlighted. Empty: "Projects you create or join
  appear here."
- Bottom: account button (avatar with initials, name, e-mail) that opens a menu: Profile · Administration (system
  administrators only) · Sign out. Next to it the theme switch (sun or moon).

**Below 900 px:** the sidebar becomes a slide-in drawer, hidden from the keyboard while closed. A top bar shows the
menu button, the logo and the Inbox icon with its badge.

**Skip link:** the first Tab stop on every signed-in page is "Skip to content".

**Feedback:** toast messages bottom right (success neutral, error red) with a dismiss button; success messages hide
after 5 s, errors after 8 s.

---

## 6. Screens

### 6.1 Landing (public)
- Left-aligned split layout. Left: the word mark and theme switch; headline; one-paragraph description; buttons
  **Create an account** (primary) and **Sign in**; three short product facts (Stages, WIP limit, Activity).
- Right: an **abstract drawing of a board** (lanes, card shapes, a dragged card, a WIP meter) with **no text and no
  fake tasks**. Hidden below 900 px.

### 6.2 Sign in and Create account (public)
- The same split layout: form on the left, drawing on the right.
- Sign in: e-mail, password, "Keep me signed in for 14 days", **Sign in**, link "Create one".
- Create account: full name, e-mail, password and its repetition (side by side on desktop), hint "8+ characters with
  a letter and a number", **Create account**.
- States: field errors; the generic "Incorrect email or password."; **locked**: "Too many failed attempts. Try again
  in N minute(s)."; deactivated account.

### 6.3 Home
- Header: date (small capitals), "Hello, {first name}" and **New project**.
- **Summary strip** (four numbers in monospace): open tasks assigned to me · overdue (red when above 0) · due in the
  next 2 days (amber when above 0) · active projects.
- **Project cards**: a coloured band with the project key and "% done"; body with name, two-line description,
  progress bar, "N open", overdue pill and up to four member avatars. The whole card is a link.
- **Right column:** "To do" (my overdue and due-soon tasks as rows, link to My tasks) and "Recent activity" (avatar,
  "Name did X", project, time ago).
- A collapsed list "N archived projects" with **Restore** for admins and *Read-only* for everyone else.
- **Empty state (no projects):** "Start your first project" with three numbered steps and **Create project**; the
  summary strip is hidden.

### 6.4 Project header (all project tabs)
- Breadcrumb: Projects / `KEY`.
- Project badge (key letters on a tint of the project colour) and project name, plus an "Archived · read-only" pill
  when archived.
- Tabs: **Board · Activity · Insights · Settings** (icon and label, active underline in the accent).

### 6.5 Board (the most important screen)
- **Filter bar:** text ("Filter by text or code"), Assignee (Anyone / Me / Unassigned / each member), Label,
  Priority, Due (Overdue / Due soon / Due in 7 days / No due date), an "Archived" checkbox, **Sort** (Manual order /
  Priority / Due date / Recently updated), **Apply**, **Clear** when a filter or order is active, and the user's
  **role pill** on the right ("Member", or "Viewer · read-only"). A choice made with the mouse applies at once;
  browsing a list with the arrow keys does not.
- **Sorted board:** in any order but Manual, cards cannot be dragged; members see the note "Sorted by priority —
  switch to Manual order to drag cards."
- **Columns** (one per stage, 300 px, horizontal scroll), each with:
  - Header: a done check when it is the done stage · stage name · story points of its active tasks ("13 pts", only
    above 0) · count, or `count/limit`, in monospace.
  - **WIP meter** under the header when a limit exists: one segment per allowed task, filled segments = tasks. Normal
    = accent, at the limit = amber, over = red. Above 12 slots a thin bar replaces the segments.
  - Cards (see 7.1).
  - Footer: "+ Add task" opens a small inline form (title, priority, **Add**) with the link **Add with assignees,
    labels and more…** to the New task page. A column at its limit shows a WIP note instead. Hidden for viewers and
    in archived projects.
- After the last column: a dashed "+ Add stage" tile (admins only) linking to *Settings › Stages*.
- **Drag-and-drop states:** the dragged card (faded), a drop placeholder line (accent), the target column outlined in
  the accent; a **blocked column** at its WIP limit (red outline, drop refused). When the server refuses a move the
  card goes back and an error toast appears.
- An empty column shows only its footer (no fake cards).

### 6.6 Task panel (drawer over the board, 580 px wide on the right; full width on phones)
- Header: task code (monospace), stage pill (green when done), "Archived" pill, "Created by X · time ago", close
  (Esc).
- Large editable **title**.
- Properties (label left, control right): Stage (list showing `count/limit`, full stages disabled) · **Position**
  (Top, Up, Down, Bottom; in a sorted board a note instead) · Priority · **Estimate** (No estimate, 1, 2, 3, 5, 8, 13,
  21 points) · Due date (with an Overdue or Due soon pill) · Assignees (toggle chips with avatar and first name) ·
  Labels (toggle chips with a colour dot).
- Description and **Save changes** (hint "Ctrl + Enter").
- **Checklist:** progress `2/3` with a bar; items with a checkbox, struck through when done, delete with
  confirmation; "Add an item" input.
- **Comments:** author, time and "edited" (edit time on hover); text with **@mentions highlighted**; on one's own
  comments **Edit** (pencil), which puts a text box with **Save** and **Cancel** in the comment's place; **Delete**
  for the author and admins. Below: "Write a comment. Use @name to mention a teammate." and **Comment**.
- Footer: **Archive / Restore** · **Duplicate** (disabled, with a note, when the stage is at its WIP limit) ·
  **Delete** (danger, confirmation). Viewers see every field disabled and no action buttons.
- Unsaved input in one part of the panel is never lost silently: another action or closing the panel asks first.

### 6.7 New task (full form)
Stage, title, priority, estimate, due date, assignees, labels and description on one page; **Create task** returns to
the board with the new task's panel open and the board's filters kept. A refused form keeps what was typed.

### 6.8 Activity tab
- Filters: type (All activity, or Tasks, Comments, Stages, Members, Labels, Project) and person (Everyone, the
  members, and *Former members* who have left), with **Apply**; the count "N events".
- Timeline rows: avatar · "**Name** moved WEB-6 from To Do to In Progress" · category and exact time · relative time.
- Pagination (30 per page: Newer / Page x of y / Older). Empty: "No activity matches."

### 6.9 Insights tab
- **Export CSV** button.
- Stat tiles (monospace numbers): Total tasks · Completed · Overdue (red) · Unassigned open; then Total story points ·
  Completed points · Remaining points.
- Tasks per stage (horizontal bars; the done stage green, over the limit red, with `count/limit`).
- Completion ring (% done) with done, open and overdue counts.
- Completed per week (last 6 weeks), open tasks by priority, activity per day (last 14 days), workload per member.
- An empty project shows every tile and chart at zero.

### 6.10 Settings tab (sections with an in-page navigation on the left; horizontal tabs below 900 px)
- **General:** name, key, description, colour swatches (8), **Save** (disabled for non-admins).
- **Members:** rows (avatar, name, e-mail, "(you)"); role list with **Save** and remove (×) for those the user may
  manage; "Owner" pill; **Leave** on one's own row (not for the owner). Footer: e-mail, role and **Add member**, then a
  one-line explanation of the roles.
- **Stages:** rows from left to right: move left and right buttons, name, WIP number, "Done stage" checkbox,
  **Save**; delete with a "Move N → stage" list when the stage has tasks. Footer: new stage name, WIP and **Add
  stage**.
- **Labels:** label pills with delete; footer: name, colour swatches, **Add label**.
- **Danger zone** (red-tinted border): Archive or Restore the project; Delete the project (owner only, typing the
  project name to confirm).
- A refused form shows its message, keeps what was typed and puts the focus on it.

### 6.11 New project
Form card: name, key (optional, capitals, hint "Prefix for task codes, e.g. WEB-12"), description, colour swatches;
**Cancel** and **Create project**.

### 6.12 My tasks
Header and a "Show completed" toggle. Sections with count pills: **Overdue** (red) · **Due soon** (amber) ·
**Upcoming** · **No due date** · **Completed** (green, on request). Each row: priority glyph, title, code, project
(colour dot), stage, labels, due date, avatars. Empty: "You're all clear".

### 6.13 Inbox (notifications)
Tabs All / Unread and **Mark all read**. Rows: actor avatar (a clock icon for reminders), message linking to the task
or project, kind · project · time ago, a per-row "mark read". Unread rows have a coloured bar at their start and a
bold message. Kinds: added to a project, assigned, mentioned, commented, due soon or overdue. Empty: "Inbox zero".

### 6.14 Search
Text input with Assignee (Anyone / Assigned to me / Unassigned), Priority and Due filters and **Search**. Results as
task rows with a count, newest change first. Empty and "no results" states.

### 6.15 Profile
Large avatar, name and e-mail (and "Administrator"). Three cards: **Profile** (full name, avatar colour swatches,
**Save profile**); **Notifications** (five checkboxes, one per kind, all ticked by default, **Save notifications**;
"Project activity logs are not affected."); **Password** (current, new and confirmation, **Change password**).

### 6.16 Administration (system administrators)
Stat tiles: users, active users, projects, tasks. A searchable table: user (avatar, name, e-mail, Admin pill),
projects, joined, last sign-in, status pill (Active / Deactivated) and actions (**Make admin / Revoke admin**,
**Deactivate / Reactivate**). The administrator's own row shows "You" instead of actions.

### 6.17 Error pages
A small label "Error 404", a heading, a one-sentence explanation and **Back to Lanes**. Signed-in users keep the
sidebar.

---

## 7. Components

1. **Task card:** top row with the code (monospace, muted) and the priority glyph (one to three bars; Urgent a red
   square with "!"); title (struck through when done); labels; meta row with the due-date chip (red overdue, amber
   soon, green done), estimate ("5 pts"), checklist `2/3`, comment count and stacked avatars (at most 3, then "+N").
   Variants: default, hover, dragging, done, archived (dashed), read-only.
2. **Column** with header, story points, WIP meter (normal, full, over), body, add-task footer, drag-over and blocked
   states.
3. **Buttons:** primary, secondary, ghost, danger, small, icon-only, disabled.
4. **Inputs:** text, textarea, select, date, number, checkbox, colour swatch radio, toggle chips (avatar and label, dot
   and label); focus and error states.
5. **Pills:** neutral, accent, warn, danger, ok.
6. **Label pill:** tinted background in the label colour with a dot.
7. **Avatar:** initials on the user's colour, in white or black, whichever contrasts more; sizes 20, 22, 28 and
   48 px; stacked group.
8. **Progress bar**, **completion ring**, **bar chart row**, **column chart**, **stat tile**.
9. **Task row** (My tasks, Search and the Home to-do list).
10. **Timeline row** (activity and notifications).
11. **Sidebar items** (navigation link, project row, count badge), **account menu**, **phone drawer**.
12. **Toast**, **confirmation** of destructive actions, **empty state**, **first-steps panel**, **board note**.
13. **Drawer** (task panel) with header, sections, comment edit form and footer.

---

## 8. Content and wording

- Plain, active voice. Buttons say exactly what happens ("Add member", "Create project", "Mark all read",
  "Save notifications").
- Errors say what went wrong and how to fix it: "“In Progress” has reached its WIP limit of 5. Finish or move a task
  first, or raise the limit."
- Task codes, counts, story points, dates and percentages use the monospace face so that columns line up.
- Dates: "Oct 14", with the year only when it is not the current one; relative times "just now", "5m ago", "2h ago",
  "3d ago".

---

## 9. Design tokens

Defined once for the light theme and once for the dark theme in `src/static/css/app.css`.

| Token | Purpose | Light | Dark |
|---|---|---|---|
| `--bg` | main content background | `#ffffff` | `#111617` |
| `--rail` | sidebar, card footers | `#f5f7f7` | `#0d1213` |
| `--lane` | board columns, subtle fills, empty bars | `#f0f3f3` | `#172021` |
| `--hover` | hover background | `#e9eeee` | `#1e2829` |
| `--line`, `--line-strong` | borders, dividers, inactive meter segments | `#e2e7e7`, `#cbd4d4` | `#243031`, `#344344` |
| `--ink`, `--ink-2`, `--ink-3` | text: primary, secondary, muted | `#142022`, `#4f6163`, `#5f6e6f` | `#e4eded`, `#9aabac`, `#8a9b9c` |
| `--accent`, `--accent-strong`, `--accent-soft`, `--on-accent` | primary buttons, focus, active tab, WIP meter, progress | `#0f7a80`, `#0a6166`, `#e1f0f0`, `#ffffff` | `#45bec4`, `#70d2d7`, `#133033`, `#052023` |
| `--danger`, `--danger-soft`, `--on-danger` | overdue, over the WIP limit, destructive | `#b83e2a`, `#fbebe7`, `#ffffff` | `#ee7d68`, `#371c17`, `#1f0b07` |
| `--warn`, `--warn-soft` | due soon, stage at its WIP limit | `#935d08`, `#fbf1de` | `#e0ab50`, `#31260f` |
| `--ok`, `--ok-soft` | done | `#1f7649`, `#e3f2e9` | `#5bc48a`, `#122f1e` |
| `--overlay` | drawer backdrop | `rgba(12, 24, 26, 0.34)` | `rgba(0, 0, 0, 0.55)` |
| `--shadow-1/2/3` | rest, hover, floating (menus, drawer, dragged card) | soft teal-grey shadows | darker shadows |
| `--font-display`, `--font-ui`, `--font-mono` | titles · interface · codes and numbers | Bricolage Grotesque · Figtree · JetBrains Mono | same |
| `--r-sm`, `--r`, `--r-lg` | radii of controls, cards, panels | 6, 8, 12 px | same |

**Palette** for project, label and avatar colours (eight colours, text in white or black, whichever contrasts
more): `#0f7a80`, `#3567c9`, `#2f8a5b`, `#b07a10`, `#c0462f`, `#9b4a8e`, `#5b6870`, `#6a55c2`.

Spacing follows a 4 px grid. Type sizes: 12 / 13 / 14 (body) / 16 / 22–24 (page titles) / 30 and more (public page
headlines).

---

## 10. Breakpoints

- **Above 1080 px:** Home shows two columns (projects and the right column).
- **900–1080 px:** a single content column; the sidebar stays visible.
- **Below 900 px:** the sidebar becomes a drawer with a top bar; the drawing on the public pages is hidden; the
  Settings navigation becomes horizontal tabs; stat tiles two per row.
- **Below 640 px:** forms in one column; board columns 84 % of the screen width; the task panel full width; task rows
  without their priority column.

---

## 11. Screens to draw for mockups

1. Light and dark versions of: Landing, Sign in, Home (with data **and** empty), Board (editable, read-only, sorted,
   dragging and blocked states), Task panel (with a comment being edited), New task, Insights, Settings, My tasks,
   Inbox, Profile, Administration, 404.
2. Phone versions (375 px) of: Home, Board, Task panel, the sidebar drawer.
3. A component sheet (section 7) and the token table (section 9).
