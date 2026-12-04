"""What every test with two or three Accounts does before its own subject,
through the HTTP seam (issue #152): register an Account, give it a Contact
Wallet, invite from it, open the invitation as another Account. One copy,
so a change to those calls is made once.

The database is shared for the whole session: each test file registers
under its own email `prefix`, and Wallet names are per Account, so two
Accounts of one test may reuse a name.
"""

import itertools
from typing import Union

from httpx import AsyncClient

Auth = dict[str, str]

_UNIQUE = itertools.count(1)


class Person:
    """A registered Account: its Authorization header and its id — the id
    only to compare with what a recording notifier was told."""

    def __init__(self, auth: Auth, account_id: int) -> None:
        self.auth = auth
        self.id = account_id


Who = Union[Auth, Person]


def _headers(who: Who) -> Auth:
    return who.auth if isinstance(who, Person) else who


async def register(client: AsyncClient, name: str, *, prefix: str) -> Auth:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={"email": f"{prefix}-{name}@example.com", "password": "hunter2-hunter2"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def register_person(client: AsyncClient, name: str, *, prefix: str) -> Person:
    """A fresh Account with its id, under an email no other test can have."""
    auth = await register(client, f"{name}-{next(_UNIQUE)}", prefix=prefix)
    me = await client.get("/auth/me", headers=auth)
    return Person(auth, me.json()["id"])


async def create_wallet(
    client: AsyncClient, who: Who, name: str, *, type: str = "contact"
) -> dict:
    response = await client.post(
        "/wallets", json={"name": name, "type": type}, headers=_headers(who)
    )
    assert response.status_code == 201, response.text
    return response.json()


async def wallets(client: AsyncClient, who: Who) -> list[dict]:
    """Every Wallet of the Account, frozen ones included."""
    response = await client.get("/wallets?include_frozen=true", headers=_headers(who))
    assert response.status_code == 200, response.text
    return response.json()


async def wallet(client: AsyncClient, who: Who, wallet_id: int) -> dict:
    return next(w for w in await wallets(client, who) if w["id"] == wallet_id)


async def invite(
    client: AsyncClient, who: Who, wallet_id: int, *, name: str = "Ame"
) -> str:
    """Create the Contact Wallet's invitation, typing `name`; its token."""
    response = await client.post(
        f"/wallets/{wallet_id}/invitation", json={"name": name}, headers=_headers(who)
    )
    assert response.status_code == 201, response.text
    return response.json()["invitation"]["token"]


async def accept(client: AsyncClient, who: Who, token: str, **how: object) -> dict:
    """Open an invitation, saying how: `wallet_id` to pick one of one's
    Contact Wallets, `name` to create one. The opener's linked Wallet."""
    response = await client.post(
        f"/invitations/{token}/accept", json=how, headers=_headers(who)
    )
    assert response.status_code == 200, response.text
    return response.json()


async def link(
    client: AsyncClient,
    inviter: Who,
    invitee: Who,
    *,
    inviter_name: str = "Ame",
    invitee_name: str = "Marco",
) -> tuple[dict, dict]:
    """Two Accounts tied by a Contact link: the inviter's Contact Wallet
    named `invitee_name`, the invitee's named `inviter_name` — each as its
    owner reads it afterwards."""
    mine = await create_wallet(client, inviter, invitee_name)
    token = await invite(client, inviter, mine["id"], name=inviter_name)
    theirs = await accept(client, invitee, token, name=inviter_name)
    return await wallet(client, inviter, mine["id"]), theirs


async def create_category(
    client: AsyncClient, who: Who, name: str, *, type: str = "expense"
) -> dict:
    response = await client.post(
        "/categories",
        json={"name": name, "type": type, "color": "#ef4444"},
        headers=_headers(who),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def transactions_on(client: AsyncClient, who: Who, wallet_id: int) -> list[dict]:
    """The Wallet's Transactions, newest first: read through the filter,
    because the ledger is paginated."""
    response = await client.get(
        "/transactions", params={"wallet_id": wallet_id}, headers=_headers(who)
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]
