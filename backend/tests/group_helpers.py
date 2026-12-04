"""What every Groups test does before its own subject, through the HTTP
seam (issue #138): register an Account, create a Group, add a Member, join,
read the Group back. One copy, so a change to those calls is made once.

The database is shared for the whole session: each test file registers
under its own email `prefix`, and a file whose names repeat asks for a
`unique` suffix.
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


async def create_group(
    client: AsyncClient, who: Who, *, me: str = "Ame", name: str = "Sardinia"
) -> dict:
    response = await client.post(
        "/groups", json={"name": name, "member_name": me}, headers=_headers(who)
    )
    assert response.status_code == 201, response.text
    return response.json()


async def add_member(client: AsyncClient, who: Who, group_id: int, name: str) -> dict:
    response = await client.post(
        f"/groups/{group_id}/members", json={"name": name}, headers=_headers(who)
    )
    assert response.status_code == 201, response.text
    return response.json()


async def read_group(client: AsyncClient, who: Who, group_id: int) -> dict:
    response = await client.get(f"/groups/{group_id}", headers=_headers(who))
    assert response.status_code == 200, response.text
    return response.json()


def member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def join(client: AsyncClient, who: Who, group: dict, name: str) -> dict:
    """Join by claiming the unclaimed Member `name`."""
    return await join_with(
        client, who, group["invitation_token"], member_id=member(group, name)["id"]
    )


async def join_with(client: AsyncClient, who: Who, token: str, **how: object) -> dict:
    """Join through an invitation token, saying how: `member_id` to claim
    a Member, `name` to add oneself."""
    response = await client.post(
        f"/invitations/{token}/join", json=how, headers=_headers(who)
    )
    assert response.status_code == 200, response.text
    return response.json()
