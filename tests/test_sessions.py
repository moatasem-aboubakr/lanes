"""FR-02, FR-03 and FR-22 sessions: signing out, changing the password and deactivation end a user's sessions
on the server, so copied session and remember-me cookies stop working, and no sign-in
lasts longer than the 14 days of "Keep me signed in", whatever cookie a browser still sends."""
import time

import pytest

from services import admin_service, auth_service
from conftest import PASSWORD, login

DAY = 24 * 60 * 60
LIFETIME_DAYS = 14  # REMEMBER_COOKIE_DURATION


@pytest.fixture()
def clock(monkeypatch):
    """Moves the server's clock (time.time, which signs the cookies and stamps each sign-in) ``days`` ahead."""
    real = time.time
    return lambda days: monkeypatch.setattr(time, "time", lambda: real() + days * DAY)


def _sign_in(client, user, remember=True) -> dict[str, str]:
    """Sign in through the form; returns the cookies that a thief could copy from this browser."""
    response = client.post("/login", data={"email": user.email, "password": PASSWORD,
                                           "remember": "1" if remember else ""})
    assert response.status_code == 302
    return {name: client.get_cookie(name).value for name in ("session", "remember_token")
            if client.get_cookie(name) is not None}


def _replay(thief, name: str, value: str) -> int:
    """GET /home from the browser ``thief`` that holds nothing but the copied cookie ``name``."""
    thief.set_cookie(name, value)
    return thief.get("/home").status_code


def test_copied_cookies_work_while_the_session_lasts(browser, owner):
    laptop = browser()
    copied = _sign_in(laptop, owner)
    assert set(copied) == {"session", "remember_token"}
    remember = laptop.get_cookie("remember_token")
    assert remember.http_only and remember.same_site == "Lax"                     # like the session cookie
    assert _replay(browser(), "session", copied["session"]) == 200
    assert _replay(browser(), "remember_token", copied["remember_token"]) == 200   # "Keep me signed in"


def test_signing_out_ends_every_session_of_the_user(browser, owner):
    """Regression: Sign out only deleted this browser's cookies; copies of them kept working."""
    laptop, phone = browser(), browser()
    copied = _sign_in(laptop, owner)
    _sign_in(phone, owner, remember=False)
    laptop.post("/logout")
    assert laptop.get("/home").status_code == 302
    assert _replay(browser(), "session", copied["session"]) == 302
    assert _replay(browser(), "remember_token", copied["remember_token"]) == 302
    assert phone.get("/home").status_code == 302
    assert login(laptop, owner.email).status_code == 302 and laptop.get("/home").status_code == 200


def test_changing_the_password_ends_the_other_sessions_but_not_this_one(browser, owner):
    """Regression: after a password change, a copied remember-me cookie still signed the thief in."""
    laptop, phone = browser(), browser()
    copied = _sign_in(laptop, owner)
    _sign_in(phone, owner, remember=False)
    response = laptop.post("/profile/password", data={"current": PASSWORD, "new": "NewPass123",
                                                      "confirm": "NewPass123"})
    assert response.status_code == 302
    assert laptop.get("/home").status_code == 200                    # this browser stays signed in...
    renewed = laptop.get_cookie("remember_token").value
    assert renewed != copied["remember_token"]                       # ...and remembered, with a new cookie
    assert _replay(browser(), "remember_token", renewed) == 200
    assert phone.get("/home").status_code == 302
    assert _replay(browser(), "session", copied["session"]) == 302
    assert _replay(browser(), "remember_token", copied["remember_token"]) == 302


def test_a_browser_that_is_not_remembered_gets_no_remember_cookie_on_password_change(browser, owner):
    laptop = browser()
    _sign_in(laptop, owner, remember=False)
    laptop.post("/profile/password", data={"current": PASSWORD, "new": "NewPass123", "confirm": "NewPass123"})
    assert laptop.get("/home").status_code == 200 and laptop.get_cookie("remember_token") is None


def test_deactivation_signs_the_user_out_and_reactivation_needs_a_new_sign_in(browser, make_user):
    """Regression: deactivation only suspended the session; reactivating the account brought it back."""
    admin, bob = make_user(), make_user()
    laptop = browser()
    copied = _sign_in(laptop, bob)
    admin_service.set_active(admin, bob.id, False)
    response = laptop.get("/home")
    assert response.status_code == 302 and response.headers["Location"].startswith("/login")
    with laptop.session_transaction() as session:
        assert "_user_id" not in session                             # signed out on the next request (FR-22)
    assert laptop.get_cookie("remember_token") is None
    admin_service.set_active(admin, bob.id, True)
    assert laptop.get("/home").status_code == 302
    assert _replay(browser(), "session", copied["session"]) == 302
    assert _replay(browser(), "remember_token", copied["remember_token"]) == 302
    assert login(laptop, bob.email).status_code == 302 and laptop.get("/home").status_code == 200


def test_ending_one_users_sessions_leaves_everyone_else_signed_in(browser, make_user):
    admin, bob, carol = make_user(), make_user(), make_user()
    admin_laptop, bob_laptop = browser(), browser()
    _sign_in(admin_laptop, admin)
    _sign_in(bob_laptop, bob)
    bob_laptop.post("/logout")
    admin_service.set_active(admin, carol.id, False)
    assert admin_laptop.get("/home").status_code == 200


def test_keep_me_signed_in_ends_after_14_days_also_for_a_copied_cookie(browser, owner, clock):
    """Regression: the remember-me cookie carried no time, and REMEMBER_COOKIE_DURATION only told the browser when
    to drop it, so a copy of it kept signing its holder in on day 15, 100 and later."""
    copied = _sign_in(browser(), owner)
    clock(LIFETIME_DAYS - 0.1)
    assert _replay(browser(), "remember_token", copied["remember_token"]) == 200
    clock(LIFETIME_DAYS + 0.1)
    assert _replay(browser(), "remember_token", copied["remember_token"]) == 302


def test_no_sign_in_lasts_longer_than_14_days_however_active_it_is(browser, owner, clock):
    """The session cookie is renewed by every request, so a browser in use every few hours, remembered or not,
    stayed signed in for good; the sign-in itself now ends after 14 days, and the browser is signed out."""
    laptop = browser()
    _sign_in(laptop, owner)
    for day in range(1, LIFETIME_DAYS):
        clock(day)
        assert laptop.get("/home").status_code == 200, day
    clock(LIFETIME_DAYS + 0.1)
    response = laptop.get("/home")
    assert response.status_code == 302 and response.headers["Location"].startswith("/login")
    assert laptop.get_cookie("remember_token") is None
    with laptop.session_transaction() as session:
        assert "_user_id" not in session


@pytest.mark.parametrize("session_id", [
    "{id}", "{id}:{version}", "{id}:{version}0:{now}", "{id}::{now}", ":{version}:{now}", "{id}:{version}:",
    "{id}:{version}:x", "{id}:{version}:1", "{id}:{version}:{expired}", "x:{version}:{now}",
    "99999999999999999999:{version}:{now}", ""])
def test_the_user_loader_accepts_only_a_current_session_id_of_a_recent_sign_in(owner, session_id):
    """A session id is "<user id>:<session version>:<sign-in time>". Ids of sessions from before session versions
    (the bare user id) or before sign-in times are refused like revoked ones, and so is a sign-in over 14 days old."""
    now = int(time.time())
    assert auth_service.user_for_session(owner.new_session_id()) is owner
    assert auth_service.user_for_session(f"{owner.get_id()}:{now - (LIFETIME_DAYS * DAY - 60)}") is owner
    session_id = session_id.format(id=owner.id, version=owner.session_version, now=now,
                                   expired=now - (LIFETIME_DAYS * DAY + 60))
    assert auth_service.user_for_session(session_id) is None
