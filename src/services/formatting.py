"""Values as the pages and messages write them."""
from datetime import date


def short_date(value: date) -> str:
    """"Dec 6": the month's short name and the day without a leading zero, the date of cards, rows, reminders and
    charts (the shortdate template filter adds the year to a date of another year)."""
    return f"{value:%b} {value.day}"


def story_points(points: int) -> str:
    """"1 pt", "5 pts": an estimate or a total of estimates (FR-23), as cards, column headers and the activity log
    write it (the points template filter)."""
    return f"{points} pt{'' if points == 1 else 's'}"
