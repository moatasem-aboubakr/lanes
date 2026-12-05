"""FR-01 Registration, FR-02 Authentication, FR-03 Profile, NFR-02 Security."""
import threading
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

import repositories
from models import User, utcnow
from services import auth_service
from services.errors import Conflict, PermissionDenied, ServiceError, ValidationError
from services.password_hasher import get_password_hasher
from conftest import PASSWORD, login


def test_register_creates_user_with_hashed_password(app):
    user = auth_service.register("Sara Ahmed", "Sara@Example.com", "Secret123")
    assert user.email == "sara@example.com"            # normalised
    assert user.password_hash != "Secret123"           # NFR-02: never plain text
    assert user.password_hash.startswith(("scrypt:", "pbkdf2:"))
    assert get_password_hasher().verify(user.password_hash, "Secret123")


def test_first_user_becomes_system_admin(make_user):
    first, second = make_user(), make_user()
    assert first.is_admin and not second.is_admin


@pytest.mark.parametrize("password", ["short1", "lettersonly", "12345678", "١٢٣٤٥٦٧٨", "letters²³"])
def test_weak_passwords_rejected(app, password):
    with pytest.raises(ValidationError):
        auth_service.register("Weak Pass", "weak@lanes.test", password)


@pytest.mark.parametrize("password", ["كلمةالسر2024", "Пароль2024", "κωδικός2024", "éàüçéàüç12", "password١٢٣"])
def test_letters_and_digits_of_every_script_count(app, password):
    """Regression: only A-Z counted as a letter, so an Arabic, Cyrillic or Greek password with digits was
    refused as having no letter."""
    auth_service.validate_password(password)


def test_duplicate_email_rejected(make_user):
    make_user(email="dup@lanes.test")
    with pytest.raises(Conflict):
        auth_service.register("Other", "DUP@lanes.test", PASSWORD)


def test_invalid_email_and_mismatched_confirm(app):
    with pytest.raises(ValidationError):
        auth_service.register("Name", "not-an-email", PASSWORD)
    with pytest.raises(ValidationError):
        auth_service.register("Name", "ok@lanes.test", PASSWORD, "Different123")


def test_login_logout_flow(client, owner):
    assert client.get("/home").status_code == 302          # protected
    response = login(client, owner.email)
    assert response.status_code == 302 and response.headers["Location"].endswith("/home")
    assert client.get("/home").status_code == 200
    client.post("/logout")
    assert client.get("/home").status_code == 302


def test_wrong_password_gives_generic_error(client, owner):
    response = login(client, owner.email, "WrongPass1")
    assert response.status_code == 401
    assert b"Incorrect email or password" in response.data


def test_account_locks_after_five_failures(app, owner):
    for _ in range(5):
        with pytest.raises(ValidationError):
            auth_service.authenticate(owner.email, "WrongPass1")
    with pytest.raises(PermissionDenied):
        auth_service.authenticate(owner.email, PASSWORD)   # locked even with correct password


def test_deactivated_user_cannot_login(app, owner):
    owner.is_active_account = False
    with pytest.raises(PermissionDenied):
        auth_service.authenticate(owner.email, PASSWORD)


def test_parallel_wrong_passwords_never_get_more_than_the_allowed_attempts(file_app, monkeypatch):
    """Regression: concurrent sign-ins each wrote failed_login_count = old + 1 from the value they had read,
    so a burst of wrong passwords was checked in full and left the account unlocked."""
    attempts = auth_service.MAX_FAILED_LOGINS + 3
    with file_app.app_context():
        auth_service.register("Race Victim", "victim@lanes.test", PASSWORD)
    hasher = file_app.extensions["password_hasher"]
    all_checking = threading.Barrier(attempts, timeout=10)
    verify = hasher.verify

    def verify_together(password_hash, password):  # every request is inside its password check at once
        all_checking.wait()
        return verify(password_hash, password)

    monkeypatch.setattr(hasher, "verify", verify_together)
    answers = []

    def attempt(number):  # one request: an app context, and so a database session, of its own
        with file_app.app_context():
            try:
                auth_service.authenticate("victim@lanes.test", f"Wrong{number}pass")
            except ServiceError as error:
                answers.append(error.message)

    threads = [threading.Thread(target=attempt, args=(number,)) for number in range(attempts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    monkeypatch.setattr(hasher, "verify", verify)
    refused = [answer for answer in answers if answer != "Incorrect email or password."]
    assert len(answers) == attempts and len(refused) == attempts - auth_service.MAX_FAILED_LOGINS
    assert all(answer.startswith("Too many failed attempts") for answer in refused)
    with file_app.app_context(), pytest.raises(PermissionDenied, match="Too many failed attempts"):
        auth_service.authenticate("victim@lanes.test", PASSWORD)  # locked, even for the correct password


def test_a_lock_set_while_the_correct_password_is_checked_wins(app, owner, monkeypatch):
    """UC-03 "even with the right password": when a concurrent request's wrong password locks the account
    while this request checks the correct one, this request does not sign in either."""
    hasher = get_password_hasher()
    verify = hasher.verify

    def verify_while_another_request_locks(password_hash, password):
        with repositories.transaction():
            repositories.users.lock(owner, utcnow() + timedelta(minutes=auth_service.LOCKOUT_MINUTES))
        return verify(password_hash, password)

    monkeypatch.setattr(hasher, "verify", verify_while_another_request_locks)
    with pytest.raises(PermissionDenied, match="Too many failed attempts"):
        auth_service.authenticate(owner.email, PASSWORD)
    assert owner.locked_until is not None


def test_a_refusal_never_names_more_minutes_than_the_lock_lasts(app, owner, monkeypatch):
    """A concurrent request that locked the account started after this one, so the minutes left were counted from
    this request's earlier start: "Try again in 6 minute(s)" for a lock of five minutes (FR-02)."""
    start = utcnow()
    now = [start]
    monkeypatch.setattr(auth_service, "utcnow", lambda: now[0])
    hasher = get_password_hasher()
    verify = hasher.verify

    def verify_while_a_later_request_locks(password_hash, password):
        now[0] = start + timedelta(seconds=2)
        with repositories.transaction():
            repositories.users.lock(owner, now[0] + timedelta(minutes=auth_service.LOCKOUT_MINUTES))
        return verify(password_hash, password)

    monkeypatch.setattr(hasher, "verify", verify_while_a_later_request_locks)
    with pytest.raises(PermissionDenied, match=r"Try again in 5 minute\(s\)\."):
        auth_service.authenticate(owner.email, PASSWORD)
    monkeypatch.setattr(hasher, "verify", verify)
    now[0] = owner.locked_until - timedelta(seconds=61)  # whole minutes, rounded up
    with pytest.raises(PermissionDenied, match=r"Try again in 2 minute\(s\)\."):
        auth_service.authenticate(owner.email, PASSWORD)


def test_an_attempt_that_never_finished_cannot_lock_the_account_for_good(app, owner, monkeypatch):
    """The request with the 5th wrong password ended before it locked the account (the server was restarted, or
    the lock's UPDATE failed). The count stayed at 5 without a lock, so every later attempt counted 6, 7, ... and
    was refused, the correct password included, for good. Now the next attempt sets the missing lock."""
    for _ in range(auth_service.MAX_FAILED_LOGINS - 1):
        with pytest.raises(ValidationError):
            auth_service.authenticate(owner.email, "WrongPass1")

    def server_stopped(*_args):
        raise RuntimeError("The server stopped before the lock was written.")

    monkeypatch.setattr(repositories.users, "lock", server_stopped)
    with pytest.raises(RuntimeError):
        auth_service.authenticate(owner.email, "WrongPass1")
    monkeypatch.undo()
    assert (owner.failed_login_count, owner.locked_until) == (auth_service.MAX_FAILED_LOGINS, None)
    with pytest.raises(PermissionDenied, match=r"Try again in 5 minute\(s\)\."):
        auth_service.authenticate(owner.email, PASSWORD)        # the lock that was missing starts now
    later = utcnow() + timedelta(minutes=auth_service.LOCKOUT_MINUTES, seconds=1)
    monkeypatch.setattr(auth_service, "utcnow", lambda: later)
    assert auth_service.authenticate(owner.email, PASSWORD) is owner
    assert (owner.failed_login_count, owner.locked_until) == (0, None)


def test_wrong_current_passwords_count_towards_the_lockout(logged_in, owner):
    """Regression: the change-password form allowed unlimited guesses of the current password."""
    wrong = {"current": "WrongPass1", "new": "NewPass123", "confirm": "NewPass123"}
    for _ in range(auth_service.MAX_FAILED_LOGINS):
        logged_in.post("/profile/password", data=wrong)
    response = logged_in.post("/profile/password", data={**wrong, "current": PASSWORD}, follow_redirects=True)
    assert "Too many failed attempts" in response.get_data(as_text=True)    # the form refuses while locked
    assert get_password_hasher().verify(owner.password_hash, PASSWORD)      # and nothing changed
    with pytest.raises(PermissionDenied, match="Too many failed attempts"):
        auth_service.authenticate(owner.email, PASSWORD)                    # the same lock as the sign-in form


def test_open_redirect_blocked(client, owner):
    response = client.post("/login?next=https://evil.example/", data={"email": owner.email, "password": PASSWORD})
    assert response.headers["Location"].endswith("/home")


@pytest.mark.parametrize("target", ["//evil.example/", "/\\evil.example/", "/\t/evil.example/", "/logout",
                                    "/tasks/1/comments", "/no-such-page"])
def test_sign_in_only_returns_to_pages_of_this_site(client, owner, target):
    """Regression: browsers read "/\\host" and "/<tab>/host" as another site, and a POST-only URL such as
    /logout showed the 405 page right after signing in."""
    response = client.post("/login", query_string={"next": target}, data={"email": owner.email, "password": PASSWORD})
    assert response.headers["Location"] == "/home"


def _next_of(response) -> list[str]:
    """The ``next`` parameter of the sign-in page a response redirects to."""
    location = urlsplit(response.headers["Location"])
    assert location.path == "/login"
    return parse_qs(location.query).get("next", [])


def test_a_stale_form_sends_the_user_back_to_its_page_after_signing_in(client, project, owner):
    """Regression: a form submitted from a tab that was signed out elsewhere put its POST-only URL into ``next``,
    so signing in ended on the 405 page."""
    page = f"/projects/{project.id}?task=1"
    stale = client.post("/logout", headers={"Referer": f"http://localhost{page}"})
    assert _next_of(stale) == [page]
    response = client.post(stale.headers["Location"], data={"email": owner.email, "password": PASSWORD})
    assert response.headers["Location"] == page
    client.post("/logout")
    for referrer in ({}, {"Referer": "https://evil.example/projects/1"}):
        assert _next_of(client.post("/tasks/1/comments", data={"body": "Hi"}, headers=referrer)) == []
    assert _next_of(client.get("/search?q=First")) == ["/search?q=First"]


def test_register_via_http(client):
    response = client.post("/register", data={"name": "New Person", "email": "new@lanes.test",
                                              "password": PASSWORD, "confirm": PASSWORD})
    assert response.status_code == 302
    assert User.query.filter_by(email="new@lanes.test").first() is not None


def test_registration_starts_a_lasting_session_like_sign_in(client):
    """Regression: the session started by registering was not permanent, so it ended 8 hours after it was last
    written (or when the browser closed) instead of after 8 hours without activity."""
    client.post("/register", data={"name": "New Person", "email": "new@lanes.test",
                                   "password": PASSWORD, "confirm": PASSWORD})
    with client.session_transaction() as session:
        assert "_user_id" in session and session.permanent


def test_registration_records_the_sign_in(client, make_user):
    """Regression: registering signs the user in (FR-01), yet the admin list showed "Never" as last sign-in."""
    admin = make_user("Ada Admin", "ada@lanes.test")
    client.post("/register", data={"name": "Carol New", "email": "carol@lanes.test",
                                   "password": PASSWORD, "confirm": PASSWORD})
    assert User.query.filter_by(email="carol@lanes.test").one().last_login_at is not None
    client.post("/logout")
    login(client, admin.email)
    assert "Never" not in client.get("/admin").get_data(as_text=True)


def test_profile_update_and_password_change(app, owner):
    auth_service.update_profile(owner, "Olivia O.", "#2f8a5b")
    assert owner.name == "Olivia O." and owner.avatar_color == "#2f8a5b"
    with pytest.raises(ValidationError):
        auth_service.change_password(owner, "WrongPass1", "NewPass123", "NewPass123")
    auth_service.change_password(owner, PASSWORD, "NewPass123", "NewPass123")
    assert auth_service.authenticate(owner.email, "NewPass123") is owner
