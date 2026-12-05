"""Where a response may send the browser next: pages of this site only (FR-02; NFR-02 "no open redirects"), and
whether it answers with JSON instead of a page."""
from urllib.parse import urlsplit

from flask import current_app, request
from werkzeug.exceptions import HTTPException


def wants_json() -> bool:
    """The API, and any request that prefers JSON, gets its answers (errors included) as JSON, not as pages."""
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def safe_next(target: str | None, fallback: str | None) -> str | None:
    """``target`` when it is a path of this site that a browser can open, otherwise ``fallback``.

    Refused are absolute and protocol-relative URLs ("//host"), backslashes (browsers read "/\\host" as
    "//host"), control and other invisible characters (browsers drop a tab or a newline, so "/<tab>/host"
    becomes "//host"), and paths that no page answers with GET, such as POST-only actions like /logout.
    """
    if not target or not target.startswith("/") or target.startswith("//"):
        return fallback
    if "\\" in target or not target.isprintable():
        return fallback
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not _is_page(parts.path):
        return fallback
    return target


def back_or(fallback: str | None) -> str | None:
    """The page the request came from (path and query) when it is a page of this site, otherwise ``fallback``."""
    scheme, host, path, query, _fragment = urlsplit(request.referrer or "")
    if scheme not in ("http", "https") or host != request.host:
        return fallback
    return safe_next(path + (f"?{query}" if query else ""), fallback)


def _is_page(path: str) -> bool:
    """True when a GET request for ``path`` reaches a view of this app."""
    try:
        current_app.create_url_adapter(request).match(path, method="GET")
    except HTTPException:  # no such page, a POST-only action, or a redirect to another URL
        return False
    return True
