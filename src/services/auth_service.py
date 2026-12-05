"""Accounts: registration, authentication, sessions, profile (FR-01, FR-02, FR-03)."""
import math
import re
import time
from datetime import timedelta

from flask import current_app

import repositories
from models import AVATAR_COLORS, User, utcnow
from repositories import transaction
from .errors import Conflict, PermissionDenied, ValidationError
from .parsing import parse_id
from .password_hasher import get_password_hasher

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 5
EMAIL_TAKEN = "An account with this email already exists."
WRONG_CREDENTIALS = "Incorrect email or password."


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_password(password: str) -> None:
    """FR-01: at least 8 characters, with a letter and a digit of any script (Arabic, Cyrillic, Greek, ...)."""
    password = password or ""
    if len(password) < 8:
        raise ValidationError("Password must be at least 8 characters.")
    if not any(char.isalpha() for char in password) or not any(char.isdecimal() for char in password):
        raise ValidationError("Password must contain at least one letter and one number.")


def validate_name(name: str) -> str:
    name = (name or "").strip()
    if not 2 <= len(name) <= 80:
        raise ValidationError("Name must be between 2 and 80 characters.")
    return name


def register(name: str, email: str, password: str, confirm: str | None = None) -> User:
    name = validate_name(name)
    email = normalize_email(email)
    if not EMAIL_RE.match(email) or len(email) > 120:
        raise ValidationError("Enter a valid email address.")
    validate_password(password)
    if confirm is not None and password != confirm:
        raise ValidationError("Passwords do not match.")
    if repositories.users.get_by_email(email):
        raise Conflict(EMAIL_TAKEN)

    password_hash = get_password_hasher().hash(password)  # NFR-02: never store plain text
    with transaction():
        existing = repositories.users.count()
        user = repositories.users.add(User(
            name=name, email=email, password_hash=password_hash,
            avatar_color=AVATAR_COLORS[(existing + 1) % len(AVATAR_COLORS)],
            is_admin=existing == 0,  # the very first account becomes the system administrator (FR-22)
            last_login_at=utcnow()))  # registering signs the user in (FR-01), which is their first sign-in
        try:
            repositories.flush()
        except repositories.DuplicateError:  # registered by a concurrent request since the check above
            raise Conflict(EMAIL_TAKEN) from None
    return user


def authenticate(email: str, password: str) -> User:
    """Return the user or raise (FR-02). Locks the account after repeated failures (UC-03).

    Every attempt costs exactly one password check, against a dummy hash when the e-mail
    is unknown, so the response time does not reveal which check failed.
    """
    user = repositories.users.get_by_email(normalize_email(email))
    if user is None:
        hasher = get_password_hasher()
        hasher.verify(hasher.dummy_hash, password)
        raise ValidationError(WRONG_CREDENTIALS)
    if not _check_password(user, password):
        raise ValidationError(WRONG_CREDENTIALS)
    if not user.is_active_account:
        raise PermissionDenied("This account has been deactivated. Contact an administrator.")
    with transaction():
        user.touch_login()
    return user


def _check_password(user: User, password: str) -> bool:
    """Whether ``password`` is the user's, under the lockout that sign-in and password change share (FR-02,
    UC-03): MAX_FAILED_LOGINS wrong passwords in a row lock the account for LOCKOUT_MINUTES.

    Each check first claims one of the allowed attempts with a single UPDATE and commits it before hashing:
    concurrent requests see the claim, so together they can never check more passwords than allowed, and a
    failure stays counted when the error handler rolls the request back. A claim beyond the allowed attempts
    locks the account in the same commit: the request holding the last allowed attempt may never lock it (the
    server may stop while it hashes), and its count must not refuse every later attempt for good. A refused
    attempt still costs one hash check, like every other one. Raises PermissionDenied while the account is locked.
    """
    now = utcnow()
    with transaction():
        attempt = repositories.users.claim_password_attempt(user, now)
        if attempt is not None and attempt > MAX_FAILED_LOGINS:
            repositories.users.lock(user, now + timedelta(minutes=LOCKOUT_MINUTES))
    correct = get_password_hasher().verify(user.password_hash, password)
    if attempt is None or attempt > MAX_FAILED_LOGINS:
        raise _locked(user)
    if not correct:
        if attempt == MAX_FAILED_LOGINS:  # the last allowed attempt failed
            with transaction():
                repositories.users.lock(user, now + timedelta(minutes=LOCKOUT_MINUTES))
        return False
    with transaction():
        restarted = repositories.users.restart_password_attempts(user, now)
    if not restarted:  # a concurrent attempt used the last try and locked the account meanwhile
        raise _locked(user)
    return True


def _locked(user: User) -> PermissionDenied:
    """UC-03: the refusal while the account is locked, with the minutes the lock still lasts from now, rounded up.

    A lock that a concurrent request set began after this request did, so it is measured from the current time,
    never from the request's start: the answer never names more than LOCKOUT_MINUTES.
    """
    remaining = (user.locked_until - utcnow()).total_seconds() if user.locked_until else 0
    minutes = max(1, math.ceil(remaining / 60))
    return PermissionDenied(f"Too many failed attempts. Try again in {minutes} minute(s).")


def user_for_session(session_id: str) -> User | None:
    """The user a session or remember-me cookie belongs to, or None once it has ended (Flask-Login's user loader).

    ``session_id`` is what ``User.new_session_id`` gave at sign-in: the user's session version and the time of the
    sign-in. It ends when the session version changes (signing out, a password change, deactivation), and at the
    latest REMEMBER_COOKIE_DURATION after the sign-in, the 14 days of "Keep me signed in" (FR-02): the server
    refuses it then, also from a copied cookie that a browser would have dropped.
    """
    identity, _, signed_in_at = session_id.rpartition(":")
    user_id = parse_id(identity.partition(":")[0])
    user = repositories.users.get(user_id) if user_id is not None else None
    if user is None or user.get_id() != identity or not _within_lifetime(signed_in_at):
        return None
    return user


def _within_lifetime(signed_in_at: str) -> bool:
    """Whether a sign-in at ``signed_in_at`` (seconds since the epoch, as text) is younger than
    REMEMBER_COOKIE_DURATION, the longest a sign-in lasts. A session id without that time is from an older version."""
    try:
        age = time.time() - int(signed_in_at)
    except ValueError:
        return False
    return age <= current_app.config["REMEMBER_COOKIE_DURATION"].total_seconds()


def sign_out(user: User) -> None:
    """End every session of ``user`` on every device, copied session and remember-me cookies included (FR-02)."""
    with transaction():
        repositories.users.end_sessions(user)


def update_profile(user: User, name: str, avatar_color: str) -> User:
    name = validate_name(name)
    with transaction():
        user.name = name
        if avatar_color in AVATAR_COLORS:
            user.avatar_color = avatar_color
    return user


def change_password(user: User, current: str, new: str, confirm: str) -> None:
    """FR-03: needs the current password, checked under the sign-in lockout. Ends every session of the user,
    so the caller signs the current browser in again."""
    if not _check_password(user, current):
        raise ValidationError("Current password is incorrect.")
    validate_password(new)
    if new != confirm:
        raise ValidationError("New passwords do not match.")
    password_hash = get_password_hasher().hash(new)
    with transaction():
        user.password_hash = password_hash
        repositories.users.end_sessions(user)
