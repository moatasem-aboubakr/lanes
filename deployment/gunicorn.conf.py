"""Gunicorn settings. Each one comes from the environment or from the .env file that the application reads too
(deployment/.env.example lists them); an empty value counts as unset."""
import multiprocessing
import os
import sys

from dotenv import find_dotenv, load_dotenv

# The application package, found from this file's own location (deployment/../src).
SRC_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "src"))
load_dotenv(find_dotenv(usecwd=True))  # the same .env that wsgi.py loads in the workers


def _setting(name: str, default: object) -> str:
    """The environment variable ``name``, or ``default`` when it is unset or empty."""
    return os.environ.get(name, "").strip() or str(default)


bind = f"0.0.0.0:{_setting('PORT', 8000)}"
workers = int(_setting("WEB_CONCURRENCY", min(4, multiprocessing.cpu_count() * 2 + 1)))
threads = int(_setting("GUNICORN_THREADS", 2))
timeout = 30
accesslog = "-"
errorlog = "-"
loglevel = _setting("LOG_LEVEL", "info")


def on_starting(server) -> None:
    """Create the missing tables, columns and indexes once, in the master process, before any worker is forked.

    Production apps never create the schema themselves (AUTO_CREATE_SCHEMA is off), so
    several workers cannot race to create the same tables on a fresh database.
    """
    if SRC_DIR not in sys.path:
        sys.path.insert(0, SRC_DIR)
    import repositories
    from app import create_app

    app = create_app()
    with app.app_context():
        repositories.create_schema()
        repositories.dispose()  # workers open their own connections instead of inheriting these
