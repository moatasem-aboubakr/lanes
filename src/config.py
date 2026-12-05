"""Configuration classes, selected by name or by the APP_ENV environment variable.

Importing this module has no side effects: the environment (SECRET_KEY, DATABASE_URL,
TEST_DATABASE_URL, LANES_INSECURE_COOKIES) is read only when ``create_app`` calls the
class's ``init_app``.
"""
import os
from datetime import timedelta

from flask import Flask

DEV_SECRET_KEY = "dev-only-change-me"
MIN_SECRET_KEY_LENGTH = 32
# Every key value ever published in this repository. Anyone who knows the key can forge session and
# remember-me cookies (and sign in as any user, administrators included), so production refuses them all.
PLACEHOLDER_SECRET_KEYS = frozenset({
    DEV_SECRET_KEY,
    "test-secret",
    "change-me-in-production",
    "replace-with-a-long-random-string",
    "ci-only-secret-key-not-used-anywhere-else",
    "ci-only-compose-secret-key-not-used-anywhere-else",
})


def _env(name: str) -> str:
    """The environment variable ``name`` without surrounding whitespace ("" when unset)."""
    return os.environ.get(name, "").strip()


def database_url(name: str) -> str:
    """The database URL in the environment variable ``name`` ("" when unset), naming the psycopg 3 driver for
    PostgreSQL: hosting platforms hand out "postgres://" URLs, which SQLAlchemy does not know."""
    url = _env(name)
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return url.replace(prefix, "postgresql+psycopg://", 1)
    return url


class BaseConfig:
    """Settings shared by every environment; ``init_app`` adds the ones read from the environment."""

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # hide_parameters: a database error is logged without the values it was writing (password hashes, e-mails).
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "hide_parameters": True}
    AUTO_CREATE_SCHEMA = True        # create_app creates missing tables at start-up
    PASSWORD_HASH_METHOD = "scrypt"  # Werkzeug method behind services/password_hasher.py

    # Sessions (FR-02, NFR-02). A session ends after 8 hours without activity.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    # "Keep me signed in": the browser keeps the remember-me cookie for REMEMBER_COOKIE_DURATION. The cookie, like
    # the session, carries the user's session version and the time of the sign-in (User.new_session_id), so the
    # server stops accepting it, and every copy of it, as soon as the user signs out, changes the password or is
    # deactivated, and REMEMBER_COOKIE_DURATION after the sign-in at the latest: no sign-in lasts longer.
    REMEMBER_COOKIE_NAME = "remember_token"
    REMEMBER_COOKIE_DURATION = timedelta(days=14)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"

    WTF_CSRF_TIME_LIMIT = None
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024  # 1 MB request bodies
    # Static URLs carry a ?v=<mtime> version (see asset() in app.py), so the
    # browser may keep them for a year and never re-download unchanged CSS/JS (NFR-01).
    SEND_FILE_MAX_AGE_DEFAULT = 31536000

    # Domain settings
    DUE_SOON_DAYS = 2
    ACTIVITY_PAGE_SIZE = 30

    @classmethod
    def init_app(cls, app: Flask) -> None:
        """Copy the settings that come from the environment into ``app.config``."""
        app.config["SECRET_KEY"] = cls.secret_key()
        app.config["SQLALCHEMY_DATABASE_URI"] = cls.database_uri(app)

    @classmethod
    def secret_key(cls) -> str:
        """SECRET_KEY, or a fixed key that is only acceptable on a developer machine."""
        return _env("SECRET_KEY") or DEV_SECRET_KEY

    @classmethod
    def database_uri(cls, app: Flask) -> str:
        """DATABASE_URL, or a SQLite file in the instance folder (created only in that case)."""
        url = database_url("DATABASE_URL")
        if not url:
            os.makedirs(app.instance_path, exist_ok=True)
            return f"sqlite:///{os.path.join(app.instance_path, 'lanes.db')}"
        return url


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class ProductionConfig(BaseConfig):
    AUTO_CREATE_SCHEMA = False  # created once before serving: gunicorn's on_starting hook, serve.py, init-db
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    PREFERRED_URL_SCHEME = "https"

    @classmethod
    def init_app(cls, app: Flask) -> None:
        super().init_app(app)
        # Secure cookies need HTTPS; LANES_INSECURE_COOKIES=1 is only for local docker compose over HTTP.
        if _env("LANES_INSECURE_COOKIES") == "1":
            app.config["SESSION_COOKIE_SECURE"] = app.config["REMEMBER_COOKIE_SECURE"] = False

    @classmethod
    def secret_key(cls) -> str:
        """SECRET_KEY, refused unless it is long and not a published placeholder."""
        key = _env("SECRET_KEY")
        if len(key) < MIN_SECRET_KEY_LENGTH or key in PLACEHOLDER_SECRET_KEYS:
            raise RuntimeError(
                f"SECRET_KEY must be a private random value of at least {MIN_SECRET_KEY_LENGTH} characters "
                "(not a placeholder from the repository) before running in production. Generate one with: "
                'python -c "import secrets; print(secrets.token_hex(32))"')
        return key


class TestingConfig(BaseConfig):
    TESTING = True
    WTF_CSRF_ENABLED = False
    PASSWORD_HASH_METHOD = "pbkdf2:sha256:1000"  # cheap on purpose so the suite runs fast; tests only

    @classmethod
    def database_uri(cls, app: Flask) -> str:
        """TEST_DATABASE_URL, a database the tests empty (e.g. PostgreSQL, as in production), or else a private
        in-memory SQLite database per app. DATABASE_URL is ignored, so tests never touch real data."""
        return database_url("TEST_DATABASE_URL") or "sqlite:///:memory:"


CONFIGS: dict[str, type[BaseConfig]] = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}


def get_config(name: str | None = None) -> type[BaseConfig]:
    """The configuration class for ``name``; defaults to APP_ENV, and to development when that is unset.

    Names ignore case and surrounding spaces. Anything else is refused rather than silently
    treated as development, which would run a mistyped production setup with the public dev key.
    """
    if name is None:
        name = os.environ.get("APP_ENV", "development")
    try:
        return CONFIGS[name.strip().lower()]
    except KeyError:
        raise RuntimeError(f"Unknown APP_ENV {name!r}: use one of {', '.join(CONFIGS)}.") from None
