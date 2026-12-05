# Lanes: User Manual and FAQ

This manual is for the people who use Lanes in a browser. How to install and start the application is described in
the [README](../../README.md) and in the [deployment guide](../../deployment/DEPLOYMENT.md).

## Getting started

1. **Create an account.** Open the site and choose **Create an account** (or **Create one** on the sign-in page).
   Enter your full name, your e-mail address and a password of at least 8 characters with a letter and a number,
   typed twice. The first account of a new installation is the system administrator.
2. **Create a project.** On Home choose **New project** (or the **+** next to *Projects* in the sidebar). Give it a
   name and, if you like, a short key such as `WEB`, which starts every task code (`WEB-12`). Without a key, Lanes
   takes the initials of the name. You become the project's **Owner**, and the board starts with the stages *To Do*,
   *In Progress* (WIP limit 5) and *Done*, and the labels Bug, Feature and Design.
3. **Add your team.** In **Settings › Members** enter a teammate's e-mail address and choose a role. Teammates must
   have created their own account first.

## Roles

| Role | Can |
|------|-----|
| Viewer | See the board, the activity log and the insights; export the CSV file |
| Member | Everything a viewer can, plus create, edit, estimate, duplicate, move, assign, archive and comment on tasks; edit and delete their own comments; delete tasks they created |
| Admin | Everything a member can, plus manage stages, WIP limits, labels, members and the project settings; delete any task or comment |
| Owner | Everything an admin can, plus delete the project. Every project has exactly one owner, its creator |

Lanes only shows the buttons you may use, and the server checks every action again.

## Working on the board

| I want to… | Do this |
|------------|---------|
| Add a task | Choose **+ Add task** at the bottom of a column, type a title, pick a priority, **Add** |
| Add a task with all its details | Choose **+ Add task**, then **Add with assignees, labels and more…**: pick the stage, priority, estimate, due date, assignees, labels and description at once, then **Create task**. New assignees are notified |
| Open a task | Click its card. The task panel opens on the right; **Esc** closes it |
| Edit a task | Change the fields in the task panel, then **Save changes** (or **Ctrl+Enter**) |
| Estimate a task | In the task panel choose an **Estimate** of 1, 2, 3, 5, 8, 13 or 21 story points (or *No estimate*) and save. The card shows "5 pts", each column header the total of its active tasks, and Insights the total, completed and remaining points |
| Move a task | Drag the card to another place or column. Without a mouse (keyboard, phone) open the task: **Stage** moves it to another column, and the **Top**, **Up**, **Down** and **Bottom** buttons under it move it within its column |
| Sort the board | Choose an order under **Sort** in the filter bar: *Manual order* (the order cards were dragged into, the default), *Priority*, *Due date* or *Recently updated*. The order stays in the page address with the filters. Cards can be dragged only in manual order; **Clear** goes back to it |
| Assign people | In the task panel select the member chips under **Assignees**, then **Save changes** |
| Set a due date | Pick a date in the task panel. Cards turn amber when the task is due within 2 days and red when it is overdue |
| Keep a checklist | In the task panel type an item under **Checklist** and choose **Add**; tick items as you finish them. The **×** at the end of an item deletes it after you confirm |
| Duplicate a task | In the task panel choose **Duplicate**. The copy, "Copy of …", gets the next code, the same details, labels, assignees and checklist (unticked), but no comments; its panel opens next |
| Comment and mention someone | Write a comment and choose **Comment**. Write `@` and a member's first name, in any script and any case (`@José`, `@JOSÉ`, `@محمد`), or the part of their e-mail address before the `@`, and they get a notification |
| Correct my comment | Choose the pencil (**Edit**) on one of your own comments, change the text and choose **Save** (or **Ctrl+Enter**); **Cancel** or **Esc** keeps the comment as it was. The comment then shows "edited" |
| Save what I typed | Each part of the task panel has its own button: **Save changes** for the task's fields, **Comment**, **Add** for the checklist. If you use one of them, or close the panel, while another part holds something unsaved, Lanes asks before discarding it |
| Hide finished work | **Archive** the task. Tick **Archived** in the filter bar to see archived tasks; open one and choose **Restore** to bring it back |
| Filter the board | Use the filter bar: text or task code (e.g. `WEB-12`), assignee, label, priority, due date. A choice made with the mouse or by touch applies at once; with the keyboard, step through a list with the arrow keys and press **Enter** (or **Apply**). Press **/** to jump to the text filter. The filters stay while you work in the task panel |

## Customising the workflow (admins)

- **Settings › Members**: add a member by e-mail, change a role (pick it in the list, then **Save**) or remove
  someone with **×**. A removed member is unassigned from the project's tasks but keeps their comments. Admins manage
  members and viewers; only the owner can change or remove another admin. Every member except the owner can
  **Leave** the project.
- **Settings › Stages**: add a stage (it appears before the done stage), rename it, move it left or right with the
  arrows, set a **WIP** limit from 1 to 99 (empty means no limit) and choose which stage counts as **Done**. Deleting
  a stage that has tasks asks where to move them; the stage you pick needs room for them within its WIP limit.
- **Settings › Labels**: create coloured labels; deleting a label removes it from every task.
- **Settings › Danger zone**: archive the project or, as owner, delete it by typing its name. An archived project is
  read-only for everyone until an admin restores it; members can still view it, export it and leave it. Home lists
  archived projects under *archived projects*, with **Restore** for admins and *Read-only* for everyone else.

## Staying informed

- **Home**: your open, overdue and due-soon counts, your projects with their progress, the tasks that need
  attention and recent activity.
- **My tasks**: everything assigned to you across your projects, grouped into Overdue, Due soon, Upcoming and No due
  date; **Show completed** adds the finished ones.
- **Inbox** (in the sidebar, with the number of unread notifications): you are told when you are added to a project,
  assigned to a task or mentioned, when someone comments on a task assigned to you, and when a task assigned to you
  is due soon or overdue (one reminder per task, created when you open Home). You are never notified of your own
  actions. Unread notifications have a coloured bar and a bold message. Click one to open its task or project, and
  mark one or all as read.
- **Notification settings**: on your **Profile** page, under *Notifications*, untick the kinds you do not want to
  receive and choose **Save notifications**. The project activity logs still record everything.
- **Activity** tab: every change in the project, newest first, filtered by type and person. People who have left
  the project are listed under *Former members*, so their work can still be picked out.
- **Insights** tab: totals, story points, completion (100 % only when every task is done, 0 % only when none is),
  tasks per stage, open tasks by priority, workload, tasks completed per week and activity per day (days and weeks
  in UTC, like the times on the Activity tab). **Export CSV** downloads every task of the project for a spreadsheet.
- **Search**: finds tasks across all your projects by text or task code, assignee, priority and due date.

## FAQ

**I can't add my teammate.** They need a Lanes account first. Ask them to sign up with the e-mail address you type.

**Why can't I drop a card into a column?** The column has reached its WIP limit (its counter shows e.g. `5/5`, and
the column turns red while you drag over it). The limit counts every active task of the stage, also those a filter
hides. Finish or move a task out first, or ask an admin to raise the limit. For the same reason such a column has no
**Add task**, its tasks cannot be duplicated, and the task panel's **Stage** list greys it out.

**Why can't I drag cards at all?** Either the board is sorted (a note above the board says "Sorted by … — switch to
Manual order to drag cards"; choose *Manual order* under **Sort**), or you are a Viewer in this project, or the
project is archived.

**Why can't I see the "Add task" button?** You are a Viewer in this project, or the project is archived.

**Lanes asks "You have unsaved changes in this task. Discard them?"** You changed something in the task panel and
did not save it, then pressed another of the panel's buttons or closed it. Choose **Cancel** to go back and save
it, or **OK** to drop it.

**"WEB-3 was changed by someone else while you were editing."** A teammate saved the task, moved it to another stage,
or archived or restored it after you opened it. Your save was refused so that it does not undo their change. The
panel now shows the latest version and, above it, what you had entered (your description too, to copy): apply what
you still want and save. Any other refused save, for example because of a WIP limit, keeps what you typed in the
panel, ready to correct.

**Who is notified when I edit a comment?** Only members you mention in the new text who were not mentioned before.
Nobody else is notified again.

**I muted a kind of notification. Did I miss anything?** Notifications of that kind are not created for you while it
is muted, including due-date reminders. The project's Activity tab still lists every change. Tick the kind again on
your Profile page to receive new ones.

**In what order does Search list tasks?** Most recently changed first: an edit, a move to another column or place,
a checklist change or a comment counts as a change of that task.

**I typed my password wrong several times and now I'm locked out.** After 5 wrong passwords in a row (on the sign-in
form, or as the current password in **Profile**) the account is locked for 5 minutes.

**I stayed signed in on a shared computer.** Choose **Sign out** on any device, or change your password in
**Profile**: either one signs you out everywhere else too, including browsers where you ticked "Keep me signed in".
No sign-in lasts longer than 14 days.

**How do I switch to dark mode?** Choose the moon icon at the bottom of the sidebar (or at the top of the sign-in
page). Lanes remembers the choice on this device.

**What counts as "done"?** Tasks in the stage marked as the done stage. Moving a task there records its completion
date.

**Why do some cells in the exported CSV start with an apostrophe?** A title or name starting with `=`, `+`, `-` or
`@` would run as a formula in a spreadsheet, so the export puts an apostrophe in front of it to keep it plain text.
The file is UTF-8 and opens in Excel and Google Sheets with names such as *José* intact.

**Can I undo a delete?** No. Deleting a task, a comment or a project is permanent. Use **Archive** if you might need
the task or project again.

**Can I use Lanes on my phone?** Yes. The layout adapts down to 360 px wide. The menu button at the top left opens
the navigation (close it with **×**, by tapping beside it or with **Esc**). Scroll the board sideways and use the
**Stage** field and the **Top / Up / Down / Bottom** buttons in the task panel instead of dragging.

**I pressed Up but the board looks the same.** With a filter on, Up and Down move the task past the next card the
board shows, skipping the hidden ones. When no card is shown above (or below), the buttons on that side are off.

**Who is the system administrator?** The first account created on the installation. Administrators can deactivate
accounts and grant administrator rights under **Administration** in the account menu (your name at the bottom of
the sidebar). They cannot change their own account, and they have no extra rights inside projects they are not a
member of.

## Keyboard shortcuts

| Key | Action |
|-----|--------|
| `/` | Focus the filter or search box |
| `Esc` | Close the innermost open thing: the phone navigation, a menu, a comment's edit form (the comment stays as it was) or the task panel. In one of the panel's fields the first `Esc` only leaves the field and keeps what you typed; the next one closes the panel, asking first if something is unsaved |
| `Enter` on a card | Open the task; the panel takes the focus, and closing it brings you back to the card |
| Arrow keys, then `Enter` | Choose a filter, a sort order or a role without applying it on every step; `Enter` applies a filter or an order (a role needs **Save**) |
| `Ctrl+Enter` | Submit the form you are typing in (save the task, post a comment, save an edited comment) |
| `Tab`, then `Enter` on **Top**, **Up**, **Down** or **Bottom** | Reorder the open task within its column; after the page reloads, `Tab` continues at these buttons |
