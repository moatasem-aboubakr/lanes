# Evidence for the Final Report

Measurements and screenshots taken on 5 December 2026 with the final application code.

## Evidence files

- [nfr-results.md](nfr-results.md): results of the checks of NFR-01 to NFR-06, each with its method and date.
- [measure_nfr.py](measure_nfr.py): reproduces the NFR-01 response times and SQL statement counts and the NFR-04 board-order check (`python docs/Final/evidence/measure_nfr.py` from the repository root).

## Screenshots

Taken in Microsoft Edge from the running application, signed in as the demo user Laila Hassan (owner of *Website
Relaunch* and system administrator). The demo data (6 accounts, 3 projects of which one is archived, 39 tasks) was
created through the application's service layer, with its history spread over the five weeks before the capture.
Light theme at 1280×800 unless noted; lossless PNG files of 39 to 184 KB.

- [sign-in.png](../screenshots/sign-in.png): sign-in page.
- [home-dashboard.png](../screenshots/home-dashboard.png): Home with the workload summary, project cards with progress, the archived project, tasks due soon or overdue and recent activity (whole page, 1280×1525).
- [board-desktop.png](../screenshots/board-desktop.png): board of *Website Relaunch* with labels, story points, due dates, checklist and comment counts, assignees and WIP meters (*In Progress* 4/5, *Review* 3/3 at its limit).
- [board-sorted-by-priority.png](../screenshots/board-sorted-by-priority.png): the same board sorted by priority, with the note that cards are dragged only in manual order.
- [task-panel-details.png](../screenshots/task-panel-details.png): task panel of WEB-13 with stage, position buttons, priority, estimate, due date (due soon), assignees, labels and description.
- [task-panel-checklist-comments.png](../screenshots/task-panel-checklist-comments.png): the same panel scrolled to the checklist (3/4) and five comments, one with an @mention and one edited.
- [new-task.png](../screenshots/new-task.png): the full "New task" form, filled in (whole page, 1280×982).
- [project-settings.png](../screenshots/project-settings.png): project settings with general details, members and roles, stages with WIP limits and the done stage, labels and the danger zone (whole page, 1280×2242).
- [activity-log.png](../screenshots/activity-log.png): Activity tab with its filters and the latest changes, newest first.
- [insights.png](../screenshots/insights.png): Insights with totals, story points, tasks per stage, completion, tasks completed per week, open tasks by priority, activity per day and workload (whole page, 1280×1299).
- [my-tasks.png](../screenshots/my-tasks.png): My tasks grouped into overdue, due soon and upcoming, across projects.
- [search.png](../screenshots/search.png): search for "access" with results from two projects.
- [inbox-notifications.png](../screenshots/inbox-notifications.png): Inbox with unread (marked) and read notifications: comments, due-date reminders, a mention and an assignment.
- [profile-notification-preferences.png](../screenshots/profile-notification-preferences.png): Profile with name, avatar colour and notification preferences (comment notifications switched off).
- [administration.png](../screenshots/administration.png): Administration with the account counts and the user list, one account deactivated.
- [board-dark.png](../screenshots/board-dark.png): the board in the dark theme.
- [board-mobile.png](../screenshots/board-mobile.png): the board on a phone (390×844 viewport at 2× pixel density, 780×1688 px).
- [task-panel-mobile.png](../screenshots/task-panel-mobile.png): the task panel on a phone (390×844 viewport at 2× pixel density, 780×1688 px).
