"""Architecture fitness test (bonus 1C): the layering rules, checked on the source tree itself.

    controllers -> services -> repositories -> models + extensions.db

Only src/repositories talks to the database. The rules read each module's syntax tree (and the
mapped relationships), so a violation fails here even on a code path that no other test runs.
"""
import ast
from pathlib import Path

import pytest

import models  # noqa: F401  (importing it registers every entity with db.Model)
from extensions import db

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
MODULES = sorted(path for path in SRC.rglob("*.py") if "__pycache__" not in path.parts)
GUNICORN_CONF = ROOT / "deployment" / "gunicorn.conf.py"

DATABASE_PACKAGES = {"extensions", "sqlalchemy", "flask_sqlalchemy"}
# db.session and Model.query, plus the methods that refine a query should one ever leave the repositories.
QUERY_ATTRIBUTES = {"session", "query", "filter", "filter_by", "order_by", "paginate"}
# The repository layer's names that services import. A controller must not reach them through a
# service module either (task_service.repositories, from services.task_service import transaction).
REPOSITORY_NAMES = {"repositories", "transaction", "TaskCriteria", "ActivityPage"}
# What may import a database package outside src/repositories: extensions.py creates the db handle
# and the models declare their tables with db.Model, db.Column and db.relationship.
ALLOWED_DATABASE_IMPORTS = {"extensions.py": {"flask_sqlalchemy"}, "models": {"extensions"}}


def _layer(path: Path) -> str:
    """The package of a module ("controllers", "services", ...), or the file name of a top-level module."""
    return path.relative_to(SRC).parts[0]


def _modules(*layers: str) -> list[Path]:
    return [path for path in MODULES if _layer(path) in layers]


def _module_id(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def _violations(path: Path, imports=frozenset(), attributes=frozenset(), names=frozenset()) -> list[str]:
    """What ``path`` uses from the forbidden ``imports`` (top-level packages), ``attributes`` and ``names``,
    including a forbidden name imported from any module."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(f"imports {alias.name}" for alias in node.names if alias.name.split(".")[0] in imports)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module.split(".")[0] in imports:
                found.add(f"imports {node.module}")
            found.update(f"imports {alias.name} from {node.module or '.'}" for alias in node.names
                         if alias.name in names)
        elif isinstance(node, ast.Attribute) and node.attr in attributes:
            found.add(f"line {node.lineno}: .{node.attr}")
        elif isinstance(node, ast.Name) and node.id in names:
            found.add(f"line {node.lineno}: {node.id}")
    return sorted(found)


def test_every_layer_is_scanned():
    assert {_layer(path) for path in MODULES} >= {"controllers", "services", "repositories", "models", "app.py"}


@pytest.mark.parametrize("path", _modules("controllers"), ids=_module_id)
def test_controllers_only_call_services(path):
    assert _violations(path, DATABASE_PACKAGES | {"repositories"}, QUERY_ATTRIBUTES | REPOSITORY_NAMES,
                       {"db"} | REPOSITORY_NAMES) == []


@pytest.mark.parametrize("path", _modules("services"), ids=_module_id)
def test_services_reach_the_database_only_through_repositories(path):
    assert _violations(path, DATABASE_PACKAGES, QUERY_ATTRIBUTES, {"db"}) == []


@pytest.mark.parametrize("path", _modules("models"), ids=_module_id)
def test_models_neither_query_nor_depend_on_upper_layers(path):
    assert _violations(path, {"controllers", "services", "repositories"}, QUERY_ATTRIBUTES) == []


def test_model_relationships_hand_out_no_queries():
    """A lazy="dynamic" (or "write_only") relationship gives every holder of the entity a query to refine
    and run, e.g. user.notifications.filter_by(is_read=False).count(), past the repositories."""
    found = [f"{mapper.class_.__name__}.{relationship.key}" for mapper in db.Model.registry.mappers
             for relationship in mapper.relationships if relationship.lazy in ("dynamic", "write_only")]
    assert found == []


@pytest.mark.parametrize("path", [path for path in MODULES if _layer(path) != "repositories"], ids=_module_id)
def test_only_repositories_use_the_database(path):
    """Outside src/repositories nothing uses db.session, Model.query or SQLAlchemy; app.py, cli.py and
    serve.py reach the database through repository helpers (init_app, create_schema, rollback, users.get)."""
    allowed = ALLOWED_DATABASE_IMPORTS.get(_layer(path), set())
    assert _violations(path, DATABASE_PACKAGES - allowed, QUERY_ATTRIBUTES) == []


def test_the_gunicorn_hook_reaches_the_database_through_repositories():
    """deployment/gunicorn.conf.py lies outside src/, so the scans above do not see it."""
    assert _violations(GUNICORN_CONF, DATABASE_PACKAGES, QUERY_ATTRIBUTES, {"db"}) == []
