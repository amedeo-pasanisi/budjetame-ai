"""Mirroring a hand-recorded Transaction through the HTTP seam (issue #146,
ADR-0038/0039).

What I record by hand on the Contact Wallet of a Member another Account
claimed is proposed to that Account as a Draft Transaction carrying the
date and amount only. Once Approved, the two Transactions are a pair.

Every test registers its own Accounts, two or more signed in on the same
client. Emails are prefixed `mirror-` and unique per test: the database is
shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

Auth = dict[str, str]

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _register(client: AsyncClient, name: str) -> Auth:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={"email": f"mirror-{name}@example.com", "password": "hunter2-hunter2"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_group(
    client: AsyncClient, auth: Auth, me: str = "Ame", name: str = "Sardinia"
) -> dict:
    response = await client.post(
        "/groups", json={"name": name, "member_name": me}, headers=auth
    )
    assert response.status_code == 201
    return response.json()


async def _add_member(client: AsyncClient, auth: Auth, group_id: int, name: str) -> dict:
    response = await client.post(
        f"/groups/{group_id}/members", json={"name": name}, headers=auth
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _read_group(client: AsyncClient, auth: Auth, group_id: int) -> dict:
    response = await client.get(f"/groups/{group_id}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def _member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def _join(client: AsyncClient, auth: Auth, group: dict, name: str) -> dict:
    """Join by claiming the unclaimed Member `name`."""
    response = await client.post(
        f"/invitations/{group['invitation_token']}/join",
        json={"member_id": _member(group, name)["id"]},
        headers=auth,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _wallet(
    client: AsyncClient, auth: Auth, name: str, type: str = "checking", opening: str = "0.00"
) -> int:
    payload: dict[str, str] = {"name": name, "type": type}
    if type != "contact":
        payload["opening_balance"] = opening
    response = await client.post("/wallets", json=payload, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _wallet_id(client: AsyncClient, auth: Auth, name: str) -> int:
    response = await client.get("/wallets?include_frozen=true", headers=auth)
    assert response.status_code == 200
    return next(wallet["id"] for wallet in response.json() if wallet["name"] == name)


async def _balances(client: AsyncClient, auth: Auth) -> dict[str, Decimal]:
    response = await client.get("/wallets", headers=auth)
    assert response.status_code == 200
    return {wallet["name"]: Decimal(wallet["balance"]) for wallet in response.json()}


async def _transactions_on(client: AsyncClient, auth: Auth, wallet_id: int) -> list[dict]:
    response = await client.get(f"/transactions?wallet_id={wallet_id}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def _drafts(client: AsyncClient, auth: Auth) -> list[dict]:
    response = await client.get("/draft-transactions", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _trio(client: AsyncClient, topic: str) -> tuple[Auth, Auth, dict]:
    """Ame's Group with Marco (claimed by a second Account) and Chiara
    (nobody's). Ame has a Contact Wallet named after each, Marco one named
    Ame. Returns Ame, Marco and the Group as Ame sees it."""
    ame = await _register(client, f"{topic}-ame")
    marco = await _register(client, f"{topic}-marco")
    group = await _create_group(client, ame)
    await _add_member(client, ame, group["id"], "Marco")
    group = await _add_member(client, ame, group["id"], "Chiara")
    await _join(client, marco, group, "Marco")
    return ame, marco, await _read_group(client, ame, group["id"])


async def _transfer(
    client: AsyncClient,
    auth: Auth,
    source: int,
    destination: int,
    amount: str = "20.00",
    date: str = "2026-12-02",
    **more: object,
) -> dict:
    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": amount,
            "date": date,
            "source_wallet_id": source,
            "destination_wallet_id": destination,
            **more,
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _expense(
    client: AsyncClient,
    auth: Auth,
    wallet: int,
    amount: str = "3.50",
    date: str = "2026-12-02",
    **more: object,
) -> dict:
    response = await client.post(
        "/transactions",
        json={
            "type": "expense",
            "amount": amount,
            "date": date,
            "wallet_id": wallet,
            **more,
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_paying_a_member_back_reaches_them_as_a_draft_transfer_from_my_contact_wallet(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "payback")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    from_ame = await _wallet_id(client, marco, "Ame")

    await _transfer(client, ame, bank, to_marco, amount="20.00", date="2026-12-02")

    (draft,) = await _drafts(client, marco)
    assert (draft["type"], draft["amount"], draft["date"]) == (
        "transfer",
        "20.00",
        "2026-12-02",
    )
    # Marco received: from his Contact Wallet for me, to a Wallet he picks.
    assert draft["source_wallet_id"] == from_ame
    assert draft["destination_wallet_id"] is None
    assert draft["wallet_id"] is None
    assert draft["origin"] == "mirror"
    assert draft["purpose"] == "new"
    assert draft["entered_by"] == "Ame"
    # Nothing reaches Ame's own Drafts, and nothing is in Marco's ledger.
    assert await _drafts(client, ame) == []
    assert await _transactions_on(client, marco, from_ame) == []
