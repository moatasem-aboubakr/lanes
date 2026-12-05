"""Lanes — Team Task & Kanban Management Board.

Composition root (Factory pattern): ``create_app`` builds a configured Flask app
and wires what it needs — database, sign-in, CSRF protection, its own event bus
and password hasher, blueprints, error handlers, security headers, template
helpers and CLI commands. Tests, the dev server, Waitress and Gunicorn each call
it with their own configuration, and two apps never share state.
"""
import logging
import os
import secrets
from datetime import date, datetime
from typing import Any

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from flask.json.provider import DefaultJSONProvider
from flask_login import LoginManager, current_user, logout_user
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError
from markupsafe import Markup, escape
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

import repositories
from cli import register_cli
from config import get_config
from controllers import register_blueprints
from controllers.navigation import back_or, wants_json
from models import Project, utcnow
from services import activity_service, auth_service, project_service
from services.errors import ServiceError
from services.events import EventBus
from services.formatting import short_date, story_points
from services.mentions import mention_spans
from services.password_hasher import WerkzeugPasswordHasher

SRC_DIR = os.path.dirname(os.path.abspath(__file__))

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
# Scripts run only from our own files or with this response's nonce (no inline event handlers). Styles allow
# 'unsafe-inline' because the templates use style attributes (colours, widths); they cannot run code.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'nonce-{nonce}'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'; "
    "object-src 'none'")
HSTS = "max-age=31536000; includeSubDomains"


class JSONProvider(DefaultJSONProvider):
    """Flask's JSON, except that a document nested too deeply to parse ("[[[[…") is invalid JSON like any other
    malformed body (a 400), instead of a RecursionError (a 500)."""

    def loads(self, s, **kwargs):
        try:
            return super().loads(s, **kwargs)
        except RecursionError:
            raise ValueError("The JSON document is nested too deeply.") from None


def create_app(config_name: str | None = None, overrides: dict[str, Any] | None = None) -> Flask:
    """Build an app for ``config_name`` (default: APP_ENV); ``overrides`` are applied last, e.g. by tests."""
    app = Flask(__name__, root_path=SRC_DIR, instance_path=os.path.join(SRC_DIR, "instance"),
                template_folder="views", static_folder="static")
    app.json = JSONProvider(app)
    config_class = get_config(config_name)
    app.config.from_object(config_class)
    config_class.init_app(app)
    app.config.update(overrides or {})

    repositories.init_app(app)
    CSRFProtect(app)
    _init_security(app)
    _init_login(app)
    _init_services(app)
    register_blueprints(app)
    _register_error_handlers(app)
    _register_template_helpers(app)
    register_cli(app)

    if app.config["AUTO_CREATE_SCHEMA"]:
        with app.app_context():
            repositories.create_schema()

    if not app.debug and not app.testing:
        logging.basicConfig(level=logging.INFO)
    return app


def _init_security(app: Flask) -> None:
    """Refuse NUL characters before they reach the database, and send the security headers (NFR-02, NFR-04)."""

    @app.before_request
    def refuse_nul_characters() -> None:
        """PostgreSQL text cannot hold U+0000 (psycopg raises an error, a 500 page) while SQLite stores it, so
        every query, form and JSON value is checked here, the same way on both databases."""
        body = request.get_json(silent=True) if request.is_json else request.form.to_dict(flat=False)
        if _has_nul(request.args.to_dict(flat=False)) or _has_nul(body):
            abort(400, "The request contains a NUL character (U+0000), which is not allowed.")

    @app.after_request
    def add_security_headers(response):
        headers = {**SECURITY_HEADERS, "Content-Security-Policy": CONTENT_SECURITY_POLICY.format(nonce=_csp_nonce())}
        if app.config["SESSION_COOKIE_SECURE"]:  # served over HTTPS: browsers then refuse plain HTTP for a year
            headers["Strict-Transport-Security"] = HSTS
        for name, value in headers.items():
            response.headers.setdefault(name, value)
        return response

    app.context_processor(lambda: {"csp_nonce": _csp_nonce()})


def _csp_nonce() -> str:
    """The nonce of this request's Content-Security-Policy; inline <script> tags carry it (``csp_nonce``)."""
    if "csp_nonce" not in g:
        g.csp_nonce = secrets.token_urlsafe(16)
    return g.csp_nonce


def _has_nul(value: Any) -> bool:
    """True when ``value``, or any key or item inside it (form values, JSON objects and arrays), holds U+0000.

    It walks with a list rather than by recursion, so a body nested as deeply as JSON can be parsed is checked
    too, instead of exhausting the stack (a 500).
    """
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str) and "\x00" in item:
            return True
        if isinstance(item, dict):
            pending += [*item.keys(), *item.values()]
        elif isinstance(item, list):
            pending += item
    return False


def _init_login(app: Flask) -> None:
    """Sign-in for this app: how the signed-in user is loaded, and what anonymous requests get (FR-02)."""
    login_manager = LoginManager(app)
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "info"
    login_manager.id_attribute = "new_session_id"  # sessions and remember-me cookies carry the time of the sign-in
    login_manager.user_loader(auth_service.user_for_session)

    @login_manager.unauthorized_handler
    def sign_in_required():
        """The API answers with JSON, which the board's scripts can show. A browser goes to the sign-in page,
        which brings it back afterwards; a form post cannot be repeated that way, so it returns to the page
        the form was on."""
        if wants_json():
            return jsonify({"error": "Sign in required."}), 401
        flash(login_manager.login_message, login_manager.login_message_category)
        if request.method in ("GET", "HEAD"):
            target = request.full_path if request.query_string else request.path
        else:
            target = back_or(None)
        return redirect(url_for("auth.login", next=target))

    @app.before_request
    def end_revoked_session() -> None:
        """A session that ended elsewhere (signed out, password changed, account deactivated) is signed out on
        its next request: its session data and remember-me cookie are removed (FR-22)."""
        if request.endpoint != "static" and not current_user.is_authenticated and "_user_id" in session:
            logout_user()


def _init_services(app: Flask) -> None:
    """The per-app collaborators that services look up through ``current_app``."""
    bus = EventBus()
    activity_service.register_observers(bus)
    app.extensions["event_bus"] = bus
    app.extensions["password_hasher"] = WerkzeugPasswordHasher(app.config["PASSWORD_HASH_METHOD"])


def _register_error_handlers(app: Flask) -> None:
    """Errors never leave half a unit of work behind: the session is rolled back before answering."""

    def error_response(code: int, message: str):
        """JSON for the API, otherwise the error page."""
        repositories.rollback()
        if wants_json():
            return jsonify({"error": message}), code
        return render_template("errors/error.html", code=code, message=message), code

    def back_to_form(code: int, message: str):
        """A form post that failed returns to the page it came from (on this site only) with the message."""
        if wants_json():
            return error_response(code, message)
        repositories.rollback()
        flash(message, "error")
        return redirect(back_or(url_for("dashboard.home")))

    @app.errorhandler(ServiceError)
    def service_error(error: ServiceError):
        if request.method == "GET":
            return error_response(error.status_code, error.message)
        return back_to_form(error.status_code, error.message)

    @app.errorhandler(CSRFError)
    def csrf_error(_error: CSRFError):
        if wants_json():
            return error_response(400, "Your session expired. Reload the page.")
        return back_to_form(400, "Your session expired. Please try again.")

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error: RequestEntityTooLarge):
        return back_to_form(413, "The data you sent is too large. Nothing was saved.")

    @app.errorhandler(BadRequest)
    def bad_request(error: BadRequest):
        return error_response(400, error.description)

    def page(code: int, message: str):
        return lambda _error: error_response(code, message)

    app.register_error_handler(403, page(403, "You do not have access to this page."))
    app.register_error_handler(404, page(404, "This page does not exist or was moved."))
    app.register_error_handler(405, page(405, "That action is not allowed here."))
    app.register_error_handler(500, page(500, "Something went wrong on our side. Nothing was saved."))


def _register_template_helpers(app: Flask) -> None:
    def asset(filename: str) -> str:
        """Static URL with the file's modification time, so browsers never use a stale cached copy."""
        try:
            version = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
        except OSError:
            version = 0
        return url_for("static", filename=filename, v=version)

    @app.context_processor
    def inject_globals():
        unread, projects = 0, []
        if current_user.is_authenticated:
            unread = activity_service.unread_count(current_user)
            projects = project_service.projects_for(current_user)
        return {"unread_notifications": unread, "sidebar_projects": projects, "today": date.today(),
                "asset": asset}

    @app.template_filter("timeago")
    def timeago(value: datetime | None) -> str:
        if value is None:
            return ""
        seconds = int((utcnow() - value).total_seconds())
        if seconds < 60:
            return "just now"
        for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
            if seconds >= size:
                amount = seconds // size
                if unit == "d" and amount > 30:
                    return f"{short_date(value)}, {value.year}"
                return f"{amount}{unit} ago"
        return "just now"

    @app.template_filter("mentions")
    def highlight_mentions(text: str, project: Project) -> Markup:
        """Escape user text and highlight what mentions a member of ``project`` (safe against XSS)."""
        text, parts, last = text or "", [], 0
        for start, end, _members in mention_spans(project, text):
            parts += [escape(text[last:start]), Markup('<span class="mention">'), escape(text[start:end]),
                      Markup("</span>")]
            last = end
        parts.append(escape(text[last:]))
        return Markup("").join(parts)

    @app.template_filter("shortdate")
    def shortdate(value) -> str:
        """"Dec 6" for a date (or time) of this year, "Dec 6, 2027" for one of another year."""
        if not value:
            return ""
        return short_date(value) if value.year == date.today().year else f"{short_date(value)}, {value.year}"

    app.add_template_filter(story_points, "points")

    @app.template_filter("on_color")
    def on_color(background: str) -> str:
        """The colour for text on ``background`` ("#rrggbb"), such as an avatar's initials: white, or black where
        black contrasts more. One of the two contrasts at least 4.58:1 with any colour, so the text always meets
        WCAG AA's 4.5:1 for small text."""
        luminance = _relative_luminance(background)
        # White contrasts 1.05 / (L + 0.05) and black (L + 0.05) / 0.05: black wins above the crossover.
        return "#000000" if (luminance + 0.05) ** 2 > 1.05 * 0.05 else "#ffffff"


def _relative_luminance(color: str) -> float:
    """The relative luminance of the colour "#rrggbb", as WCAG defines it."""
    red, green, blue = (_linear(int(color[i:i + 2], 16) / 255) for i in (1, 3, 5))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _linear(channel: float) -> float:
    """An sRGB channel (0..1) without its gamma encoding."""
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
