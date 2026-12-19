"""Composition root (bonus 1B, 1D): per-app event bus and password hasher, the hasher Adapter,
uniform login cost, the database CLI commands and Gunicorn's start-up hook."""
import importlib.util
import secrets
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

import repositories
from app import create_app
from extensions import db
from models import User
from services import auth_service
from services.errors import PermissionDenied, ValidationError
from services.events import DomainEvent, EventBus
from services.password_hasher import WerkzeugPasswordHasher, get_password_hasher
from conftest import PASSWORD, login

GUNICORN_CONF = Path(__file__).resolve().parents[1] / "deployment" / "gunicorn.conf.py"


class CountingHasher(WerkzeugPasswordHasher):
    """Records the hash that every verify() call checks against."""

    def __init__(self, method: str):
        super().__init__(method)
        self.checked: list[str] = []

    def verify(self, password_hash: str, password: str) -> bool:
        self.checked.append(password_hash)
        return super().verify(password_hash, password)


def test_apps_do_not_share_the_event_bus_or_the_password_hasher():
    first = create_app("testing", {"AUTO_CREATE_SCHEMA": False})
    second = create_app("testing", {"AUTO_CREATE_SCHEMA": False, "PASSWORD_HASH_METHOD": "pbkdf2:sha256:2000"})
    assert first.extensions["event_bus"] is not second.extensions["event_bus"]
    assert first.extensions["password_hasher"] is not second.extensions["password_hasher"]
    assert first.extensions["password_hasher"].method == "pbkdf2:sha256:1000"
    assert second.extensions["password_hasher"].method == "pbkdf2:sha256:2000"   # overrides are applied last


def test_testing_apps_register_the_same_email_in_separate_databases(monkeypatch):
    """Two default testing apps can serve the same routes without sharing their data."""
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    first = create_app("testing").test_client()
    second = create_app("testing").test_client()
    registration = {"email": "factory@lanes.test", "password": PASSWORD, "confirm": PASSWORD}

    assert first.post("/register", data={**registration, "name": "First User"}).status_code == 302
    assert second.post("/register", data={**registration, "name": "Second User"}).status_code == 302
    assert b"Hello, First" in first.get("/home").data
    assert b"Hello, Second" in second.get("/home").data


def test_signed_in_user_is_loaded_from_the_session_by_the_factory_loader(app, client, owner):
    login(client, owner.email)
    # A fresh app context has an empty ``g``, so Flask-Login must rebuild current_user from the
    # session cookie through the user loader that create_app registered (users repository).
    with app.app_context():
        assert b"Hello, Olivia" in client.get("/home").data


def test_event_bus_delivers_to_wildcard_prefix_and_exact_subscribers():
    bus, other_bus = EventBus(), EventBus()
    heard = []

    def listener(tag):
        return lambda event: heard.append((tag, event.name))

    everything = listener("*")
    bus.subscribe("*", everything)
    bus.subscribe("*", everything)                  # subscribing twice is a no-op
    bus.subscribe("task.*", listener("task.*"))
    bus.subscribe("task.moved", listener("task.moved"))
    other_bus.subscribe("*", listener("other bus"))
    bus.publish(DomainEvent("task.moved", None, None, "moved WEB-1", "task"))
    bus.publish(DomainEvent("comment.created", None, None, "commented on WEB-1", "task"))
    assert heard == [("*", "task.moved"), ("task.*", "task.moved"), ("task.moved", "task.moved"),
                     ("*", "comment.created")]


def test_password_hasher_round_trips_with_the_configured_method(app):
    hasher = get_password_hasher()
    stored = hasher.hash("Secret123")
    assert stored.startswith("pbkdf2:sha256:1000$")     # TestingConfig.PASSWORD_HASH_METHOD
    assert hasher.verify(stored, "Secret123") and not hasher.verify(stored, "Secret124")
    assert WerkzeugPasswordHasher("scrypt").hash("Secret123").startswith("scrypt:")


def test_every_login_attempt_costs_exactly_one_password_check(app, owner):
    """An unknown e-mail, a wrong password, a locked and a deactivated account all cost the same hashing work."""
    hasher = CountingHasher(app.config["PASSWORD_HASH_METHOD"])
    app.extensions["password_hasher"] = hasher
    with pytest.raises(ValidationError):
        auth_service.authenticate("nobody@lanes.test", PASSWORD)
    auth_service.authenticate(owner.email, PASSWORD)
    for _ in range(auth_service.MAX_FAILED_LOGINS):
        with pytest.raises(ValidationError):
            auth_service.authenticate(owner.email, "WrongPass1")
    with pytest.raises(PermissionDenied, match="Too many failed attempts"):
        auth_service.authenticate(owner.email, PASSWORD)
    owner.locked_until, owner.is_active_account = None, False
    with pytest.raises(PermissionDenied, match="deactivated"):
        auth_service.authenticate(owner.email, PASSWORD)
    real_checks = 1 + auth_service.MAX_FAILED_LOGINS + 2     # success, each wrong password, locked, deactivated
    assert hasher.checked == [hasher.dummy_hash] + [owner.password_hash] * real_checks


def test_init_db_creates_missing_tables_and_keeps_existing_data(app):
    runner = app.test_cli_runner()
    repositories.drop_schema()
    assert runner.invoke(args=["init-db"]).exit_code == 0
    auth_service.register("Kept User", "kept@lanes.test", PASSWORD)
    result = runner.invoke(args=["init-db"])            # idempotent, so safe on every deploy
    assert result.exit_code == 0 and "ready" in result.output
    assert User.query.count() == 1


def test_reset_db_empties_the_database(app, owner):
    result = app.test_cli_runner().invoke(args=["reset-db", "--yes"])
    assert result.exit_code == 0 and User.query.count() == 0


def test_reset_db_keeps_the_data_unless_confirmed(app, owner):
    """Typed by mistake in a production shell, or run with no terminal to answer, reset-db deletes nothing."""
    runner = app.test_cli_runner()
    declined = runner.invoke(args=["reset-db"], input="n\n")
    assert declined.exit_code == 1 and "deletes all data" in declined.output
    assert runner.invoke(args=["reset-db"]).exit_code == 1
    assert User.query.count() == 1


def _load_gunicorn_conf(monkeypatch, tmp_path):
    """deployment/gunicorn.conf.py as Gunicorn loads it, from a folder without a .env file."""
    monkeypatch.chdir(tmp_path)                         # keep a developer's own .env out of the test
    spec = importlib.util.spec_from_file_location("gunicorn_conf", GUNICORN_CONF)
    gunicorn_conf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gunicorn_conf)
    return gunicorn_conf


def test_gunicorn_settings_come_from_the_environment_and_empty_values_keep_the_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv("WEB_CONCURRENCY", "")            # e.g. copied from deployment/.env.example and left empty
    monkeypatch.setenv("GUNICORN_THREADS", "4")
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    gunicorn_conf = _load_gunicorn_conf(monkeypatch, tmp_path)
    assert (gunicorn_conf.bind, gunicorn_conf.threads, gunicorn_conf.loglevel) == ("0.0.0.0:9000", 4, "info")
    assert 1 <= gunicorn_conf.workers <= 4


def test_gunicorn_master_creates_the_schema_before_workers_start(monkeypatch, tmp_path):
    """deployment/gunicorn.conf.py builds the production app in the master and creates every table."""
    database = tmp_path / "lanes.db"
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", secrets.token_hex(32))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    monkeypatch.setattr(sys, "path", list(sys.path))    # the hook may prepend src/ to the import path
    gunicorn_conf = _load_gunicorn_conf(monkeypatch, tmp_path)
    gunicorn_conf.on_starting(None)
    with closing(sqlite3.connect(database)) as connection:
        tables = {name for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert set(db.metadata.tables) <= tables
