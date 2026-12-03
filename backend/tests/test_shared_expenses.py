"""Shared Expenses through the HTTP seam (issue #141, ADR-0039): one paid
by its author, split equally.

Every test registers its own Accounts and drives the rules with two or more
of them signed in on the same client: the author, whose own Transactions
exist on Save, and the others, who only ever receive a Draft Transaction.
Emails are prefixed `shared-` and unique per test: the database is shared
for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

Auth = dict[str, str]


async def _register(client: AsyncClient, name: str) -> Auth:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={"email": f"shared-{name}@example.com", "password": "hunter2-hunter2"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_group(client: AsyncClient, auth: Auth, me: str = "Ame") -> dict:
    response = await client.post(
        "/groups", json={"name": "Sardinia", "member_name": me}, headers=auth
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


async def _category(client: AsyncClient, auth: Auth, name: str) -> int:
    response = await client.post(
        "/categories",
        json={"name": name, "type": "expense", "color": "#ef4444"},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _balances(client: AsyncClient, auth: Auth) -> dict[str, Decimal]:
    response = await client.get("/wallets", headers=auth)
    assert response.status_code == 200
    return {wallet["name"]: Decimal(wallet["balance"]) for wallet in response.json()}


async def _net_worth(client: AsyncClient, auth: Auth) -> Decimal:
    response = await client.get("/dashboard/summary", headers=auth)
    assert response.status_code == 200, response.text
    return Decimal(response.json()["net_worth"])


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
    (nobody's), in that Member order. Returns Ame, Marco and the Group as
    Ame sees it."""
    ame = await _register(client, f"{topic}-ame")
    marco = await _register(client, f"{topic}-marco")
    group = await _create_group(client, ame)
    await _add_member(client, ame, group["id"], "Marco")
    group = await _add_member(client, ame, group["id"], "Chiara")
    await _join(client, marco, group, "Marco")
    return ame, marco, await _read_group(client, ame, group["id"])


async def _enter(
    client: AsyncClient,
    auth: Auth,
    group: dict,
    *,
    amount: str,
    members: list[str],
    wallet_id: int | None,
    category_id: int | None = None,
    payer: str = "Ame",
    date: str = "2026-12-01",
    description: str = "Dinner",
):
    return await client.post(
        f"/groups/{group['id']}/shared-expenses",
        json={
            "date": date,
            "amount": amount,
            "description": description,
            "payer_member_id": _member(group, payer)["id"],
            "member_ids": [_member(group, name)["id"] for name in members],
            "wallet_id": wallet_id,
            "category_id": category_id,
        },
        headers=auth,
    )


def _shares(group: dict, shared_expense: dict) -> dict[str, str]:
    names = {member["id"]: member["name"] for member in group["members"]}
    return {names[share["member_id"]]: share["amount"] for share in shared_expense["shares"]}


async def test_the_group_page_lists_a_shared_expense_with_its_payer_shares_and_author(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "list")
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    response = await _enter(
        client, ame, group, amount="60.00", members=["Ame", "Marco", "Chiara"], wallet_id=bank
    )

    assert response.status_code == 201, response.text
    for auth in (ame, marco):
        page = await _read_group(client, auth, group["id"])
        (entry,) = page["shared_expenses"]
        assert (entry["date"], entry["amount"], entry["description"]) == (
            "2026-12-01",
            "60.00",
            "Dinner",
        )
        assert entry["payer_member_id"] == _member(group, "Ame")["id"]
        assert entry["entered_by_member_id"] == _member(group, "Ame")["id"]
        assert _shares(page, entry) == {"Ame": "20.00", "Marco": "20.00", "Chiara": "20.00"}
