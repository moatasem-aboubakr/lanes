"""Configuration (bonus 1B, NFR-02, NFR-06): no import-time side effects, APP_ENV selection,
settings read from the environment when the app is built, and the production secret-key policy."""
import importlib.util
import secrets
import shutil

import pytest
from flask import Flask

import config
from app import create_app
from config import (DEV_SECRET_KEY, PLACEHOLDER_SECRET_KEYS, BaseConfig, DevelopmentConfig, ProductionConfig,
                    TestingConfig, get_config)


def test_importing_config_has_no_side_effects(tmp_path, monkeypatch):
    """Loading config.py reads no environment variable into a setting and creates no folder."""
    monkeypatch.setenv("SECRET_KEY", "secret-from-the-environment")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    copy = tmp_path / "config.py"
    shutil.copyfile(config.__file__, copy)
    spec = importlib.util.spec_from_file_location("config_copy", copy)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    settings = [getattr(cls, name) for cls in module.CONFIGS.values() for name in dir(cls) if name.isupper()]
    assert "secret-from-the-environment" not in settings
    assert not (tmp_path / "instance").exists()


def test_init_app_reads_the_environment(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "key-read-when-the-app-is-built")
    monkeypatch.setenv("DATABASE_URL", "postgres://lanes:pw@db:5432/lanes")
    app = Flask(__name__)
    DevelopmentConfig.init_app(app)
    assert app.config["SECRET_KEY"] == "key-read-when-the-app-is-built"
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "postgresql+psycopg://lanes:pw@db:5432/lanes"


@pytest.mark.parametrize("secret_key", [None, "", "   "])
def test_development_falls_back_to_the_fixed_dev_key(monkeypatch, secret_key):
    if secret_key is None:
        monkeypatch.delenv("SECRET_KEY", raising=False)
    else:
        monkeypatch.setenv("SECRET_KEY", secret_key)
    assert DevelopmentConfig.secret_key() == DEV_SECRET_KEY


def test_default_database_is_sqlite_in_the_instance_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    instance = tmp_path / "instance"
    app = Flask(__name__, instance_path=str(instance))
    assert BaseConfig.database_uri(app) == f"sqlite:///{instance / 'lanes.db'}"
    assert instance.is_dir()


def test_testing_uses_a_private_in_memory_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://lanes:pw@db:5432/lanes")
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    app = Flask(__name__)
    TestingConfig.init_app(app)
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"


def test_testing_uses_the_test_database_url_when_one_is_given(monkeypatch):
    """TEST_DATABASE_URL runs the suite on another database, such as PostgreSQL in CI; DATABASE_URL still is not
    used, so the tests never empty the application's own database."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://lanes:pw@db:5432/lanes")
    monkeypatch.setenv("TEST_DATABASE_URL", " postgres://lanes:pw@localhost:5432/lanes_test ")
    app = Flask(__name__)
    TestingConfig.init_app(app)
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "postgresql+psycopg://lanes:pw@localhost:5432/lanes_test"


@pytest.mark.parametrize("app_env, expected", [
    ("production", ProductionConfig), ("Production ", ProductionConfig),
    (" TESTING", TestingConfig), ("Development", DevelopmentConfig),
])
def test_app_env_ignores_case_and_surrounding_spaces(monkeypatch, app_env, expected):
    monkeypatch.setenv("APP_ENV", app_env)
    assert get_config() is expected


def test_app_env_defaults_to_development(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    assert get_config() is DevelopmentConfig


@pytest.mark.parametrize("app_env", ["prod", "dev", "staging", ""])
def test_unknown_app_env_is_refused(monkeypatch, app_env):
    """A mistyped environment must not silently start in development (debug on, public key accepted)."""
    monkeypatch.setenv("APP_ENV", app_env)
    with pytest.raises(RuntimeError, match="APP_ENV"):
        create_app()


def test_padded_production_app_env_still_requires_a_secret_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "Production ")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app()


@pytest.mark.parametrize("secret_key", [
    "", "x", "x" * 31, " " * 40, *sorted(PLACEHOLDER_SECRET_KEYS), " replace-with-a-long-random-string\n",
])
def test_production_refuses_short_or_published_secret_keys(monkeypatch, secret_key):
    """Regression: a key from the repository let anyone forge an administrator's remember-me cookie."""
    monkeypatch.setenv("SECRET_KEY", secret_key)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production")


def test_production_starts_with_a_random_secret_key(monkeypatch, tmp_path):
    secret_key = secrets.token_hex(32)
    monkeypatch.setenv("SECRET_KEY", secret_key)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'lanes.db'}")
    monkeypatch.delenv("LANES_INSECURE_COOKIES", raising=False)
    app = create_app("production")
    assert app.config["SECRET_KEY"] == secret_key and not app.debug
    assert app.config["SESSION_COOKIE_SECURE"] and app.config["REMEMBER_COOKIE_SECURE"]
    assert not (tmp_path / "lanes.db").exists()     # AUTO_CREATE_SCHEMA is off: the deploy hooks create it


def test_insecure_cookies_only_when_explicitly_requested(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", secrets.token_hex(32))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'lanes.db'}")
    monkeypatch.setenv("LANES_INSECURE_COOKIES", "1")
    app = create_app("production")
    assert not app.config["SESSION_COOKIE_SECURE"] and not app.config["REMEMBER_COOKIE_SECURE"]
