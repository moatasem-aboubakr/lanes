"""Project analytics and CSV export (FR-21, FR-23)."""
import csv
import io
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

import repositories
from models import Priority, Project, Task, utcnow
from .formatting import short_date

# A spreadsheet runs a cell that starts with one of these as a formula, e.g. a task titled =HYPERLINK(...).
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
BYTE_ORDER_MARK = "\ufeff"  # tells Excel that the file is UTF-8, so it shows names such as "José" correctly


def _summary(tasks: list[Task]) -> dict:
    """The headline numbers for a project's unarchived ``tasks``.

    The completion percentage is 100 only when every task is done and 0 only when none is: it is rounded down
    (199 of 200 is 99 %), but at least 1 once a task is done (1 of 150 is 1 %).
    """
    total = len(tasks)
    done = sum(1 for t in tasks if t.is_done)
    return {
        "total": total, "done": done, "open": total - done,
        "overdue": sum(1 for t in tasks if t.due_status == "overdue"),
        "unassigned": sum(1 for t in tasks if not t.assignees and not t.is_done),
        "completion": max(done * 100 // total, 1) if done else 0,
    }


def project_summaries(projects: list[Project]) -> dict[int, dict]:
    """The headline numbers of each project (Home's project cards) by project id, from one task query."""
    tasks = defaultdict(list)
    for task in repositories.tasks.in_projects(projects):
        tasks[task.project_id].append(task)
    return {project.id: _summary(tasks[project.id]) for project in projects}


def _points(tasks: list[Task]) -> dict:
    """The story points of a project's unarchived ``tasks`` (FR-23): all of them, those of the tasks in the done
    stage and those still to do. A task without an estimate adds nothing."""
    total = sum(t.estimate or 0 for t in tasks)
    done = sum(t.estimate or 0 for t in tasks if t.is_done)
    return {"total": total, "done": done, "remaining": total - done}


def project_stats(project: Project) -> dict:
    tasks = repositories.tasks.in_projects([project])

    per_stage = Counter(t.stage_id for t in tasks)
    by_stage = [{"name": s.name, "count": per_stage[s.id], "wip": s.wip_limit, "done": s.is_done}
                for s in sorted(project.stages, key=lambda s: s.position)]
    priority_counts = Counter(t.priority for t in tasks if not t.is_done)
    by_priority = [{"name": p, "count": priority_counts.get(p, 0)} for p in reversed(Priority.ALL)]

    workload = Counter()
    for task in tasks:
        if not task.is_done:
            for user in task.assignees:
                workload[user.id] += 1
    by_member = [{"user": m, "open": workload.get(m.id, 0)} for m in project.members]

    # The charts group timestamps, which are stored in UTC, so their days and weeks are UTC ones too: with the
    # server's local date, the latest events and completions could fall outside the days shown.
    today = utcnow().date()

    # Completed tasks per week, last 6 weeks (throughput).
    start_of_week = today - timedelta(days=today.weekday())
    weeks = []
    for back in range(5, -1, -1):
        start = start_of_week - timedelta(weeks=back)
        end = start + timedelta(days=7)
        count = sum(1 for t in tasks if t.completed_at and start <= t.completed_at.date() < end)
        weeks.append({"label": short_date(start), "count": count})

    # Activity per day, last 14 days, labelled with the weekday and the day of the month ("Sun 9").
    first_day = today - timedelta(days=13)
    created = repositories.activity_logs.created_since(project, datetime.combine(first_day, time.min))
    per_day = Counter(moment.date() for moment in created)
    days = [{"label": f"{day:%a} {day.day}", "count": per_day[day]}
            for day in (first_day + timedelta(days=offset) for offset in range(14))]

    return {
        **_summary(tasks), "points": _points(tasks),
        "by_stage": by_stage, "by_priority": by_priority, "by_member": by_member,
        "throughput": weeks, "activity": days,
    }


CSV_HEADER = ["Code", "Title", "Stage", "Priority", "Assignees", "Labels", "Due date",
              "Created", "Completed", "Archived", "Estimate"]


def _cell(value: str) -> str:
    """``value`` as a CSV cell that spreadsheets show as text: a value that would start a formula gets a leading
    apostrophe (the CSV-injection defence), anything else is unchanged."""
    return f"'{value}" if value.startswith(FORMULA_PREFIXES) else value


def export_csv(project: Project) -> str:
    """Every task of ``project``, archived ones included, as a CSV document for Excel or Google Sheets (FR-21),
    beginning with a byte-order mark."""
    buffer = io.StringIO()
    buffer.write(BYTE_ORDER_MARK)
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    tasks = sorted(repositories.tasks.in_projects([project], include_archived=True),
                   key=lambda t: (t.stage.position, t.position))
    for task in tasks:
        writer.writerow(_cell(value) for value in (
            task.code, task.title, task.stage.name, task.priority,
            "; ".join(u.name for u in task.assignees), "; ".join(lbl.name for lbl in task.labels),
            task.due_date.isoformat() if task.due_date else "",
            task.created_at.strftime("%Y-%m-%d %H:%M"),
            task.completed_at.strftime("%Y-%m-%d %H:%M") if task.completed_at else "",
            "yes" if task.is_archived else "no",
            str(task.estimate) if task.estimate else "",
        ))
    return buffer.getvalue()
