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


async def test_a_restore_matches_member_and_wallet_names_case_insensitively(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "case")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Marco")
    renamed = await client.patch(
        f"/groups/{group['id']}/members/{_member(group, 'Marco')['id']}",
        json={"name": "MARCO"},
        headers=ame,
    )
    assert renamed.status_code == 200

    await _restore(client, ame, await _backup(client, ame))

    after = await _read_group(client, ame, group["id"])
    assert _member(after, "MARCO")["wallet_id"] == await _wallet_id(
        client, ame, "Marco"
    )
    assert await _wallet_names(client, ame) == ["Marco"]


async def test_a_member_with_no_restored_contact_wallet_of_its_name_is_asked_about(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "ask")
    group = await _create_group(client, ame)
    await client.post(
        "/wallets", json={"name": "Old friend", "type": "contact"}, headers=ame
    )
    backup = await _backup(client, ame)
    # Two Members, and their Contact Wallets, that the Backup knows nothing of.
    group = await _add_member(client, ame, group["id"], "Marco")
    group = await _add_member(client, ame, group["id"], "Chiara")

    await _restore(client, ame, backup)

    # Opening the Group, however often, gives them no Wallet silently.
    await _read_group(client, ame, group["id"])
    after = await _read_group(client, ame, group["id"])
    for name in ("Marco", "Chiara"):
        assert _member(after, name)["wallet_id"] is None
        assert _member(after, name)["match_wallet_id"] is None
    assert await _wallet_names(client, ame) == ["Old friend"]

    # The answer is the Account's: one of its Contact Wallets, or a new one.
    old_friend = await _wallet_id(client, ame, "Old friend")
    same = await client.post(
        f"/groups/{group['id']}/members/{_member(after, 'Marco')['id']}/link",
        json={"wallet_id": old_friend},
        headers=ame,
    )
    assert same.status_code == 200, same.text
    assert _member(same.json(), "Marco")["wallet_id"] == old_friend
    new = await client.post(
        f"/groups/{group['id']}/members/{_member(after, 'Chiara')['id']}/link",
        json={"name": "Chiara"},
        headers=ame,
    )
    assert new.status_code == 200, new.text
    assert _member(new.json(), "Chiara")["wallet_id"] == await _wallet_id(
        client, ame, "Chiara"
    )
    assert await _wallet_names(client, ame) == ["Chiara", "Old friend"]
    again = await client.post(
        f"/groups/{group['id']}/members/{_member(after, 'Chiara')['id']}/link",
        json={"name": "Chiara two"},
        headers=ame,
    )
    assert again.status_code == 422


async def test_a_restore_keeps_my_claims_and_touches_nothing_of_the_other_accounts(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "claims-ame")
    marco = await _register(client, "claims-marco")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Marco")
    group = await _add_member(client, ame, group["id"], "Chiara")
    await _join(
        client, marco, group["invitation_token"], member_id=_member(group, "Marco")["id"]
    )
    solo = await _create_group(client, marco, name="Flat", me="Marco")
    solo = await _add_member(client, marco, solo["id"], "Dario")
    marcos_view = await _read_group(client, marco, group["id"])
    marcos_wallets = await _wallets(client, marco)
    shared = [
        (member["id"], member["name"], member["position"], member["claimed"])
        for member in marcos_view["members"]
    ]

    # Ame goes back to a Backup taken before the Group existed for her.
    empty = await _register(client, "claims-empty")
    await _restore(client, ame, await _backup(client, empty))

    listed = await client.get("/groups", headers=ame)
    assert [(g["id"], g["member_count"]) for g in listed.json()] == [(group["id"], 3)]
    after = await _read_group(client, ame, group["id"])
    assert after["name"] == "Sardinia"
    assert after["invitation_token"] == group["invitation_token"]
    assert [
        (member["id"], member["name"], member["position"], member["claimed"])
        for member in after["members"]
    ] == shared
    assert _member(after, "Ame")["is_me"] is True
    assert await _wallets(client, ame) == []

    assert await _read_group(client, marco, group["id"]) == marcos_view
    assert await _read_group(client, marco, solo["id"]) == solo
    assert await _wallets(client, marco) == marcos_wallets
    # A Group she is not in is no more hers after the Restore than before.
    assert (await client.get(f"/groups/{solo['id']}", headers=ame)).status_code == 403


async def test_a_relinked_contact_wallet_stands_for_its_member_again(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "stands")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Marco")

    await _restore(client, ame, await _backup(client, ame))

    (wallet,) = await _wallets(client, ame)
    assert wallet["groups"] == [{"id": group["id"], "name": "Sardinia"}]
    refused = await client.delete(f"/wallets/{wallet['id']}", headers=ame)
    assert refused.status_code == 422


async def test_a_backup_carries_no_group_member_or_link(client: AsyncClient) -> None:
    ame = await _register(client, "file")
    group = await _create_group(client, ame, name="Sardinia trip", me="Amedeo")
    group = await _add_member(client, ame, group["id"], "Marco")
    marco = _member(group, "Marco")
    await client.patch(
        f"/groups/{group['id']}/members/{marco['id']}",
        json={"name": "Marco of the trip"},
        headers=ame,
    )

    workbook = load_workbook(BytesIO(await _backup(client, ame)), read_only=True)
    try:
        assert sorted(workbook.sheetnames) == [
            "Categories",
            "Metadata",
            "Recurring Costs",
            "Recurring Incomes",
            "Skips",
            "Transactions",
            "Wallets",
        ]
        cells = [
            str(cell)
            for sheet in workbook.worksheets
            for row in sheet.iter_rows(values_only=True)
            for cell in row
            if cell is not None
        ]
    finally:
        workbook.close()
    # The Contact Wallet is the Account's own; nothing of the Group is there.
    assert "Marco" in cells
    for shared_text in (
        "Sardinia trip",
        "Amedeo",
        "Marco of the trip",
        group["invitation_token"],
    ):
        assert not any(shared_text in cell for cell in cells)
    # No column or value speaks of Groups (the origin marker is this test
    # Account's email, which happens to).
    assert not any(
        "group" in cell.lower() or "member" in cell.lower()
        for cell in cells
        if "@" not in cell
    )
