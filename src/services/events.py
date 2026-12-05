"""A tiny in-process event bus (Observer pattern).

Services *publish* domain events ("task.created", "task.moved", ...).
Observers such as the activity logger and the notifier *subscribe* to
them. The publisher never needs to know who is listening, so adding a new
reaction (e.g. e-mail) means adding a subscriber, not editing services.

Each application owns its bus: ``create_app`` stores one in
``app.extensions["event_bus"]``, so apps (and tests) never share subscribers.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from flask import current_app

Handler = Callable[["DomainEvent"], None]


@dataclass
class DomainEvent:
    name: str            # e.g. "task.moved"
    project: Any         # Project
    actor: Any           # User who caused it
    summary: str         # human sentence for the activity log
    entity_type: str     # task / stage / member / project / comment / label
    entity_id: int | None = None
    data: dict = field(default_factory=dict)


class EventBus:
    """Routes each event to the handlers subscribed to "*", to its "<prefix>.*" or to its exact name."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: Handler) -> None:
        """Call ``handler`` for ``event_name`` ("task.moved", "task.*" or "*"); subscribing twice is a no-op."""
        if handler not in self._subscribers[event_name]:
            self._subscribers[event_name].append(handler)

    def publish(self, event: DomainEvent) -> None:
        prefix = event.name.split(".", 1)[0] + ".*"
        for key in ("*", prefix, event.name):
            for handler in list(self._subscribers.get(key, [])):
                handler(event)


def publish(event: DomainEvent) -> None:
    """Publish ``event`` on the current application's bus."""
    current_app.extensions["event_bus"].publish(event)
