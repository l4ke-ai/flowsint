"""Limits how many times a password can be tried.

The counters are in Redis, for all the processes of the API. By the account and the
address together, so that a stranger cannot lock the owner out. By the address alone
the limit is higher: users behind one proxy may share it.
"""

import hashlib
import logging
import os
from functools import lru_cache
from typing import Optional

import redis

logger = logging.getLogger(__name__)

WINDOW_S = 15 * 60
MAX_PER_ACCOUNT = 10
MAX_PER_ADDRESS = 100


class TooManyAttempts(Exception):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__("Too many attempts to sign in. Try again in 15 minutes.")
        self.retry_after_s = retry_after_s


@lru_cache(maxsize=1)
def _redis() -> redis.Redis:
    client: redis.Redis = redis.from_url(
        os.environ["REDIS_URL"], socket_timeout=2, socket_connect_timeout=2
    )
    return client


class LoginAttempt:
    """One attempt. It counts from the start, so parallel ones do not get around."""

    def __init__(self, email: str, address: Optional[str]) -> None:
        address = address or "unknown"
        account = hashlib.sha256(f"{address}\n{email.strip().lower()}".encode())
        self._account_key = f"login:account:{account.hexdigest()}"
        self._address_key = f"login:address:{address}"

    def begin(self) -> None:
        """Raises TooManyAttempts."""
        limits = {
            self._account_key: MAX_PER_ACCOUNT,
            self._address_key: MAX_PER_ADDRESS,
        }
        try:
            with _redis().pipeline() as pipe:
                for key in limits:
                    pipe.set(key, 0, ex=WINDOW_S, nx=True)
                    pipe.incr(key)
                    pipe.ttl(key)
                answers = pipe.execute()
        except redis.RedisError as e:
            # Without Redis nothing can be launched, but the data can be read
            logger.warning("Attempts to sign in are not limited: %s", e)
            return
        waits = [
            max(ttl, 1)
            for limit, count, ttl in zip(limits.values(), answers[1::3], answers[2::3])
            if count > limit
        ]
        if waits:
            raise TooManyAttempts(max(waits))

    def succeed(self) -> None:
        """The password is right: the attempts before it were mistakes."""
        try:
            with _redis().pipeline() as pipe:
                pipe.delete(self._account_key)
                # A counter that has just expired would come back without a term
                pipe.set(self._address_key, 1, ex=WINDOW_S, nx=True)
                pipe.decr(self._address_key)
                pipe.execute()
        except redis.RedisError:
            pass
