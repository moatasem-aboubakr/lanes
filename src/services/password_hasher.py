"""Password hashing behind a small interface (Adapter pattern, NFR-02).

Services depend on ``PasswordHasher``; ``WerkzeugPasswordHasher`` adapts Werkzeug's
function API to it. ``create_app`` builds one hasher per application from
``PASSWORD_HASH_METHOD`` and stores it in ``app.extensions["password_hasher"]``.
"""
import secrets
from abc import ABC, abstractmethod
from functools import cached_property

from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash


class PasswordHasher(ABC):
    """What the services need from a password-hashing library."""

    @abstractmethod
    def hash(self, password: str) -> str:
        """A salted, deliberately slow hash of ``password`` that is safe to store."""

    @abstractmethod
    def verify(self, password_hash: str, password: str) -> bool:
        """True when ``password`` matches ``password_hash``."""

    @cached_property
    def dummy_hash(self) -> str:
        """The hash of a random password: checking against it costs as much as checking a real account."""
        return self.hash(secrets.token_urlsafe(16))


class WerkzeugPasswordHasher(PasswordHasher):
    """Adapts ``werkzeug.security`` to ``PasswordHasher``; ``method`` is e.g. "scrypt"."""

    def __init__(self, method: str):
        self.method = method

    def hash(self, password: str) -> str:
        return generate_password_hash(password, method=self.method)

    def verify(self, password_hash: str, password: str) -> bool:
        return check_password_hash(password_hash, password)


def get_password_hasher() -> PasswordHasher:
    """The current application's hasher."""
    return current_app.extensions["password_hasher"]
