"""Who may sign in, how often, and how long the token is good."""

import fnmatch

import pytest
import redis

from flowsint_core.core import login_limit
from flowsint_core.core.auth import create_access_token
from flowsint_core.core.models import Profile

EMAIL, PASSWORD = "analyst@example.com", "invented-password-1"


class Pipeline:
    """As much of Redis as the limit needs. Nothing expires."""

    def __init__(self, data):
        self.data, self.answers = data, []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def set(self, key, value, ex, nx):
        assert nx and ex == login_limit.WINDOW_S
        self.data.setdefault(key, value)
        self.answers.append(True)

    def incr(self, key):
        self.data[key] += 1
        self.answers.append(self.data[key])

    def decr(self, key):
        self.data[key] -= 1

    def ttl(self, key):
        self.answers.append(600)

    def delete(self, key):
        self.data.pop(key, None)

    def execute(self):
        return self.answers


@pytest.fixture
def counters(monkeypatch):
    data = {}

    class Redis:
        def pipeline(self):
            return Pipeline(data)

    monkeypatch.setattr(login_limit, "_redis", lambda: Redis())
    return data


@pytest.fixture
def user(client, counters):
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})


def sign_in(client, password=PASSWORD, email=EMAIL, address="192.0.2.1"):
    return client.post(
        "/api/auth/token",
        data={"username": email, "password": password},
        headers={"X-Real-IP": address},
    )


def me(client, token):
    return client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    ).status_code


def test_password_cannot_be_tried_for_ever(client, user):
    for _ in range(login_limit.MAX_PER_ACCOUNT):
        assert sign_in(client, "wrong").status_code == 400

    refused = sign_in(client)

    assert (refused.status_code, refused.headers["Retry-After"]) == (429, "600")
    # The case and the spaces do not make another account of it
    assert sign_in(client, email=EMAIL.upper()).status_code == 429
    # The owner is not locked out by a stranger
    assert sign_in(client, address="192.0.2.2").status_code == 200


def test_one_address_cannot_try_many_accounts(client, user, monkeypatch):
    monkeypatch.setattr(login_limit, "MAX_PER_ADDRESS", 3)
    for n in range(3):
        assert sign_in(client, email=f"{n}@example.com").status_code == 400

    assert sign_in(client).status_code == 429
    assert sign_in(client, address="192.0.2.2").status_code == 200


def test_right_password_forgives_the_mistakes(client, user, counters):
    for _ in range(3):
        for _ in range(login_limit.MAX_PER_ACCOUNT - 1):
            sign_in(client, "wrong")
        assert sign_in(client).status_code == 200

    assert not fnmatch.filter(counters, "login:account:*")


def test_counters_do_not_name_the_account(client, user, counters):
    sign_in(client, "wrong")
    assert counters and not any(EMAIL in key for key in counters)


def test_sign_in_works_without_redis(client, user, monkeypatch):
    class Down:
        def pipeline(self):
            raise redis.ConnectionError("no Redis")

    monkeypatch.setattr(login_limit, "_redis", lambda: Down())

    assert sign_in(client).status_code == 200
    assert sign_in(client, "wrong").status_code == 400


def test_sign_out_everywhere(client, user):
    tokens = [sign_in(client).json()["access_token"] for _ in range(2)]
    assert [me(client, token) for token in tokens] == [200, 200]

    response = client.post(
        "/api/auth/sign-out-everywhere",
        headers={"Authorization": f"Bearer {tokens[0]}"},
    )

    assert response.status_code == 204
    assert [me(client, token) for token in tokens] == [401, 401]
    assert me(client, sign_in(client).json()["access_token"]) == 200


def test_token_of_an_older_version_is_good_until_it_is_revoked(
    client, user, db_session
):
    old = create_access_token({"sub": EMAIL})
    assert me(client, old) == 200

    db_session.query(Profile).update({"token_version": 1})
    db_session.commit()

    assert me(client, old) == 401


def test_account_that_is_not_active(client, user, db_session):
    token = sign_in(client).json()["access_token"]
    db_session.query(Profile).update({"is_active": False})
    db_session.commit()

    assert me(client, token) == 401
    assert sign_in(client).status_code == 400
