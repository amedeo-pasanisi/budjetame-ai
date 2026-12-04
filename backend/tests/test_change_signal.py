"""The live signal through the HTTP seam (issue #159, ADR-0040): an open
app is told that something changed — never what — when another Account
makes or cuts a Contact link with it.

Two halves. The stream (`GET /changes`) is read here as a raw ASGI call,
because httpx's ASGI transport buffers a response until it ends and this
one never does. Who is signalled is asserted with the recording notifier
injected through the app factory (`conftest.recorded`), like the fake
mailer: every write that reaches another Account names exactly the
Accounts it reached.

The guard at the bottom lists every write route of the app as signalling
or own-data-only. A ticket that adds a write route adds it to one of the
two sets; a signalling one also gets a case with the `recorded` fixture —
here, or in the ticket's own test file.

Every test registers its own Accounts (emails prefixed `signal-`): the
database is shared for the whole session.
"""

import asyncio
from collections.abc import AsyncIterator
from functools import partial

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.main import create_app

from account_helpers import (
    Auth,
    Person,
    accept,
    create_wallet,
    invite,
    link,
    register_person,
)
from conftest import SEED_EMAIL, SEED_PASSWORD, RecordingNotifier

_register = partial(register_person, prefix="signal")

_CHANGED = "event: changed\ndata:\n\n"


@pytest.fixture
async def live(database_url: str) -> AsyncIterator[tuple[AsyncClient, FastAPI]]:
    """The app with its production, in-process notifier, and the app itself
    so that a test can hold a stream open beside the client."""
    app = create_app(database_url, seed_email=SEED_EMAIL, seed_password=SEED_PASSWORD)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as async_client:
        yield async_client, app
    app.state.engine.dispose()


# -- The stream ---------------------------------------------------------------


class OpenStream:
    """`GET /changes` held open as a raw ASGI call: what the app sent so
    far, and a way to hang up."""

    def __init__(self, app: FastAPI, auth: Auth) -> None:
        self._messages: asyncio.Queue[dict] = asyncio.Queue()
        self._hung_up = asyncio.Event()
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/changes",
            "raw_path": b"/changes",
            "query_string": b"",
            "root_path": "",
            "headers": [
                (name.lower().encode(), value.encode()) for name, value in auth.items()
            ],
            "client": ("testclient", 50000),
            "server": ("test", 80),
        }
        self._task = asyncio.create_task(app(scope, self._receive, self._messages.put))

    async def _receive(self) -> dict:
        await self._hung_up.wait()
        return {"type": "http.disconnect"}

    async def start(self) -> dict:
        """The response's first message: status and headers."""
        message = await asyncio.wait_for(self._messages.get(), timeout=5)
        assert message["type"] == "http.response.start"
        return message

    async def next_event(self, timeout: float = 5) -> str:
        """The next event on the stream, skipping comment lines (the
        opening one and the keep-alives)."""
        while True:
            message = await asyncio.wait_for(self._messages.get(), timeout=timeout)
            text = message.get("body", b"").decode()
            if text and not text.startswith(":"):
                return text

    async def is_silent(self, wait: float = 0.3) -> bool:
        try:
            await self.next_event(timeout=wait)
        except asyncio.TimeoutError:
            return True
        return False

    async def hang_up(self) -> None:
        self._hung_up.set()
        await asyncio.wait_for(self._task, timeout=5)


async def _open(app: FastAPI, who: Person) -> OpenStream:
    stream = OpenStream(app, who.auth)
    start = await stream.start()
    assert start["status"] == 200
    headers = dict(start["headers"])
    assert headers[b"content-type"].startswith(b"text/event-stream")
    return stream


async def _invitation(client: AsyncClient, inviter: Person) -> tuple[dict, str]:
    """The inviter's Contact Wallet and the token of its invitation."""
    wallet = await create_wallet(client, inviter, "Marco")
    return wallet, await invite(client, inviter, wallet["id"])


async def test_the_stream_needs_a_signed_in_account(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, _ = live
    assert (await client.get("/changes")).status_code == 401
    bad = await client.get("/changes", headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401


async def test_a_link_made_or_cut_reaches_the_open_stream_of_the_other_account_only(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, app = live
    ame, bea, outsider = [await _register(client, n) for n in ("ame", "bea", "dora")]
    wallet, token = await _invitation(client, ame)
    streams = {who: await _open(app, who) for who in (ame, bea, outsider)}
    try:
        await accept(client, bea, token, name="Ame")

        # A bare event: it says that something changed and carries nothing.
        assert await streams[ame].next_event() == _CHANGED
        # Bea's own app already knows, and an Account on neither side of
        # the link learns nothing at all.
        assert await streams[bea].is_silent()
        assert await streams[outsider].is_silent()

        cut = await client.delete(f"/wallets/{wallet['id']}/link", headers=ame.auth)
        assert cut.status_code == 200, cut.text

        assert await streams[bea].next_event() == _CHANGED
        assert await streams[ame].is_silent()
        assert await streams[outsider].is_silent()
    finally:
        for stream in streams.values():
            await stream.hang_up()


async def test_every_open_app_of_an_account_is_told(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, app = live
    ame, bea = await _register(client, "ame"), await _register(client, "bea")
    _, token = await _invitation(client, ame)
    phone, laptop = await _open(app, ame), await _open(app, ame)
    try:
        await accept(client, bea, token, name="Ame")
        assert await phone.next_event() == _CHANGED
        assert await laptop.next_event() == _CHANGED
    finally:
        await phone.hang_up()
        await laptop.hang_up()


async def test_a_stream_that_hung_up_is_no_longer_told(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, app = live
    ame, bea = await _register(client, "ame"), await _register(client, "bea")
    _, token = await _invitation(client, ame)
    gone, still = await _open(app, ame), await _open(app, ame)
    await gone.hang_up()
    try:
        # The write does not trip over the closed stream.
        await accept(client, bea, token, name="Ame")
        assert await still.next_event() == _CHANGED
    finally:
        await still.hang_up()


# -- Who is signalled ---------------------------------------------------------


async def test_opening_an_invitation_signals_the_inviter_and_not_the_opener(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, bea, cleo = [await _register(client, n) for n in ("ame", "bea", "cleo")]
    await _register(client, "outsider")

    # By typing a name, which creates the opener's Contact Wallet.
    _, token = await _invitation(client, ame)
    await accept(client, bea, token, name="Ame")
    assert notifier.take() == [{ame.id}]

    # By picking one of the opener's own Contact Wallets.
    other = await create_wallet(client, ame, "Cleo")
    token = await invite(client, ame, other["id"])
    picked = await create_wallet(client, cleo, "Ame")
    await accept(client, cleo, token, wallet_id=picked["id"])
    assert notifier.take() == [{ame.id}]


async def test_cutting_a_link_signals_the_other_side_whichever_side_cuts(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, bea = await _register(client, "ame"), await _register(client, "bea")
    mine, theirs = await link(client, ame, bea)
    notifier.take()

    cut = await client.delete(f"/wallets/{mine['id']}/link", headers=ame.auth)
    assert cut.status_code == 200, cut.text
    assert notifier.take() == [{bea.id}]

    # Cutting is idempotent: with no link left there is nobody to tell.
    again = await client.delete(f"/wallets/{mine['id']}/link", headers=ame.auth)
    assert again.status_code == 200, again.text
    assert notifier.take() == []

    # Linked again, the side that opened the invitation cuts.
    token = await invite(client, ame, mine["id"])
    await accept(client, bea, token, wallet_id=theirs["id"])
    notifier.take()
    cut = await client.delete(f"/wallets/{theirs['id']}/link", headers=bea.auth)
    assert cut.status_code == 200, cut.text
    assert notifier.take() == [{ame.id}]


async def test_a_refused_write_signals_nobody(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, bea, cleo = [await _register(client, n) for n in ("ame", "bea", "cleo")]
    mine, _ = await link(client, ame, bea)
    spare = await create_wallet(client, ame, "Cleo")
    token = await invite(client, ame, spare["id"])
    notifier.take()

    own = await client.post(
        f"/invitations/{token}/accept", json={"name": "Me"}, headers=ame.auth
    )
    assert own.status_code == 422
    # Bea is already linked to Ame: a second link between the two is refused.
    second = await client.post(
        f"/invitations/{token}/accept", json={"name": "Ame again"}, headers=bea.auth
    )
    assert second.status_code == 422
    dead = await client.post(
        "/invitations/no-such-token/accept", json={"name": "Ame"}, headers=cleo.auth
    )
    assert dead.status_code == 403
    # An Account on neither side cannot cut the link.
    foreign = await client.delete(f"/wallets/{mine['id']}/link", headers=cleo.auth)
    assert foreign.status_code == 403

    assert notifier.take() == []


async def test_what_touches_only_ones_own_data_signals_nobody(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """An invitation made, replaced or revoked, a Wallet created, renamed
    or frozen — a linked one too — are nobody else's business: the other
    side reads none of it."""
    client, notifier = recorded
    ame, bea = await _register(client, "ame"), await _register(client, "bea")
    mine, _ = await link(client, ame, bea)
    notifier.take()

    spare = await create_wallet(client, ame, "Cleo")
    await invite(client, ame, spare["id"])
    await invite(client, ame, spare["id"], name="Amedeo")
    revoked = await client.delete(
        f"/wallets/{spare['id']}/invitation", headers=ame.auth
    )
    assert revoked.status_code == 200, revoked.text
    renamed = await client.patch(
        f"/wallets/{mine['id']}", json={"name": "Bea B."}, headers=ame.auth
    )
    assert renamed.status_code == 200, renamed.text
    frozen = await client.post(f"/wallets/{mine['id']}/freeze", headers=ame.auth)
    assert frozen.status_code == 200, frozen.text
    unfrozen = await client.post(f"/wallets/{mine['id']}/unfreeze", headers=ame.auth)
    assert unfrozen.status_code == 200, unfrozen.text
    assert (await client.get("/wallets", headers=bea.auth)).status_code == 200

    assert notifier.take() == []


# -- The guard: no write route is left unclassified ---------------------------

# Routes whose write another Account sees. Each has a case, with the
# `recorded` fixture, asserting exactly who it signals — above, or in the
# test file named beside the route.
SIGNALLING: set[tuple[str, str]] = {
    ("POST", "/invitations/{token}/accept"),
    ("DELETE", "/wallets/{wallet_id}/link"),
    # Mirroring (issue #156): cases at the bottom of test_mirrors.py.
    ("POST", "/transactions"),
    ("DELETE", "/transactions/{transaction_id}"),
    ("POST", "/draft-transactions/{draft_id}/approve"),
    # Edits, deletions and Undo (issue #158): cases at the bottom of
    # test_mirror_changes.py.
    ("PATCH", "/transactions/{transaction_id}"),
    ("POST", "/transactions/undo"),
    ("POST", "/draft-transactions/{draft_id}/approve-change"),
}

# Routes whose write touches the caller's own data only. A route that
# starts reaching another Account (a mirror, issue #156) moves up.
OWN_DATA_ONLY: set[tuple[str, str]] = {
    ("DELETE", "/assistant/settings"),
    ("PUT", "/assistant/settings"),
    ("POST", "/assistant/turns"),
    ("POST", "/auth/forgot-password"),
    ("POST", "/auth/google"),
    ("POST", "/auth/login"),
    ("PUT", "/auth/me/language"),
    ("POST", "/auth/register"),
    ("POST", "/auth/reset-password"),
    ("POST", "/categories"),
    ("DELETE", "/categories/{category_id}"),
    ("PATCH", "/categories/{category_id}"),
    ("POST", "/categories/{category_id}/merge"),
    ("POST", "/draft-transactions"),
    ("DELETE", "/draft-transactions/{draft_id}"),
    ("PATCH", "/draft-transactions/{draft_id}"),
    ("POST", "/import/confirm"),
    ("POST", "/import/preview"),
    ("POST", "/import/revalidate-rows"),
    ("POST", "/import/validate-row"),
    ("POST", "/recurring-costs"),
    ("POST", "/recurring-costs/undo"),
    ("DELETE", "/recurring-costs/{definition_id}"),
    ("PATCH", "/recurring-costs/{definition_id}"),
    ("POST", "/recurring-costs/{definition_id}/freeze"),
    ("PUT", "/recurring-costs/{definition_id}/occurrences/{occurrence_date}"),
    ("POST", "/recurring-costs/{definition_id}/unfreeze"),
    ("POST", "/recurring-incomes"),
    ("POST", "/recurring-incomes/undo"),
    ("DELETE", "/recurring-incomes/{definition_id}"),
    ("PATCH", "/recurring-incomes/{definition_id}"),
    ("POST", "/recurring-incomes/{definition_id}/freeze"),
    ("PUT", "/recurring-incomes/{definition_id}/occurrences/{occurrence_date}"),
    ("POST", "/recurring-incomes/{definition_id}/unfreeze"),
    # Writes the caller's own ledger only until its Transfers are mirrored
    # (issue #157), which moves it up.
    ("POST", "/shared-expenses"),
    ("POST", "/wallets"),
    ("POST", "/wallets/undo"),
    ("PATCH", "/wallets/{wallet_id}"),
    ("POST", "/wallets/{wallet_id}/freeze"),
    ("DELETE", "/wallets/{wallet_id}/invitation"),
    ("POST", "/wallets/{wallet_id}/invitation"),
    ("POST", "/wallets/{wallet_id}/unfreeze"),
}

# Routes that already cut a Contact link by cascade and do not signal the
# other side yet: issue #160 decides what each does to a link and moves it
# to `SIGNALLING` with its case. Nothing else may be parked here.
SIGNAL_OWED_BY_160: set[tuple[str, str]] = {
    ("DELETE", "/auth/me"),
    ("POST", "/backup/restore"),
    ("DELETE", "/wallets/{wallet_id}"),
}


def test_every_write_route_says_whether_it_signals(database_url: str) -> None:
    """A new write route must be put in `SIGNALLING` (and covered by a case
    with the recording notifier) or in `OWN_DATA_ONLY`: see
    `app/change_signal.py` and docs/agents/working-in-this-repo.md."""
    app = create_app(database_url, seed_email=SEED_EMAIL, seed_password=SEED_PASSWORD)
    try:
        writes = {
            (method.upper(), path)
            for path, operations in app.openapi()["paths"].items()
            for method in operations
            if method != "get"
        }
    finally:
        app.state.engine.dispose()
    classified = SIGNALLING | OWN_DATA_ONLY | SIGNAL_OWED_BY_160
    unclassified = writes - classified
    assert unclassified == set(), (
        "say whether these writes signal other Accounts (issue #159): "
        f"{sorted(unclassified)}"
    )
    assert classified - writes == set(), "a listed route is gone"
    assert (
        len(classified)
        == len(SIGNALLING) + len(OWN_DATA_ONLY) + len(SIGNAL_OWED_BY_160)
    ), "a route is listed twice"
