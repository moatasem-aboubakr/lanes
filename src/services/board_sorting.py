"""The orders the board can show its cards in (FR-27), as interchangeable strategies (Strategy pattern).

Each strategy orders the cards of one column. ``TaskFilter`` picks one with ``get_sort_strategy`` from the
URL's ``sort`` argument, and ``task_service.board_tasks`` applies it to every column without knowing which it
is: a new order is a new SortStrategy subclass in SORT_STRATEGIES, and no service changes (NFR-05).
"""
from abc import ABC, abstractmethod
from datetime import date

from models import Priority, Task


class SortStrategy(ABC):
    """One order for the cards of a column."""

    key: str                      # its value of the URL's "sort" argument
    label: str                    # its name in the filter bar's Sort control
    allows_reorder: bool = False  # whether cards can be dragged into place (FR-12): only where the order is theirs

    @abstractmethod
    def sort(self, tasks: list[Task]) -> list[Task]:
        """``tasks``, the cards of one column, in this order (a new list)."""


class ManualOrder(SortStrategy):
    """The order the cards were dragged into, which is the board's default."""

    key = "manual"
    label = "Manual order"
    allows_reorder = True

    def sort(self, tasks: list[Task]) -> list[Task]:
        return sorted(tasks, key=_manual)


class PriorityOrder(SortStrategy):
    """Urgent, high, medium, low; within a priority the earlier due date first and tasks without one after the
    dated ones, then manual order."""

    key = "priority"
    label = "Priority"

    def sort(self, tasks: list[Task]) -> list[Task]:
        return sorted(tasks, key=lambda task: (_priority(task), _due(task), _manual(task)))


class DueDateOrder(SortStrategy):
    """The earliest due date first and tasks without one last, then priority, then manual order."""

    key = "due"
    label = "Due date"

    def sort(self, tasks: list[Task]) -> list[Task]:
        return sorted(tasks, key=lambda task: (_due(task), _priority(task), _manual(task)))


class RecentlyUpdatedOrder(SortStrategy):
    """The most recently updated task first (the newer one of two updated at the same moment)."""

    key = "updated"
    label = "Recently updated"

    def sort(self, tasks: list[Task]) -> list[Task]:
        return sorted(tasks, key=lambda task: (task.updated_at, task.id), reverse=True)


def _manual(task: Task) -> tuple[int, int]:
    return task.position, task.id


def _priority(task: Task) -> int:
    return Priority.WEIGHT.get(task.priority, len(Priority.WEIGHT))


def _due(task: Task) -> tuple[bool, date]:
    """Dated tasks before those without a due date, the earlier date first."""
    return task.due_date is None, task.due_date or date.min


# The orders the Sort control offers, in its order, by key.
SORT_STRATEGIES: dict[str, SortStrategy] = {strategy.key: strategy for strategy in (
    ManualOrder(), PriorityOrder(), DueDateOrder(), RecentlyUpdatedOrder())}
DEFAULT_SORT = SORT_STRATEGIES[ManualOrder.key]


def get_sort_strategy(key: str | None) -> SortStrategy:
    """The strategy ``key`` names; manual order for no key or an unknown one (UC-27 E1)."""
    return SORT_STRATEGIES.get(key, DEFAULT_SORT)
