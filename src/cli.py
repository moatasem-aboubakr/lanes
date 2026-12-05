"""Database commands for the Flask CLI (run them inside src/).

    flask --app wsgi init-db            create the missing tables, columns and indexes (safe on every deploy)
    flask --app wsgi reset-db           drop every table and start from an empty database (asks first; --yes skips that)
    flask --app wsgi dump-schema        print the SQL that creates the schema (--dialect postgresql or sqlite)
    flask --app wsgi load-sample-data   fill an empty database with demo users, projects and tasks (see
                                        deployment/database/README.md)
"""
import json
from pathlib import Path

import click
from flask import Flask
from flask.cli import with_appcontext

import repositories
from services import sample_data_service
from services.errors import ServiceError

DATABASE_FILES = Path(__file__).resolve().parents[1] / "deployment" / "database"
SAMPLE_DATA = DATABASE_FILES / "sample_data.json"
SCHEMA_HEADER = """\
-- Lanes database schema for {name}, generated from the models in src/models. Do not edit it by hand:
-- after changing a model, regenerate it from the src/ folder with
--   flask --app wsgi dump-schema --dialect {dialect} --output ../deployment/database/schema_{dialect}.sql
-- The application creates the same schema itself: flask --app wsgi init-db (see deployment/database/README.md).

"""
DIALECT_NAMES = {"postgresql": "PostgreSQL", "sqlite": "SQLite"}


@click.command("init-db")
@with_appcontext
def init_db() -> None:
    """Create the missing tables, columns and indexes; existing data is kept."""
    repositories.create_schema()
    click.echo("Database schema is ready.")


@click.command("reset-db")
@click.confirmation_option(prompt="This drops every table and deletes all data. Continue?")
@with_appcontext
def reset_db() -> None:
    """Drop and recreate all tables, once confirmed: without a terminal to answer, it needs --yes."""
    repositories.drop_schema()
    repositories.create_schema()
    click.echo("Database reset.")


@click.command("dump-schema")
@click.option("--dialect", type=click.Choice(sorted(DIALECT_NAMES)), default="postgresql", show_default=True,
              help="The database to write the SQL for.")
@click.option("--output", type=click.Path(dir_okay=False, path_type=Path),
              help="Write the SQL to this file (UTF-8) instead of printing it.")
def dump_schema(dialect: str, output: Path | None) -> None:
    """Print the SQL that creates every table and index of the models; no database is needed."""
    sql = SCHEMA_HEADER.format(name=DIALECT_NAMES[dialect], dialect=dialect) + repositories.schema_sql(dialect)
    if output is None:
        click.echo(sql, nl=False)
    else:
        output.write_text(sql, encoding="utf-8", newline="\n")
        click.echo(f"Wrote the {DIALECT_NAMES[dialect]} schema to {output}.")


@click.command("load-sample-data")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=SAMPLE_DATA)
@with_appcontext
def load_sample_data(path: Path) -> None:
    """Fill an empty database with the demo users, projects and tasks in PATH (by default
    deployment/database/sample_data.json), through the services, so every rule applies. Missing tables are
    created first, as init-db does."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise click.ClickException(f"{path} is not valid JSON: {error}") from None
    repositories.create_schema()
    try:
        accounts = sample_data_service.load(data)
    except ServiceError as error:
        raise click.ClickException(error.message) from None
    tasks = sum(len(project["tasks"]) for project in data["projects"])
    click.echo(f"Loaded {len(accounts)} users, {len(data['projects'])} projects and {tasks} tasks from {path}.")
    click.echo(f"Sign in with any of these accounts and the password {data['password']}:")
    width = max(len(account.email) for account in accounts)
    for account in accounts:
        admin = ", system administrator" if account.is_admin else ""
        click.echo(f"  {account.email:<{width}}  {account.name} ({', '.join(account.roles)}{admin})")


def register_cli(app: Flask) -> None:
    """Make the database commands available as ``flask --app wsgi <command>``."""
    for command in (init_db, reset_db, dump_schema, load_sample_data):
        app.cli.add_command(command)
