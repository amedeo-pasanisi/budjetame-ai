"""What a test about more than one Account does before its own subject,
through the HTTP seam (issue #152): register an Account, give it a Wallet or
a Category, read a Wallet's ledger back. One copy, so a change to those
calls is made once.

The database is shared for the whole session: each test file registers
under its own email `prefix` and names its Wallets and Categories with its
own topic; `register_person` adds a counter so a name can repeat.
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


def headers(who: Who) -> Auth:
    return who.auth if isinstance(who, Person) else who


def unique(name: str) -> str:
    """`name` with a number no other call got: Wallet and Category names
    are unique per Account, emails across the whole suite."""
    return f"{name} {next(_UNIQUE)}"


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
    client: AsyncClient,
    who: Who,
    name: str,
    type: str = "checking",
    opening_balance: str = "0.00",
) -> int:
    """A Wallet of the Account, as its id. A Contact Wallet takes no
    Opening Balance."""
    response = await client.post(
        "/wallets",
        json={"name": name, "type": type, "opening_balance": opening_balance},
        headers=headers(who),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create_category(
    client: AsyncClient, who: Who, name: str, type: str = "expense"
) -> int:
    response = await client.post(
        "/categories",
        json={"name": name, "type": type, "color": "#ef4444"},
        headers=headers(who),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def transactions_on(client: AsyncClient, who: Who, wallet_id: int) -> list[dict]:
    """The Wallet's Transactions, newest first: read through the filter,
    because the ledger is paginated."""
    response = await client.get(
        "/transactions", params={"wallet_id": wallet_id}, headers=headers(who)
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def wallet_balance(client: AsyncClient, who: Who, wallet_id: int) -> str:
    response = await client.get(
        "/wallets", params={"include_frozen": "true"}, headers=headers(who)
    )
    assert response.status_code == 200, response.text
    return next(w["balance"] for w in response.json() if w["id"] == wallet_id)
