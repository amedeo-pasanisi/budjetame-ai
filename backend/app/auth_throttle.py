"""The limits on the auth doors: how often a password may be guessed, an
Account registered and a reset email asked for. Without them `/auth/login`
is an unmetered password oracle and `/auth/forgot-password` a way to fill
anyone's mailbox.

Every limit is a count inside a sliding window, kept in memory per process
like the Assistant's `TurnWindow` (`app.assistant_bounds`): the app runs as
one process, and a restart only ever lets a few more attempts through. Two keys are counted: the email an attempt names, which is what
stops a patient guesser who changes address, and the address it comes
from, which is what stops one who changes email. The address is the peer
uvicorn reports; behind Caddy that is the visitor's only because the
backend image starts uvicorn with `--forwarded-allow-ips` (see
`backend/Dockerfile`) — without it every visitor shares the proxy's
address, which is why the per-address limits are far looser than the
per-email ones.

The per-email limit on wrong passwords can be used up by anyone who knows
the email, which keeps its owner out for the window too. That is the price
of not letting a guesser who changes address go on forever; the owner's
way past it is a reset email (a reset clears the count), or Google.

A handler asks the throttle and lets `TooManyAttempts` go: the app answers
it 429 with `Retry-After` (`too_many_attempts_handler`). Overridable
through `create_app(auth_throttle=...)` for tests.
"""

import math
import threading
from collections import deque
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

from app.assistant_seam import Clock
from app.config import settings

LOGIN_WINDOW_SECONDS = 15 * 60.0
HOUR_SECONDS = 3600.0

# How often the keys whose attempts have all aged out are dropped: a key
# nobody asks about again would otherwise stay until the restart, and
# naming a million emails once each would grow the table without bound.
_SWEEP_EVERY_SECONDS = 60.0


@dataclass(frozen=True)
class AuthLimits:
    """Wrong passwords per email and per address in fifteen minutes;
    registrations per address, reset emails per email and reset requests
    per address in an hour. Production reads them from settings."""

    login_failures_per_email: int
    login_failures_per_address: int
    registrations_per_address: int
    reset_emails_per_email: int
    reset_requests_per_address: int

    @classmethod
    def from_settings(cls) -> "AuthLimits":
        return cls(
            login_failures_per_email=settings.auth_login_failures_per_email,
            login_failures_per_address=settings.auth_login_failures_per_address,
            registrations_per_address=settings.auth_registrations_per_address,
            reset_emails_per_email=settings.auth_reset_emails_per_email,
            reset_requests_per_address=settings.auth_reset_requests_per_address,
        )


class TooManyAttempts(Exception):
    """A limit is reached; `wait_seconds` is when the oldest counted
    attempt ages out — the `Retry-After` of the 429."""

    def __init__(self, wait_seconds: float) -> None:
        super().__init__("Too many attempts")
        self.wait_seconds = max(1, math.ceil(wait_seconds))


async def too_many_attempts_handler(request: Request, exc: Exception) -> JSONResponse:
    """A limit reached at an auth door is a 429 that says when to come
    back, whichever door it was."""
    assert isinstance(exc, TooManyAttempts)
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many attempts. Try again later."},
        headers={"Retry-After": str(exc.wait_seconds)},
    )


class _Windows:
    """Sliding windows of event times, one per key. No key outlives its
    last event by much more than an hour, the longest window."""

    def __init__(self) -> None:
        self._events: dict[tuple[str, str], deque[float]] = {}
        self._swept_at = 0.0

    def wait(
        self, key: tuple[str, str], *, now: float, span: float, limit: int
    ) -> float | None:
        """None while `key` is under `limit`, else the seconds until it is."""
        events = self._events.get(key)
        if events is None:
            return None
        while events and now - events[0] >= span:
            events.popleft()
        if not events:
            del self._events[key]
            return None
        if len(events) >= limit:
            return span - (now - events[0])
        return None

    def record(self, key: tuple[str, str], *, now: float) -> None:
        if now - self._swept_at >= _SWEEP_EVERY_SECONDS:
            self._swept_at = now
            # Every window is at most an hour: anything older is spent.
            for stale in [
                k for k, events in self._events.items() if now - events[-1] >= HOUR_SECONDS
            ]:
                del self._events[stale]
        self._events.setdefault(key, deque()).append(now)

    def forget(self, key: tuple[str, str]) -> None:
        self._events.pop(key, None)


class AuthThrottle:
    """What one app counts auth attempts with. Built once by `create_app`,
    asked by the handlers of `app.auth`."""

    def __init__(self, limits: AuthLimits, clock: Clock) -> None:
        self._limits = limits
        self._clock = clock
        self._windows = _Windows()
        self._lock = threading.Lock()  # sync routes run on a thread pool

    def check_login(self, email: str, address: str) -> None:
        """Raise `TooManyAttempts` when the email or the address has used
        up its wrong passwords. Asked before the password is looked at:
        past the limit a right password is refused like a wrong one, or
        the refusal itself would tell them apart."""
        now = self._clock.monotonic()
        with self._lock:
            waits = [
                self._windows.wait(
                    ("login-email", email),
                    now=now,
                    span=LOGIN_WINDOW_SECONDS,
                    limit=self._limits.login_failures_per_email,
                ),
                self._windows.wait(
                    ("login-address", address),
                    now=now,
                    span=LOGIN_WINDOW_SECONDS,
                    limit=self._limits.login_failures_per_address,
                ),
            ]
        blocked = [wait for wait in waits if wait is not None]
        if blocked:
            raise TooManyAttempts(max(blocked))

    def login_failed(self, email: str, address: str) -> None:
        now = self._clock.monotonic()
        with self._lock:
            self._windows.record(("login-email", email), now=now)
            self._windows.record(("login-address", address), now=now)

    def login_succeeded(self, email: str) -> None:
        """The owner is in: their own earlier typos stop counting."""
        with self._lock:
            self._windows.forget(("login-email", email))

    def _admit(self, key: tuple[str, str], *, limit: int) -> float | None:
        """Count one more hourly event for `key`, or return the wait when
        it is at its limit (a refused event is not counted)."""
        now = self._clock.monotonic()
        with self._lock:
            wait = self._windows.wait(key, now=now, span=HOUR_SECONDS, limit=limit)
            if wait is None:
                self._windows.record(key, now=now)
            return wait

    def admit_registration(self, address: str) -> None:
        """Count a registration from `address`, or raise `TooManyAttempts`."""
        wait = self._admit(
            ("register-address", address), limit=self._limits.registrations_per_address
        )
        if wait is not None:
            raise TooManyAttempts(wait)

    def admit_reset_request(self, address: str) -> None:
        """Count a reset request from `address`, or raise `TooManyAttempts`.
        Counted whatever email it names, so the refusal says nothing about
        any email."""
        wait = self._admit(
            ("reset-address", address), limit=self._limits.reset_requests_per_address
        )
        if wait is not None:
            raise TooManyAttempts(wait)

    def admit_reset_email(self, email: str) -> bool:
        """Whether one more reset email may go to `email` this hour. The
        caller answers the same either way."""
        return (
            self._admit(("reset-email", email), limit=self._limits.reset_emails_per_email)
            is None
        )
