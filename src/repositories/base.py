"""Code shared by every repository: id and LIKE helpers, primary-key access, the unit of work,
schema creation and its SQL, the health check and the connection pool.

Nothing here keeps state: every call uses Flask-SQLAlchemy's ``db.session``, which belongs
to the current application context.
"""
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Generic, TypeVar

from flask import Flask
from sqlalchemy import Column, ColumnElement, Connection, Index, Table, event, false, func, inspect, select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import QueryableAttribute
from sqlalchemy.orm.exc import ObjectDeletedError, StaleDataError
from sqlalchemy.orm.interfaces import LoaderOption
from sqlalchemy.schema import CreateColumn, CreateIndex, CreateTable

from extensions import db
from models import MAX_INTEGER

logger = logging.getLogger(__name__)
ModelT = TypeVar("ModelT", bound=db.Model)

# How the drivers report a unique-constraint violation, primary keys included: PostgreSQL's SQLSTATE
# and SQLite's error names.
UNIQUE_VIOLATIONS = frozenset({"23505", "SQLITE_CONSTRAINT_UNIQUE", "SQLITE_CONSTRAINT_PRIMARYKEY"})
# The databases whose schema schema_sql writes out, by name.
SCHEMA_DIALECTS = {"postgresql": postgresql.dialect(), "sqlite": sqlite.dialect()}


class DuplicateError(Exception):
    """A unique value (e-mail, membership, label name, a task's assignee or label) is already taken,
    e.g. by a concurrent request."""


class ConcurrentChangeError(Exception):
    """A row the unit of work updates, deletes or reads again was changed or deleted by a concurrent request
    meanwhile."""


def is_valid_id(value: int) -> bool:
    """True when ``value`` can be a primary key.

    Other values never reach the database: they overflow SQLite's integers and make PostgreSQL
    raise a DataError, while the answer is known anyway (there is no such row).
    """
    return 1 <= value <= MAX_INTEGER


def id_equals(attribute: QueryableAttribute, value: int) -> ColumnElement[bool]:
    """``attribute == value``, or a condition no row meets when ``value`` cannot be an id."""
    return attribute == value if is_valid_id(value) else false()


def escape_like(value: str) -> str:
    """``value`` with the LIKE wildcards ``%`` and ``_`` (and the escape character ``\\``) escaped."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def contains(attribute: QueryableAttribute, value: str) -> ColumnElement[bool]:
    """Case-insensitive "``attribute`` contains ``value``", taking ``%`` and ``_`` in ``value`` literally."""
    return attribute.ilike(f"%{escape_like(value)}%", escape="\\")


class BaseRepository(Generic[ModelT]):
    """Primary-key access for one entity class; subclasses set ``model``."""

    model: type[ModelT]

    def get(self, entity_id: int) -> ModelT | None:
        """The entity with this id, or None (without a query for an id no row can have)."""
        if not is_valid_id(entity_id):
            return None
        return db.session.get(self.model, entity_id)

    def add(self, entity: ModelT) -> ModelT:
        """Stage ``entity`` for insertion; it is written by ``flush()`` or when the unit of work commits."""
        db.session.add(entity)
        return entity

    def delete(self, entity: ModelT) -> None:
        """Stage ``entity``, and what cascades from it, for deletion."""
        db.session.delete(entity)

    def count(self) -> int:
        """How many rows the entity's table holds."""
        return db.session.scalar(select(func.count()).select_from(self.model))

    def _get_loaded(self, entity_id: int, *options: LoaderOption) -> ModelT | None:
        """``get`` that also loads the relationships named by ``options``.

        A query, because ``Session.get`` ignores the options for an entity already in the session.
        """
        if not is_valid_id(entity_id):
            return None
        return db.session.scalar(select(self.model).where(self.model.id == entity_id).options(*options))


@contextmanager
def transaction() -> Iterator[None]:
    """Unit of work: the changes made inside the block are committed together or not at all.

    Blocks may nest (a service can call another service): only the outermost block commits,
    and an exception anywhere rolls back the whole unit and propagates. A write that collides with
    a concurrent request (at the commit or an earlier autoflush) propagates as DuplicateError or
    ConcurrentChangeError.
    """
    session = db.session
    depth = session.info.get("uow_depth", 0)
    session.info["uow_depth"] = depth + 1
    try:
        yield
        if depth == 0:
            session.commit()
    except Exception as error:
        if depth == 0:
            session.rollback()
        collision = _collision(error)
        if collision is not None:
            raise collision from error
        raise
    finally:
        session.info["uow_depth"] = depth


def flush() -> None:
    """Write the pending changes now, so new rows get their ids; a taken unique value raises DuplicateError."""
    try:
        db.session.flush()
    except IntegrityError as error:
        if _is_unique_violation(error):
            raise DuplicateError(str(error.orig)) from error
        raise


def _collision(error: Exception) -> Exception | None:
    """The repository error for a write that collided with a concurrent request, or None for any other error."""
    if isinstance(error, IntegrityError) and _is_unique_violation(error):
        return DuplicateError(str(error.orig))
    # A DELETE or UPDATE that matched no row, or a row that was to be read again: another request deleted it.
    if isinstance(error, (StaleDataError, ObjectDeletedError)):
        return ConcurrentChangeError(str(error))
    return None


def _is_unique_violation(error: IntegrityError) -> bool:
    code = getattr(error.orig, "sqlstate", None) or getattr(error.orig, "sqlite_errorname", None)
    return code in UNIQUE_VIOLATIONS


def rollback() -> None:
    """Discard the uncommitted changes of the current session (used by the error handlers)."""
    db.session.rollback()


def dispose() -> None:
    """Close every pooled connection, e.g. in Gunicorn's master before it forks the workers."""
    db.engine.dispose()


def init_app(app: Flask) -> None:
    """Bind the database to ``app``. SQLite connections then enforce foreign keys as PostgreSQL does, and the
    errors of either database leave out the values being written."""
    db.init_app(app)
    with app.app_context():
        engine = db.engine
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _enforce_foreign_keys)
    event.listen(engine, "handle_error", _hide_row_values)


def _enforce_foreign_keys(dbapi_connection, _connection_record) -> None:
    """SQLite ignores foreign keys, ON DELETE CASCADE included, unless each connection turns them on."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def _hide_row_values(context: ExceptionContext) -> None:
    """Reduce a PostgreSQL integrity error (SQLSTATE class 23) to its primary message, which names the constraint.

    Its DETAIL line repeats the values being written ("Failing row contains (…, e-mail, password hash)", "Key
    (email)=(…) already exists"), and Flask logs the message of an unhandled error together with the driver's
    error it was raised from; hide_parameters only keeps the statement's parameters out. The details stay
    available in the driver error's ``diag``. Other errors, SQLite's among them, keep their whole message.
    """
    error = context.original_exception
    if not (getattr(error, "sqlstate", None) or "").startswith("23"):
        return
    full, primary = str(error), error.diag.message_primary
    error.args = (primary,)
    wrapped = context.sqlalchemy_exception
    if wrapped is not None:
        wrapped.args = (wrapped.args[0].replace(full, primary),)


def create_schema() -> None:
    """Create the missing tables, then add the model columns and indexes that existing tables lack.

    Later versions of the models add nullable columns (or columns with a server default) and
    indexes; this brings an existing database up to date without a migration tool. Constraints
    of an added column, such as a foreign key, are not created. Running it again changes nothing.
    """
    db.create_all()
    with db.engine.begin() as connection:
        inspector = inspect(connection)
        for table in db.metadata.sorted_tables:
            present = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in present:
                    connection.exec_driver_sql(_add_column_sql(connection, table, column))
    for table in db.metadata.sorted_tables:
        for index in table.indexes:
            _create_index(index)


def _create_index(index: Index) -> None:
    """Create ``index`` unless it exists.

    Rows written before a unique index existed may break it (say two tasks with one number, saved by
    concurrent requests). The index is then left out with a warning rather than stopping the start-up: the
    application's own checks still apply, and the next start creates it once those rows are corrected.
    """
    try:
        with db.engine.begin() as connection:
            if not _has_index(connection, index):
                index.create(connection)
    except IntegrityError as error:
        logger.warning("The unique index %s was not created because existing rows break it (%s). Correct "
                       "them, then start the application again to create it.", index.name, error.orig)


def _has_index(connection: Connection, index: Index) -> bool:
    """Whether the database has ``index``. SQLAlchemy does not see SQLite's indexes on expressions (such as
    lower(name)), so SQLite's catalogue is asked by name."""
    if connection.dialect.name == "sqlite":
        found = connection.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = ?",
                                           (index.name,))
        return found.first() is not None
    return inspect(connection).has_index(index.table.name, index.name)


def _add_column_sql(connection: Connection, table: Table, column: Column) -> str:
    if not column.nullable and column.server_default is None:
        raise RuntimeError(
            f"Cannot add the column {table.name}.{column.name} to the existing table: its rows would have "
            "no value. Make the column nullable or give it a server_default.")
    dialect = connection.dialect
    return (f"ALTER TABLE {dialect.identifier_preparer.format_table(table)} "
            f"ADD COLUMN {CreateColumn(column).compile(dialect=dialect)}")


def drop_schema() -> None:
    """Drop every table, losing all data."""
    db.drop_all()


def schema_sql(dialect: str) -> str:
    """The SQL that creates every table and index of the models on ``dialect`` (a key of SCHEMA_DIALECTS), as
    create_schema does on an empty database: one statement per paragraph, without connecting to a database.

    Lines carry no trailing spaces and indent with spaces, so an editor that tidies a committed copy of the
    output does not change it.
    """
    statements = []
    for table in db.metadata.sorted_tables:
        statements.append(CreateTable(table))
        statements += [CreateIndex(index) for index in sorted(table.indexes, key=lambda index: index.name)]
    paragraphs = []
    for statement in statements:
        lines = str(statement.compile(dialect=SCHEMA_DIALECTS[dialect])).strip().splitlines()
        paragraphs.append("\n".join(line.rstrip().replace("\t", "    ") for line in lines) + ";")
    return "\n\n".join(paragraphs) + "\n"


def ping() -> bool:
    """True when the database answers ``SELECT 1``, False on any database error."""
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.session.rollback()
        return False
    return True
