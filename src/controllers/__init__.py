"""CONTROLLER layer — HTTP endpoints (MVC: C).

Each blueprint receives a request, calls the service layer, and chooses a
view (template) or JSON response. Controllers hold no business rules.
"""
from flask import Flask


def register_blueprints(app: Flask) -> None:
    from .admin_controller import bp as admin_bp
    from .api_controller import bp as api_bp
    from .auth_controller import bp as auth_bp
    from .dashboard_controller import bp as dashboard_bp
    from .profile_controller import bp as profile_bp
    from .project_controller import bp as project_bp
    from .task_controller import bp as task_bp

    for blueprint in (auth_bp, dashboard_bp, project_bp, task_bp, api_bp, profile_bp, admin_bp):
        app.register_blueprint(blueprint)
