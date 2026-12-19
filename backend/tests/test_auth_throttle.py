"""The limits on the auth doors: how often a password may be guessed, an
Account registered and a reset email asked for. Through the HTTP seam, with
the app's limits and clock replaced so a test reaches a limit in a few
requests and crosses a window without waiting."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth_throttle import AuthLimits, AuthThrottle
from app.main import create_app
from app.mailer import EmailMessage

from conftest import SEED_EMAIL, SEED_PASSWORD


class FakeClock:
    """Time that moves only when a test says so."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)


LIMITS = AuthLimits(
    login_failures_per_email=3,
    login_failures_per_address=5,
    registrations_per_address=2,
    reset_emails_per_email=2,
    reset_requests_per_address=4,
)


@pytest.fixture
async def throttled(
    database_url: str,
) -> AsyncIterator[tuple[AsyncClient, FakeClock, FakeMailer]]:
    clock = FakeClock()
    mailer = FakeMailer()
    app = create_app(
        database_url,
        seed_email=SEED_EMAIL,
        seed_password=SEED_PASSWORD,
        mailer=mailer,
        auth_throttle=AuthThrottle(LIMITS, clock),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, clock, mailer
    app.state.engine.dispose()


async def _register(client: AsyncClient, email: str, password: str = "hunter2-hunter2") -> None:
    response = await client.post("/auth/register", json={"email": email, "password": password})
    assert response.status_code == 200, response.text


async def _login(client: AsyncClient, email: str, password: str) -> int:
    response = await client.post("/auth/login", json={"email": email, "password": password})
    return response.status_code


async def test_login_stops_answering_after_too_many_wrong_passwords_for_one_email(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    """Three wrong guesses, and the fourth attempt is not looked at — not
    even with the right password, or the answer would say which it was."""
    client, _, _ = throttled
    email = "throttle-guessed@example.com"
    await _register(client, email)
    for _ in range(3):
        assert await _login(client, email, "a-wrong-guess") == 401

    blocked = await client.post(
        "/auth/login", json={"email": email, "password": "hunter2-hunter2"}
    )

    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


async def test_login_answers_again_once_the_wrong_passwords_have_aged_out(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    client, clock, _ = throttled
    email = "throttle-waited@example.com"
    await _register(client, email)
    for _ in range(3):
        await _login(client, email, "a-wrong-guess")
    assert await _login(client, email, "hunter2-hunter2") == 429

    clock.sleep(15 * 60)

    assert await _login(client, email, "hunter2-hunter2") == 200


async def test_a_successful_login_forgets_the_owners_own_typos(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    client, _, _ = throttled
    email = "throttle-typos@example.com"
    await _register(client, email)
    for _ in range(2):
        await _login(client, email, "a-typo")
    assert await _login(client, email, "hunter2-hunter2") == 200

    for _ in range(2):
        assert await _login(client, email, "a-typo") == 401
    assert await _login(client, email, "hunter2-hunter2") == 200


async def test_login_stops_answering_an_address_that_guesses_across_emails(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    """One wrong password each for five emails: no email is at its limit,
    the address is."""
    client, _, _ = throttled
    for n in range(5):
        assert await _login(client, f"throttle-sprayed-{n}@example.com", "guess") == 401

    assert await _login(client, "throttle-sprayed-5@example.com", "guess") == 429


async def test_register_stops_after_too_many_accounts_from_one_address(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    client, clock, _ = throttled
    await _register(client, "throttle-many-1@example.com")
    await _register(client, "throttle-many-2@example.com")

    third = await client.post(
        "/auth/register",
        json={"email": "throttle-many-3@example.com", "password": "hunter2-hunter2"},
    )

    assert third.status_code == 429
    assert int(third.headers["Retry-After"]) > 0
    clock.sleep(3600)
    await _register(client, "throttle-many-3@example.com")


async def test_forgot_password_stops_mailing_one_email_without_saying_so(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    """Two reset emails an hour to one mailbox; the third request is
    answered like the others — the door never says whether an email has an
    Account — and sends nothing."""
    client, clock, mailer = throttled
    email = "throttle-mailbox@example.com"
    await _register(client, email)
    statuses = [
        (await client.post("/auth/forgot-password", json={"email": email})).status_code
        for _ in range(3)
    ]

    assert statuses == [204, 204, 204]
    assert len(mailer.sent) == 2
    clock.sleep(3600)
    await client.post("/auth/forgot-password", json={"email": email})
    assert len(mailer.sent) == 3


async def test_forgot_password_stops_answering_an_address_that_asks_too_often(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    client, _, _ = throttled
    for n in range(4):
        response = await client.post(
            "/auth/forgot-password", json={"email": f"throttle-nobody-{n}@example.com"}
        )
        assert response.status_code == 204

    fifth = await client.post(
        "/auth/forgot-password", json={"email": "throttle-nobody-4@example.com"}
    )

    assert fifth.status_code == 429


async def test_a_password_reset_lets_the_owner_back_in_at_once(
    throttled: tuple[AsyncClient, FakeClock, FakeMailer],
) -> None:
    """Anyone can use up the wrong passwords of an email they do not own;
    its owner is not kept waiting for it — the reset email is their way
    past the limit."""
    client, _, mailer = throttled
    email = "throttle-locked-out@example.com"
    await _register(client, email)
    for _ in range(3):
        await _login(client, email, "someone-elses-guess")
    assert await _login(client, email, "hunter2-hunter2") == 429
    await client.post("/auth/forgot-password", json={"email": email})
    token = mailer.sent[-1].body.split("token=")[1].split()[0]

    reset = await client.post(
        "/auth/reset-password", json={"token": token, "new_password": "chosen-anew-1234"}
    )

    assert reset.status_code == 204
    assert await _login(client, email, "chosen-anew-1234") == 200
