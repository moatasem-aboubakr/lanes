"""Shared pytest fixtures: a fresh app and database per test plus helpers.

The tests run on a private in-memory SQLite database unless TEST_DATABASE_URL names another one, such as
PostgreSQL as in production: every test then starts by dropping and creating all tables there.
"""
import os
from contextlib import contextmanager

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import event, text

import repositories
from app import create_app
from extensions import db as _db
from models import Role
from services import auth_service, project_service

PASSWORD = "Password123"
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip()
ON_POSTGRESQL = TEST_DATABASE_URL.startswith(("postgres://", "postgresql"))


@pytest.fixture()
def app():
    app = create_app("testing")
    with app.app_context():
        _db.drop_all()
        _db.create_all()
        yield app
        _db.session.remove()
        _db.drop_all()
        _db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


class Browser(FlaskClient):
    """A test client whose every request runs in an app context of its own, as in production.

    The ``app`` fixture keeps one app context open, and Flask reuses it for requests, so Flask-Login
    would hand out the user cached in ``g`` by an earlier request instead of reading this browser's cookies.
    """

    def open(self, *args, **kwargs):
        with self.application.app_context():
            return super().open(*args, **kwargs)


@pytest.fixture()
def browser(app):
    """Opens a new browser (cookie jar) on the app."""
    return lambda: Browser(app, app.response_class, use_cookies=True)


def threaded_app(tmp_path, overrides: dict | None = None) -> Flask:
    """An empty app whose threads (concurrent requests, a served site) each get a connection of their own: on
    the TEST_DATABASE_URL database, or else on a SQLite file in ``tmp_path``, as the in-memory one is a single
    connection."""
    database = {} if TEST_DATABASE_URL else {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'lanes.db'}"}
    app = create_app("testing", {**database, **(overrides or {})})
    with app.app_context():
        _db.drop_all()
        _db.create_all()
    return app


@pytest.fixture()
def file_app(tmp_path):
    """An app for tests that run requests in threads (see threaded_app)."""
    app = threaded_app(tmp_path)
    yield app
    with app.app_context():
        repositories.dispose()


@pytest.fixture()
def make_user(app):
    counter = {"n": 0}

    def factory(name=None, email=None, password=PASSWORD):
        counter["n"] += 1
        n = counter["n"]
        return auth_service.register(name or f"User {n}", email or f"user{n}@lanes.test", password)
    return factory


@pytest.fixture()
def owner(make_user):
    return make_user("Olivia Owner", "owner@lanes.test")


@pytest.fixture()
def project(owner):
    return project_service.create_project(owner, "Website Relaunch", "Test project", "WEB")


@pytest.fixture()
def team(project, owner, make_user):
    """Project with one member of every role."""
    admin = make_user("Adam Admin", "admin@lanes.test")
    member = make_user("Mia Member", "member@lanes.test")
    viewer = make_user("Victor Viewer", "viewer@lanes.test")
    project_service.add_member(owner, project, admin.email, Role.ADMIN)
    project_service.add_member(owner, project, member.email, Role.MEMBER)
    project_service.add_member(owner, project, viewer.email, Role.VIEWER)
    return {"owner": owner, "admin": admin, "member": member, "viewer": viewer, "project": project}


def login(client, email, password=PASSWORD):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


@contextmanager
def count_queries():
    """Collect the SQL statements the current app sends to the database inside the block."""
    statements = []

    def record(_connection, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(_db.engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(_db.engine, "before_cursor_execute", record)


def database_indexes() -> set[str]:
    """The names of the indexes in the current app's database, read from its catalogue: SQLAlchemy does not
    reflect SQLite's indexes on expressions, such as lower(name)."""
    catalogue = {"sqlite": "SELECT name FROM sqlite_master WHERE type = 'index'",
                 "postgresql": "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"}
    return set(_db.session.execute(text(catalogue[_db.engine.dialect.name])).scalars())


@pytest.fixture()
def logged_in(client, owner):
    login(client, owner.email)
    return client
