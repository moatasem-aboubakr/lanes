"""System status for the deployment platform's health check (GET /healthz)."""
import repositories


def health() -> bool:
    """True when the database answers; the health check reports the app unavailable otherwise."""
    return repositories.ping()
