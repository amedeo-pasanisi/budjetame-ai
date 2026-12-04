"""The live signal through the HTTP seam (issue #148, ADR-0037): an open
app is told that something changed — never what — when another Account
touches a Group it is in or one of its Drafts.

Two halves. The stream (`GET /changes`) is read here as a raw ASGI call,
because httpx's ASGI transport buffers a response until it ends and this
one never does. Who is signalled is asserted with a recording notifier
injected through the app factory, like the fake mailer: every write that
reaches another Account names exactly the Accounts it reached.

Every test registers its own Accounts (emails prefixed `signal-`): the
database is shared for the whole session.
"""

import asyncio
import itertools
from collections.abc import AsyncIterator, Iterable
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.main import create_app

from conftest import SEED_EMAIL, SEED_PASSWORD

Auth = dict[str, str]

_UNIQUE = itertools.count(1)


class RecordingNotifier:
    """The change-notifier seam's fake: remembers who was signalled, one
    entry per call."""

    def __init__(self) -> None:
        self.signalled: list[set[int]] = []

    def notify(self, account_ids: Iterable[int]) -> None:
        self.signalled.append(set(account_ids))

    def subscribe(self, account_id: int) -> Any:
        raise AssertionError("the recording notifier has no stream")

    def take(self) -> list[set[int]]:
        """What was signalled since the last look."""
        taken, self.signalled = self.signalled, []
        return taken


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


@pytest.fixture
async def recorded(
    database_url: str,
) -> AsyncIterator[tuple[AsyncClient, RecordingNotifier]]:
    notifier = RecordingNotifier()
    app = create_app(
        database_url,
        seed_email=SEED_EMAIL,
        seed_password=SEED_PASSWORD,
        change_notifier=notifier,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as async_client:
        yield async_client, notifier
    app.state.engine.dispose()


class Person:
    """A registered Account: its Authorization header and its id — the id
    only to compare with what the recording notifier was told."""

    def __init__(self, auth: Auth, account_id: int) -> None:
        self.auth = auth
        self.id = account_id


async def _register(client: AsyncClient, name: str) -> Person:
    response = await client.post(
        "/auth/register",
        json={
            "email": f"signal-{name}-{next(_UNIQUE)}@example.com",
            "password": "hunter2-hunter2",
        },
    )
    assert response.status_code == 200, response.text
    auth = {"Authorization": f"Bearer {response.json()['access_token']}"}
    me = await client.get("/auth/me", headers=auth)
    return Person(auth, me.json()["id"])


async def _create_group(client: AsyncClient, who: Person, me: str = "Ame") -> dict:
    response = await client.post(
        "/groups", json={"name": "Sardinia", "member_name": me}, headers=who.auth
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _add_member(client: AsyncClient, who: Person, group_id: int, name: str) -> dict:
    response = await client.post(
        f"/groups/{group_id}/members", json={"name": name}, headers=who.auth
    )
    assert response.status_code == 201, response.text
    return response.json()


def _member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def _join(client: AsyncClient, who: Person, group: dict, name: str) -> dict:
    """Join by claiming the unclaimed Member `name`."""
    response = await client.post(
        f"/invitations/{group['invitation_token']}/join",
        json={"member_id": _member(group, name)["id"]},
        headers=who.auth,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _wallet(client: AsyncClient, who: Person, name: str) -> int:
    response = await client.post(
        "/wallets",
        json={"name": name, "type": "checking", "opening_balance": "0.00"},
        headers=who.auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _group_of_three(
    client: AsyncClient,
) -> tuple[dict, Person, Person, Person]:
    """A Group of Ame, Bea and Cleo, each claimed by its own Account. The
    Group is returned as Ame sees it after both joins."""
    ame = await _register(client, "ame")
    bea = await _register(client, "bea")
    cleo = await _register(client, "cleo")
    group = await _create_group(client, ame)
    await _add_member(client, ame, group["id"], "Bea")
    group = await _add_member(client, ame, group["id"], "Cleo")
    await _join(client, bea, group, "Bea")
    await _join(client, cleo, group, "Cleo")
    response = await client.get(f"/groups/{group['id']}", headers=ame.auth)
    return response.json(), ame, bea, cleo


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


async def test_the_stream_needs_a_signed_in_account(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, _ = live
    assert (await client.get("/changes")).status_code == 401
    bad = await client.get("/changes", headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401


async def test_a_change_by_another_account_reaches_the_open_streams_of_its_group_only(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, app = live
    group, ame, bea, cleo = await _group_of_three(client)
    outsider = await _register(client, "dora")
    streams = {
        who: await _open(app, who) for who in (ame, bea, cleo, outsider)
    }
    try:
        await _add_member(client, ame, group["id"], "Dario")

        # A bare event: it says that something changed and carries nothing.
        assert await streams[bea].next_event() == "event: changed\ndata:\n\n"
        assert await streams[cleo].next_event() == "event: changed\ndata:\n\n"
        # Ame's own app already knows, and an Account outside the Group
        # learns nothing at all.
        assert await streams[ame].is_silent()
        assert await streams[outsider].is_silent()
    finally:
        for stream in streams.values():
            await stream.hang_up()


async def test_every_open_app_of_an_account_is_told(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, app = live
    group, ame, bea, _ = await _group_of_three(client)
    phone, laptop = await _open(app, bea), await _open(app, bea)
    try:
        await _add_member(client, ame, group["id"], "Dario")
        assert await phone.next_event() == "event: changed\ndata:\n\n"
        assert await laptop.next_event() == "event: changed\ndata:\n\n"
    finally:
        await phone.hang_up()
        await laptop.hang_up()


async def test_a_stream_that_hung_up_is_no_longer_told(
    live: tuple[AsyncClient, FastAPI],
) -> None:
    client, app = live
    group, ame, bea, _ = await _group_of_three(client)
    gone, still = await _open(app, bea), await _open(app, bea)
    await gone.hang_up()
    try:
        # The write does not trip over the closed stream.
        await _add_member(client, ame, group["id"], "Dario")
        assert await still.next_event() == "event: changed\ndata:\n\n"
    finally:
        await still.hang_up()


# -- Who is signalled ---------------------------------------------------------


async def _share_dinner(
    client: AsyncClient, who: Person, group: dict, wallet_id: int | None
) -> Any:
    """Ame's dinner for Ame and Bea, 30 euros, entered by `who`."""
    payload: dict[str, Any] = {
        "date": "2026-03-01",
        "amount": "30.00",
        "description": "Dinner",
        "payer_member_id": _member(group, "Ame")["id"],
        "member_ids": [_member(group, "Ame")["id"], _member(group, "Bea")["id"]],
    }
    if wallet_id is not None:
        payload["wallet_id"] = wallet_id
    return await client.post(
        f"/groups/{group['id']}/shared-expenses", json=payload, headers=who.auth
    )


async def test_member_writes_signal_the_other_accounts_of_the_group(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    await _register(client, "outsider")
    notifier.take()

    added = await _add_member(client, bea, group["id"], "Dario")
    assert notifier.take() == [{ame.id, cleo.id}]

    dario = _member(added, "Dario")["id"]
    renamed = await client.patch(
        f"/groups/{group['id']}/members/{dario}",
        json={"name": "Dario R."},
        headers=cleo.auth,
    )
    assert renamed.status_code == 200, renamed.text
    assert notifier.take() == [{ame.id, bea.id}]

    removed = await client.delete(
        f"/groups/{group['id']}/members/{dario}", headers=ame.auth
    )
    assert removed.status_code == 204, removed.text
    assert notifier.take() == [{bea.id, cleo.id}]


async def test_adding_a_member_by_picking_a_contact_wallet_signals_the_others(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    wallet = await client.post(
        "/wallets", json={"name": "Signal Elio", "type": "contact"}, headers=ame.auth
    )
    assert wallet.status_code == 201, wallet.text
    notifier.take()

    response = await client.post(
        f"/groups/{group['id']}/members",
        json={"wallet_id": wallet.json()["id"]},
        headers=ame.auth,
    )
    assert response.status_code == 201, response.text
    assert notifier.take() == [{bea.id, cleo.id}]


async def test_joining_signals_the_accounts_already_in_the_group(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame = await _register(client, "ame")
    bea = await _register(client, "bea")
    cleo = await _register(client, "cleo")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Bea")
    # Alone in the Group: nobody else sees it yet.
    assert notifier.take() == []

    await _join(client, bea, group, "Bea")
    assert notifier.take() == [{ame.id}]

    # Joining under a typed name adds a Member: the same signal.
    joined = await client.post(
        f"/invitations/{group['invitation_token']}/join",
        json={"name": "Cleo"},
        headers=cleo.auth,
    )
    assert joined.status_code == 200, joined.text
    assert notifier.take() == [{ame.id, bea.id}]


async def test_revoking_the_invitation_signals_the_others(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    notifier.take()

    response = await client.post(
        f"/groups/{group['id']}/invitation/revoke", headers=bea.auth
    )
    assert response.status_code == 200, response.text
    assert notifier.take() == [{ame.id, cleo.id}]


async def test_a_shared_expense_signals_every_other_account_of_the_group(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """Bea gets a Draft and Cleo, whom it was not for, sees it on the
    Group's page: both are told, the author is not."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    wallet_id = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    notifier.take()

    response = await _share_dinner(client, ame, group, wallet_id)
    assert response.status_code == 201, response.text
    assert notifier.take() == [{bea.id, cleo.id}]
    drafts = await client.get("/draft-transactions", headers=bea.auth)
    assert len(drafts.json()) == 1


async def test_a_refused_write_signals_nobody(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    group, ame, bea, _ = await _group_of_three(client)
    outsider = await _register(client, "outsider")
    notifier.take()

    taken = await client.post(
        f"/groups/{group['id']}/members", json={"name": "Bea"}, headers=ame.auth
    )
    assert taken.status_code == 409
    claimed = await client.delete(
        f"/groups/{group['id']}/members/{_member(group, 'Bea')['id']}", headers=ame.auth
    )
    assert claimed.status_code == 422
    foreign = await client.post(
        f"/groups/{group['id']}/members", json={"name": "Zed"}, headers=outsider.auth
    )
    assert foreign.status_code == 403
    no_wallet = await _share_dinner(client, ame, group, None)
    assert no_wallet.status_code == 422
    again = await client.post(
        f"/invitations/{group['invitation_token']}/join",
        json={"name": "Twice"},
        headers=bea.auth,
    )
    assert again.status_code == 422

    assert notifier.take() == []


async def test_what_touches_only_ones_own_data_signals_nobody(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """Reading, creating a Group, answering "same person?", one's own
    ledger and a Draft that comes from no Shared Expense are nobody else's
    business."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    ame_wallet = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    expense = await _share_dinner(client, ame, group, ame_wallet)
    assert expense.status_code == 201, expense.text
    # Cleo holds a Contact Wallet named like a Member Ame adds next: the
    # Member comes back unresolved for Cleo, who then answers.
    namesake = await client.post(
        "/wallets", json={"name": "Dario", "type": "contact"}, headers=cleo.auth
    )
    assert namesake.status_code == 201, namesake.text
    added = await _add_member(client, ame, group["id"], "Dario")
    notifier.take()

    assert (await client.get("/groups", headers=bea.auth)).status_code == 200
    assert (
        await client.get(f"/groups/{group['id']}", headers=bea.auth)
    ).status_code == 200
    await _create_group(client, bea, me="Bea")
    resolved = await client.post(
        f"/groups/{group['id']}/members/{_member(added, 'Dario')['id']}/link",
        json={"wallet_id": namesake.json()["id"]},
        headers=cleo.auth,
    )
    assert resolved.status_code == 200, resolved.text
    bea_wallet = await _wallet(client, bea, f"Signal conto {next(_UNIQUE)}")
    own_draft = await client.post(
        "/draft-transactions",
        json={
            "type": "expense",
            "amount": "4.00",
            "date": "2026-03-02",
            "wallet_id": bea_wallet,
            "description": "Coffee",
        },
        headers=bea.auth,
    )
    assert own_draft.status_code == 201, own_draft.text
    approved = await client.post(
        f"/draft-transactions/{own_draft.json()['id']}/approve", headers=bea.auth
    )
    assert approved.status_code == 201, approved.text

    assert notifier.take() == []


async def test_approving_a_draft_from_a_shared_expense_signals_its_group(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """A side turning Approved is a change to the Group: the author and
    the bystander are told, the Account that Approved is not."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    ame_wallet = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    expense = await _share_dinner(client, ame, group, ame_wallet)
    assert expense.status_code == 201, expense.text
    drafts = (await client.get("/draft-transactions", headers=bea.auth)).json()
    notifier.take()

    approved = await client.post(
        f"/draft-transactions/{drafts[0]['id']}/approve", headers=bea.auth
    )
    assert approved.status_code == 201, approved.text
    assert notifier.take() == [{ame.id, cleo.id}]


async def test_approving_a_bundle_signals_its_group(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """A bundle Approved whole (issue #142) turns that side Approved: the
    others in the Group are told, the Account that Approved is not."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    ame_wallet = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    expense = await _share_dinner(client, ame, group, ame_wallet)
    assert expense.status_code == 201, expense.text
    drafts = (await client.get("/draft-transactions", headers=bea.auth)).json()
    notifier.take()

    approved = await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": drafts[0]["bundle_key"]},
        headers=bea.auth,
    )
    assert approved.status_code == 201, approved.text
    assert notifier.take() == [{ame.id, cleo.id}]


async def test_correcting_and_deleting_a_shared_expense_signal_the_group(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """Issue #143: a correction or a deletion changes the Group's page and
    the Drafts of whoever it concerns; Approving the removal it proposed
    turns a side again. Each tells every other Account of the Group."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    wallet_id = await _wallet(client, ame, f"Signal correzione {next(_UNIQUE)}")
    entered = await _share_dinner(client, ame, group, wallet_id)
    assert entered.status_code == 201, entered.text
    (entry,) = entered.json()["shared_expenses"]
    url = f"/groups/{group['id']}/shared-expenses/{entry['id']}"
    correction = {
        "date": "2026-03-01",
        "amount": "40.00",
        "description": "Dinner",
        "payer_member_id": entry["payer_member_id"],
        "member_ids": [share["member_id"] for share in entry["shares"]],
    }
    notifier.take()

    refused = await client.patch(url, json=correction | {"amount": "0"}, headers=bea.auth)
    assert refused.status_code == 422
    assert notifier.take() == []

    corrected = await client.patch(url, json=correction, headers=bea.auth)
    assert corrected.status_code == 200, corrected.text
    assert notifier.take() == [{ame.id, cleo.id}]

    drafts = (await client.get("/draft-transactions", headers=bea.auth)).json()
    approved = await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": drafts[0]["bundle_key"]},
        headers=bea.auth,
    )
    assert approved.status_code == 201, approved.text
    notifier.take()

    deleted = await client.delete(url, headers=ame.auth)
    assert deleted.status_code == 204, deleted.text
    assert notifier.take() == [{bea.id, cleo.id}]

    removal = (await client.get("/draft-transactions", headers=bea.auth)).json()
    assert [draft["purpose"] for draft in removal] == ["removal"]
    removed = await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": removal[0]["bundle_key"]},
        headers=bea.auth,
    )
    assert removed.status_code == 201, removed.text
    assert notifier.take() == [{ame.id, cleo.id}]


async def test_deleting_an_account_signals_the_groups_it_was_in(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """Its Members go back to unclaimed: the others see that."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    loner = await _register(client, "loner")
    notifier.take()

    assert (await client.delete("/auth/me", headers=loner.auth)).status_code == 204
    assert notifier.take() == []

    assert (await client.delete("/auth/me", headers=bea.auth)).status_code == 204
    assert notifier.take() == [{ame.id, cleo.id}]
    seen = await client.get(f"/groups/{group['id']}", headers=ame.auth)
    assert _member(seen.json(), "Bea")["claimed"] is False


async def test_leaving_a_group_signals_the_accounts_that_stay(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """A claim goes (issue #145): the others see the Member unclaimed. The
    last Account to leave ends the Group, and there is nobody to tell."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    notifier.take()

    left = await client.post(f"/groups/{group['id']}/leave", headers=bea.auth)
    assert left.status_code == 204, left.text
    assert notifier.take() == [{ame.id, cleo.id}]

    # No longer in the Group: a second try is refused and tells nobody.
    again = await client.post(f"/groups/{group['id']}/leave", headers=bea.auth)
    assert again.status_code == 403
    assert notifier.take() == []

    assert (
        await client.post(f"/groups/{group['id']}/leave", headers=cleo.auth)
    ).status_code == 204
    assert notifier.take() == [{ame.id}]
    assert (
        await client.post(f"/groups/{group['id']}/leave", headers=ame.auth)
    ).status_code == 204
    assert notifier.take() == []


# -- Mirrors: a write in one's own ledger that reaches one other Account -------


async def _pay(client: AsyncClient, who: Person, source: int, destination: int) -> dict:
    """A Transfer recorded by hand."""
    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "20.00",
            "date": "2026-03-02",
            "source_wallet_id": source,
            "destination_wallet_id": destination,
        },
        headers=who.auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_recording_a_transaction_with_a_member_signals_that_account_only(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """What Ame records on Bea's Contact Wallet is mirrored to Bea (issue
    #146): Bea is told, Cleo — in the same Group — is not. What Ame records
    on a Wallet of her own tells nobody."""
    client, notifier = recorded
    group, ame, bea, _cleo = await _group_of_three(client)
    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    other = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    notifier.take()

    await _pay(client, ame, bank, _member(group, "Bea")["wallet_id"])
    assert notifier.take() == [{bea.id}]

    await _pay(client, ame, bank, other)
    assert notifier.take() == []


async def test_a_leave_that_drops_a_pending_mirror_signals_the_account_that_held_it(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """Ame leaves the only Group she shares with Bea: the mirror Bea had
    not Approved yet goes (issue #145), and Bea is among those told."""
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    await _pay(client, ame, bank, _member(group, "Bea")["wallet_id"])
    assert len((await client.get("/draft-transactions", headers=bea.auth)).json()) == 1
    notifier.take()

    left = await client.post(f"/groups/{group['id']}/leave", headers=ame.auth)
    assert left.status_code == 204, left.text

    assert notifier.take() == [{bea.id, cleo.id}]
    assert (await client.get("/draft-transactions", headers=bea.auth)).json() == []


async def test_approving_a_mirrored_draft_signals_the_account_that_recorded_it(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    group, ame, bea, _cleo = await _group_of_three(client)
    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    bea_bank = await _wallet(client, bea, f"Signal conto {next(_UNIQUE)}")
    await _pay(client, ame, bank, _member(group, "Bea")["wallet_id"])
    (draft,) = (await client.get("/draft-transactions", headers=bea.auth)).json()
    notifier.take()

    # Picking her own Wallet is Bea's own business.
    picked = await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": bea_bank},
        headers=bea.auth,
    )
    assert picked.status_code == 200, picked.text
    assert notifier.take() == []

    approved = await client.post(
        f"/draft-transactions/{draft['id']}/approve", headers=bea.auth
    )
    assert approved.status_code == 201, approved.text
    assert notifier.take() == [{ame.id}]


async def test_approving_my_assistants_draft_onto_a_members_wallet_signals_that_account(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    group, ame, bea, _cleo = await _group_of_three(client)
    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    dictated = await client.post(
        "/draft-transactions",
        json={
            "type": "transfer",
            "amount": "12.00",
            "date": "2026-03-02",
            "source_wallet_id": bank,
            "destination_wallet_id": _member(group, "Bea")["wallet_id"],
        },
        headers=ame.auth,
    )
    assert dictated.status_code == 201, dictated.text
    notifier.take()

    approved = await client.post(
        f"/draft-transactions/{dictated.json()['id']}/approve", headers=ame.auth
    )

    assert approved.status_code == 201, approved.text
    assert notifier.take() == [{bea.id}]


async def test_deleting_a_mirrored_transaction_signals_the_account_it_was_proposed_to(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """The mirror still pending goes with the Transaction; a Transaction
    that was never mirrored goes silently."""
    client, notifier = recorded
    group, ame, bea, _cleo = await _group_of_three(client)
    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    other = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    mirrored = await _pay(client, ame, bank, _member(group, "Bea")["wallet_id"])
    private = await _pay(client, ame, bank, other)
    notifier.take()

    gone = await client.delete(f"/transactions/{mirrored['id']}", headers=ame.auth)
    assert gone.status_code == 200, gone.text
    assert notifier.take() == [{bea.id}]
    assert (await client.get("/draft-transactions", headers=bea.auth)).json() == []

    gone = await client.delete(f"/transactions/{private['id']}", headers=ame.auth)
    assert gone.status_code == 200, gone.text
    assert notifier.take() == []


async def test_editing_and_undoing_a_mirrored_transaction_signal_the_other_account(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """A new amount reaches the other Account's Draft, or is proposed to it
    as a replacement; an undone deletion gives it its Draft back, or takes
    the removal away (issue #147). What does not travel tells nobody."""
    client, notifier = recorded
    group, ame, bea, _cleo = await _group_of_three(client)
    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    bea_bank = await _wallet(client, bea, f"Signal conto {next(_UNIQUE)}")
    mirrored = await _pay(client, ame, bank, _member(group, "Bea")["wallet_id"])
    other = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    private = await _pay(client, ame, bank, other)
    notifier.take()

    async def edit(who: Person, transaction: dict, **changes: object) -> None:
        response = await client.patch(
            f"/transactions/{transaction['id']}", json=changes, headers=who.auth
        )
        assert response.status_code == 200, response.text

    async def undo(who: Person, transaction: dict) -> None:
        keep = set(transaction) - {
            "shared_expense_id",
            "locked_by_shared_expense",
            "mirror_role",
            "mirror_state",
            "warning",
            "created_at",
        }
        response = await client.post(
            "/transactions/undo",
            json={field: transaction[field] for field in keep},
            headers=who.auth,
        )
        assert response.status_code == 201, response.text

    # Still pending on Bea's side.
    await edit(ame, mirrored, description="Dinner")
    assert notifier.take() == []
    await edit(ame, mirrored, amount="21.00")
    assert notifier.take() == [{bea.id}]
    await edit(ame, private, amount="21.00")
    assert notifier.take() == []
    await client.delete(f"/transactions/{mirrored['id']}", headers=ame.auth)
    notifier.take()
    await undo(ame, {**mirrored, "amount": "21.00"})
    assert notifier.take() == [{bea.id}]

    # A pair: Bea Approves, then each change is proposed.
    (draft,) = (await client.get("/draft-transactions", headers=bea.auth)).json()
    approved = await client.post(
        f"/draft-transactions/{draft['id']}/approve",
        json={
            "type": "transfer",
            "amount": "21.00",
            "date": "2026-03-02",
            "source_wallet_id": draft["source_wallet_id"],
            "destination_wallet_id": bea_bank,
        },
        headers=bea.auth,
    )
    assert approved.status_code == 201, approved.text
    twin = approved.json()
    notifier.take()

    await edit(ame, mirrored, amount="22.00")
    assert notifier.take() == [{bea.id}]
    (replacement,) = (await client.get("/draft-transactions", headers=bea.auth)).json()
    settled = await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": replacement["bundle_key"]},
        headers=bea.auth,
    )
    assert settled.status_code == 201, settled.text
    assert notifier.take() == [{ame.id}]

    await edit(bea, twin, amount="23.00")
    assert notifier.take() == [{ame.id}]
    gone = await client.delete(f"/transactions/{twin['id']}", headers=bea.auth)
    assert gone.status_code == 200, gone.text
    assert notifier.take() == [{ame.id}]
    await undo(bea, {**twin, "amount": "23.00"})
    assert notifier.take() == [{ame.id}]


async def test_a_restore_signals_the_accounts_holding_a_mirror_of_what_it_replaced(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    group, ame, bea, cleo = await _group_of_three(client)
    backup = await client.get("/backup/export", headers=cleo.auth)
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    notifier.take()

    # Cleo has mirrored nothing: her Restore is her own business.
    restored = await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", backup.content, xlsx)},
        headers=cleo.auth,
    )
    assert restored.status_code == 200, restored.text
    assert notifier.take() == []

    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    await _pay(client, ame, bank, _member(group, "Bea")["wallet_id"])
    backup = await client.get("/backup/export", headers=ame.auth)
    notifier.take()

    restored = await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", backup.content, xlsx)},
        headers=ame.auth,
    )
    assert restored.status_code == 200, restored.text
    assert notifier.take() == [{bea.id}]


async def test_deleting_an_account_signals_whoever_held_a_mirror_with_it(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    """Dana and Ame no longer need a Group in common for this: Ame's
    Transaction was mirrored to Dana while they shared one, and it goes
    with Ame's Account like the pending mirror of it."""
    client, notifier = recorded
    ame = await _register(client, "ame")
    dana = await _register(client, "dana")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Dana")
    await _join(client, dana, group, "Dana")
    bank = await _wallet(client, ame, f"Signal conto {next(_UNIQUE)}")
    await _pay(client, ame, bank, _member(group, "Dana")["wallet_id"])
    notifier.take()

    assert (await client.delete("/auth/me", headers=ame.auth)).status_code == 204

    assert notifier.take() == [{dana.id}]
    assert (await client.get("/draft-transactions", headers=dana.auth)).json() == []


# -- The guard: no write route is left unclassified ---------------------------

# Routes whose write another Account sees. Each has a test above asserting
# exactly who it signals.
SIGNALLING = {
    ("POST", "/groups/{group_id}/members"),
    ("PATCH", "/groups/{group_id}/members/{member_id}"),
    ("DELETE", "/groups/{group_id}/members/{member_id}"),
    ("POST", "/groups/{group_id}/invitation/revoke"),
    ("POST", "/groups/{group_id}/leave"),
    ("POST", "/groups/{group_id}/shared-expenses"),
    ("PATCH", "/groups/{group_id}/shared-expenses/{shared_expense_id}"),
    ("DELETE", "/groups/{group_id}/shared-expenses/{shared_expense_id}"),
    ("POST", "/invitations/{token}/join"),
    # Only for a Draft that came from a Shared Expense or mirrors a
    # Transaction, and for one's own Draft Approved onto a Member's Contact
    # Wallet (issue #146).
    ("POST", "/draft-transactions/{draft_id}/approve"),
    ("POST", "/draft-transactions/approve-bundle"),
    # A Draft Shared Expense entering its Group (issue #149). Only the
    # Assistant writes one, so who is signalled — and that nobody is before
    # Approve — is asserted with the scripted model and a recording
    # notifier in test_draft_shared_expenses.py.
    ("POST", "/draft-shared-expenses/{draft_id}/approve"),
    ("DELETE", "/auth/me"),
    # Only when the Transaction is mirrored to another Account (issue #146):
    # recorded on a claimed Member's Contact Wallet, deleted while its
    # mirror is pending or Approved, or replaced by a Restore; and when its
    # amount or date is edited or its deletion undone (issue #147).
    ("POST", "/transactions"),
    ("DELETE", "/transactions/{transaction_id}"),
    ("PATCH", "/transactions/{transaction_id}"),
    ("POST", "/transactions/undo"),
    ("POST", "/backup/restore"),
}

# Routes whose write touches the caller's own data only.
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
    # A Draft Shared Expense is its author's own until Approve (issue #149).
    ("DELETE", "/draft-shared-expenses/{draft_id}"),
    ("PATCH", "/draft-shared-expenses/{draft_id}"),
    ("POST", "/draft-transactions"),
    ("DELETE", "/draft-transactions/{draft_id}"),
    ("PATCH", "/draft-transactions/{draft_id}"),
    ("POST", "/groups"),
    ("POST", "/groups/{group_id}/members/{member_id}/link"),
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
    ("POST", "/wallets"),
    ("POST", "/wallets/undo"),
    ("DELETE", "/wallets/{wallet_id}"),
    ("PATCH", "/wallets/{wallet_id}"),
    ("POST", "/wallets/{wallet_id}/freeze"),
    ("POST", "/wallets/{wallet_id}/unfreeze"),
}


def test_every_write_route_says_whether_it_signals(database_url: str) -> None:
    """A new write route must be put in one of the two lists above (and, in
    the first, covered by a test with the recording notifier): see
    `app/change_signal.py` and docs/agents/working-in-this-repo.md. A
    route that starts reaching other Accounts moves to the first list."""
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
    unclassified = writes - SIGNALLING - OWN_DATA_ONLY
    assert unclassified == set(), (
        "say whether these writes signal other Accounts (issue #148): "
        f"{sorted(unclassified)}"
    )
    assert (SIGNALLING | OWN_DATA_ONLY) - writes == set(), "a listed route is gone"
    assert SIGNALLING & OWN_DATA_ONLY == set()
