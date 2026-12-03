"""A Restore and the Groups of the restoring Account, over the HTTP seam
(issue #150, ADR-0030/0037).

A Backup carries nothing shared and a Restore rewrites nothing shared: the
Account keeps its claims, and each other Member is re-attached to the
restored Contact Wallet of the same name, or left for the Account to answer.

Every test registers its own Accounts, two or more signed in on the same
client. Emails are prefixed `grouprestore-`: the database is shared for the
whole session.
"""

from io import BytesIO

from httpx import AsyncClient
from openpyxl import load_workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _register(client: AsyncClient, name: str) -> dict[str, str]:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={
            "email": f"grouprestore-{name}@example.com",
            "password": "hunter2-hunter2",
        },
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_group(
    client: AsyncClient, auth: dict[str, str], name: str = "Sardinia", me: str = "Ame"
) -> dict:
    response = await client.post(
        "/groups", json={"name": name, "member_name": me}, headers=auth
    )
    assert response.status_code == 201
    return response.json()


async def _add_member(
    client: AsyncClient, auth: dict[str, str], group_id: int, name: str
) -> dict:
    response = await client.post(
        f"/groups/{group_id}/members", json={"name": name}, headers=auth
    )
    assert response.status_code == 201
    return response.json()


async def _read_group(client: AsyncClient, auth: dict[str, str], group_id: int) -> dict:
    response = await client.get(f"/groups/{group_id}", headers=auth)
    assert response.status_code == 200
    return response.json()


async def _join(
    client: AsyncClient, auth: dict[str, str], token: str, **how: object
) -> dict:
    response = await client.post(f"/invitations/{token}/join", json=how, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _wallets(client: AsyncClient, auth: dict[str, str]) -> list[dict]:
    response = await client.get("/wallets?include_frozen=true", headers=auth)
    assert response.status_code == 200
    return response.json()


async def _wallet_id(client: AsyncClient, auth: dict[str, str], name: str) -> int:
    return next(
        wallet["id"] for wallet in await _wallets(client, auth) if wallet["name"] == name
    )


async def _wallet_names(client: AsyncClient, auth: dict[str, str]) -> list[str]:
    return sorted(wallet["name"] for wallet in await _wallets(client, auth))


def _member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def _backup(client: AsyncClient, auth: dict[str, str]) -> bytes:
    response = await client.get("/backup/export", headers=auth)
    assert response.status_code == 200
    return response.content


async def _restore(client: AsyncClient, auth: dict[str, str], content: bytes) -> None:
    response = await client.post(
        "/backup/restore", files={"file": ("backup.xlsx", content, XLSX)}, headers=auth
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ok"


async def test_a_restore_links_each_member_to_the_restored_contact_wallet_of_its_name(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "relink")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Marco")
    group = await _add_member(client, ame, group["id"], "Chiara")
    before = {
        "Marco": _member(group, "Marco")["wallet_id"],
        "Chiara": _member(group, "Chiara")["wallet_id"],
    }

    await _restore(client, ame, await _backup(client, ame))

    after = await _read_group(client, ame, group["id"])
    marco = await _wallet_id(client, ame, "Marco")
    chiara = await _wallet_id(client, ame, "Chiara")
    # A Restore rebuilds every Wallet under a new id (ADR-0030).
    assert marco != before["Marco"] and chiara != before["Chiara"]
    assert _member(after, "Marco")["wallet_id"] == marco
    assert _member(after, "Chiara")["wallet_id"] == chiara
    assert _member(after, "Marco")["match_wallet_id"] is None
    assert await _wallet_names(client, ame) == ["Chiara", "Marco"]
