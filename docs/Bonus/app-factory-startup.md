# Flask application factory startup

The Flask entry point calls `create_app`. The factory applies the selected configuration, then binds extensions and registers routes. The same sequence runs for each application instance.

```mermaid
sequenceDiagram
    participant Entry as Flask entry point or test
    participant Factory as create_app
    participant Config as Config class
    participant Wiring as Extensions and services
    participant Routes as Blueprints
    participant Repo as Repositories

    Entry->>Factory: create_app(config_name, overrides)
    Factory->>Config: Select config_name or APP_ENV
    Config-->>Factory: Initialize Development, Testing, or Production settings
    Factory->>Factory: Apply explicit overrides
    Factory->>Wiring: Bind database, CSRF, and login to this app
    Factory->>Wiring: Create the app's event bus and password adapter
    Factory->>Routes: Register seven domain blueprints
    Factory->>Factory: Register error handlers, template helpers, and CLI
    opt AUTO_CREATE_SCHEMA is enabled
        Factory->>Repo: Create schema in this app's context
    end
    Factory-->>Entry: Return the configured Flask app
```

The factory centralizes setup and gives each app its own event bus and password adapter. SQLAlchemy's extension object binds to each app separately. In production, the Gunicorn master prepares the schema before it forks workers. Each worker initializes its Flask app when it loads `wsgi:app`.

The `test_testing_apps_register_the_same_email_in_separate_databases` test creates two Flask apps. Each test client registers the same email with a different name and sees its own user on Home.

The original architecture landed through [PR #1](https://github.com/moatasem-aboubakr/lanes/pull/1). The `bonus/app-factory` follow-up adds this startup sequence and the database isolation test. Appendix A of the Bonus Report records the follow-up.
