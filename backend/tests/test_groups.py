"""Groups and Members through the HTTP seam (issue #139, ADR-0037/0038).

Every test registers its own Accounts — a Group is the one thing two
Accounts can both be asked about, so the rules are driven by two or more
signed-in Accounts on the same client, each with its own token. Emails are
prefixed `groups-` and unique per test: the database is shared for the
whole session.
"""

from functools import partial

from httpx import AsyncClient

from group_helpers import (
    add_member as _add_member,
    join as _join,
    create_group as _create_group,
    register,
)


_register = partial(register, prefix="groups")


async def _contact_wallet(client: AsyncClient, auth: dict[str, str], name: str) -> int:
    response = await client.post(
        "/wallets", json={"name": name, "type": "contact"}, headers=auth
    )
    assert response.status_code == 201
    return response.json()["id"]


async def _wallet_names(client: AsyncClient, auth: dict[str, str]) -> list[str]:
    response = await client.get("/wallets?include_frozen=true", headers=auth)
    return sorted(wallet["name"] for wallet in response.json())


async def test_groups_require_authentication(client: AsyncClient) -> None:
    assert (await client.get("/groups")).status_code == 401
    assert (
        await client.post("/groups", json={"name": "Trip", "member_name": "Me"})
    ).status_code == 401


async def test_creating_a_group_makes_me_its_first_member_claimed_by_me(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "create")

    group = await _create_group(client, auth, name="Sardinia", me="Ame")

    assert group["name"] == "Sardinia"
    assert [
        (m["name"], m["position"], m["claimed"], m["is_me"], m["wallet_id"])
        for m in group["members"]
    ] == [("Ame", 0, True, True, None)]

    read = await client.get(f"/groups/{group['id']}", headers=auth)
    assert read.status_code == 200
    assert read.json() == group


async def test_the_list_holds_only_the_groups_i_have_a_claim_in(
    client: AsyncClient,
) -> None:
    mine = await _register(client, "list-mine")
    other = await _register(client, "list-other")
    first = await _create_group(client, mine, name="Flat")
    second = await _create_group(client, mine, name="Trip")
    await _create_group(client, other, name="Not mine")

    response = await client.get("/groups", headers=mine)

    assert response.status_code == 200
    assert response.json() == [
        {"id": first["id"], "name": "Flat", "member_count": 1},
        {"id": second["id"], "name": "Trip", "member_count": 1},
    ]


async def test_a_group_needs_a_name_and_my_name_in_it(client: AsyncClient) -> None:
    auth = await _register(client, "blank")

    for payload in (
        {"name": "  ", "member_name": "Ame"},
        {"name": "Trip", "member_name": " "},
        {"name": "Trip"},
    ):
        response = await client.post("/groups", json=payload, headers=auth)
        assert response.status_code == 422


def _members(group: dict) -> list[tuple[str, int, bool]]:
    return [(m["name"], m["position"], m["claimed"]) for m in group["members"]]


async def test_adding_a_member_by_picking_a_contact_wallet_links_that_wallet(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "pick")
    wallet_id = await _contact_wallet(client, auth, "Marco")
    group = await _create_group(client, auth)

    response = await client.post(
        f"/groups/{group['id']}/members", json={"wallet_id": wallet_id}, headers=auth
    )

    assert response.status_code == 201
    added = response.json()["members"][1]
    assert (added["name"], added["position"], added["claimed"], added["is_me"]) == (
        "Marco",
        1,
        False,
        False,
    )
    assert added["wallet_id"] == wallet_id
    # Picking links the Wallet that was there: none is created.
    assert await _wallet_names(client, auth) == ["Marco"]


async def test_adding_a_member_by_typing_a_name_creates_its_contact_wallet(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "type")
    group = await _create_group(client, auth)

    response = await client.post(
        f"/groups/{group['id']}/members", json={"name": "Chiara"}, headers=auth
    )

    assert response.status_code == 201
    added = response.json()["members"][1]
    wallets = (await client.get("/wallets", headers=auth)).json()
    assert [(w["id"], w["name"], w["type"], w["balance"]) for w in wallets] == [
        (added["wallet_id"], "Chiara", "contact", "0.00")
    ]


async def test_a_typed_name_matching_one_of_my_contact_wallets_is_refused(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "match")
    await _contact_wallet(client, auth, "Marco")
    group = await _create_group(client, auth)

    response = await client.post(
        f"/groups/{group['id']}/members", json={"name": "marco"}, headers=auth
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "You already have a Contact Wallet named Marco: "
        "pick it from your Contact Wallets instead"
    )
    # Nothing was linked, created or renamed.
    read = (await client.get(f"/groups/{group['id']}", headers=auth)).json()
    assert _members(read) == [("Ame", 0, True)]
    assert await _wallet_names(client, auth) == ["Marco"]


async def test_a_typed_name_held_by_a_wallet_of_another_type_is_refused(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "othertype")
    created = await client.post(
        "/wallets", json={"name": "Revolut", "type": "checking"}, headers=auth
    )
    assert created.status_code == 201
    group = await _create_group(client, auth)

    response = await client.post(
        f"/groups/{group['id']}/members", json={"name": "Revolut"}, headers=auth
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "A Wallet with this name already exists"
    read = (await client.get(f"/groups/{group['id']}", headers=auth)).json()
    assert _members(read) == [("Ame", 0, True)]


async def test_only_an_active_contact_wallet_of_mine_can_be_picked(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "pickable")
    stranger = await _register(client, "pickable-stranger")
    group = await _create_group(client, auth)
    url = f"/groups/{group['id']}/members"
    cash = await client.post(
        "/wallets", json={"name": "Pocket", "type": "cash"}, headers=auth
    )
    frozen_id = await _contact_wallet(client, auth, "Gone")
    await client.post(f"/wallets/{frozen_id}/freeze", headers=auth)
    foreign_id = await _contact_wallet(client, stranger, "Theirs")

    not_contact = await client.post(
        url, json={"wallet_id": cash.json()["id"]}, headers=auth
    )
    frozen = await client.post(url, json={"wallet_id": frozen_id}, headers=auth)
    foreign = await client.post(url, json={"wallet_id": foreign_id}, headers=auth)
    missing = await client.post(url, json={"wallet_id": 987654321}, headers=auth)
    both = await client.post(
        url, json={"wallet_id": frozen_id, "name": "Gone"}, headers=auth
    )
    neither = await client.post(url, json={}, headers=auth)

    assert (not_contact.status_code, not_contact.json()["detail"]) == (
        422,
        "Only a Contact Wallet can stand for a Member",
    )
    assert (frozen.status_code, frozen.json()["detail"]) == (
        422,
        "Frozen Wallets are read-only",
    )
    assert foreign.status_code == 403
    assert missing.status_code == 403
    assert both.status_code == 422
    assert neither.status_code == 422
    read = (await client.get(f"/groups/{group['id']}", headers=auth)).json()
    assert _members(read) == [("Ame", 0, True)]


async def test_a_contact_wallet_stands_for_one_member_of_a_group_and_for_many_groups(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "twice")
    wallet_id = await _contact_wallet(client, auth, "Marco")
    first = await _create_group(client, auth, name="Flat")
    second = await _create_group(client, auth, name="Trip")
    picked = await client.post(
        f"/groups/{first['id']}/members", json={"wallet_id": wallet_id}, headers=auth
    )
    assert picked.status_code == 201
    # Renamed in the Group, so the name no longer says it is the same Wallet.
    member_id = picked.json()["members"][1]["id"]
    await client.patch(
        f"/groups/{first['id']}/members/{member_id}",
        json={"name": "Marco R."},
        headers=auth,
    )

    again = await client.post(
        f"/groups/{first['id']}/members", json={"wallet_id": wallet_id}, headers=auth
    )
    elsewhere = await client.post(
        f"/groups/{second['id']}/members", json={"wallet_id": wallet_id}, headers=auth
    )

    assert (again.status_code, again.json()["detail"]) == (
        422,
        "This Contact Wallet is already a Member of the Group",
    )
    assert elsewhere.status_code == 201
    assert elsewhere.json()["members"][1]["wallet_id"] == wallet_id


async def test_member_names_are_unique_within_a_group_case_insensitively(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "unique")
    group = await _create_group(client, auth, me="Ame")
    other = await _create_group(client, auth, name="Other", me="Ame")
    url = f"/groups/{group['id']}/members"
    assert (
        await client.post(url, json={"name": "Chiara"}, headers=auth)
    ).status_code == 201
    mine_id = await _contact_wallet(client, auth, "AME")

    # My own Member's name, through a picked Wallet.
    picked = await client.post(url, json={"wallet_id": mine_id}, headers=auth)
    # A name another Member has, typed: no Wallet may be left behind.
    await client.patch(
        f"{url}/{group['members'][0]['id']}", json={"name": "Luca"}, headers=auth
    )
    typed = await client.post(url, json={"name": "luca "}, headers=auth)

    assert picked.status_code == 409
    assert picked.json()["detail"] == "A Member with this name already exists in the Group"
    assert typed.status_code == 409
    assert typed.json()["detail"] == "A Member with this name already exists in the Group"
    read = (await client.get(f"/groups/{group['id']}", headers=auth)).json()
    assert _members(read) == [("Luca", 0, True), ("Chiara", 1, False)]
    assert await _wallet_names(client, auth) == ["AME", "Chiara"]
    # The same name is free in another Group.
    assert other["members"][0]["name"] == "Ame"


async def test_a_member_can_be_renamed_and_its_contact_wallet_keeps_its_name(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "rename")
    group = await _create_group(client, auth)
    url = f"/groups/{group['id']}/members"
    added = (await client.post(url, json={"name": "Chiaara"}, headers=auth)).json()
    await client.post(url, json={"name": "Marco"}, headers=auth)
    member = added["members"][1]

    renamed = await client.patch(
        f"{url}/{member['id']}", json={"name": "Chiara"}, headers=auth
    )
    recased = await client.patch(
        f"{url}/{member['id']}", json={"name": "CHIARA"}, headers=auth
    )
    taken = await client.patch(
        f"{url}/{member['id']}", json={"name": "marco"}, headers=auth
    )
    blank = await client.patch(f"{url}/{member['id']}", json={"name": " "}, headers=auth)

    assert renamed.status_code == 200
    assert renamed.json()["members"][1]["name"] == "Chiara"
    assert recased.status_code == 200
    assert taken.status_code == 409
    assert blank.status_code == 422
    read = (await client.get(f"/groups/{group['id']}", headers=auth)).json()
    assert _members(read) == [
        ("Ame", 0, True),
        ("CHIARA", 1, False),
        ("Marco", 2, False),
    ]
    assert read["members"][1]["wallet_id"] == member["wallet_id"]
    assert await _wallet_names(client, auth) == ["Chiaara", "Marco"]


async def test_removing_a_member_keeps_the_order_of_the_others_and_its_wallet(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "remove")
    group = await _create_group(client, auth)
    url = f"/groups/{group['id']}/members"
    for name in ("Chiara", "Marco", "Luca"):
        added = (await client.post(url, json={"name": name}, headers=auth)).json()
    marco = added["members"][2]

    removed = await client.delete(f"{url}/{marco['id']}", headers=auth)
    again = await client.delete(f"{url}/{marco['id']}", headers=auth)
    later = await client.post(url, json={"name": "Sara"}, headers=auth)

    assert removed.status_code == 204
    assert again.status_code == 403
    # Positions are never reused or renumbered: the Member order is stable.
    assert _members(later.json()) == [
        ("Ame", 0, True),
        ("Chiara", 1, False),
        ("Luca", 3, False),
        ("Sara", 4, False),
    ]
    assert await _wallet_names(client, auth) == ["Chiara", "Luca", "Marco", "Sara"]
    summary = (await client.get("/groups", headers=auth)).json()
    assert summary == [{"id": group["id"], "name": "Sardinia", "member_count": 4}]


async def test_a_claimed_member_cannot_be_removed(client: AsyncClient) -> None:
    auth = await _register(client, "remove-claimed")
    group = await _create_group(client, auth)
    me = group["members"][0]

    response = await client.delete(
        f"/groups/{group['id']}/members/{me['id']}", headers=auth
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "A Member claimed by an Account cannot be removed"
    assert (await client.get(f"/groups/{group['id']}", headers=auth)).status_code == 200


async def test_an_account_with_no_claim_gets_403_on_every_group_endpoint(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "authz-owner")
    outsider = await _register(client, "authz-outsider")
    group = await _create_group(client, owner)
    url = f"/groups/{group['id']}"
    added = (
        await client.post(f"{url}/members", json={"name": "Chiara"}, headers=owner)
    ).json()
    member_id = added["members"][1]["id"]
    outsider_wallet = await _contact_wallet(client, outsider, "Marco")
    outsider_group = await _create_group(client, outsider, name="Elsewhere")
    missing = "/groups/987654321"

    for base in (url, missing):
        responses = [
            await client.get(base, headers=outsider),
            await client.post(
                f"{base}/members", json={"name": "Intruder"}, headers=outsider
            ),
            await client.post(
                f"{base}/members", json={"wallet_id": outsider_wallet}, headers=outsider
            ),
            await client.patch(
                f"{base}/members/{member_id}", json={"name": "Hacked"}, headers=outsider
            ),
            await client.delete(f"{base}/members/{member_id}", headers=outsider),
        ]
        # Foreign and missing are the same refusal, body included.
        assert [r.status_code for r in responses] == [403] * 5
        assert {r.json()["detail"] for r in responses} == {"Group not found"}

    # A Member of a Group I am not in cannot be reached through one I am in.
    crossed = f"/groups/{outsider_group['id']}/members/{member_id}"
    assert (
        await client.patch(crossed, json={"name": "Hacked"}, headers=outsider)
    ).status_code == 403
    assert (await client.delete(crossed, headers=outsider)).status_code == 403

    # Nothing moved, and the outsider's list never shows the Group.
    read = (await client.get(url, headers=owner)).json()
    assert _members(read) == [("Ame", 0, True), ("Chiara", 1, False)]
    assert [g["name"] for g in (await client.get("/groups", headers=outsider)).json()] == [
        "Elsewhere"
    ]
    assert await _wallet_names(client, outsider) == ["Marco"]


async def test_any_account_in_a_group_renames_it_for_everyone(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "rename-group-ame")
    marco = await _register(client, "rename-group-marco")
    outsider = await _register(client, "rename-group-outsider")
    group = await _create_group(client, ame, name="Sardinia")
    group = await _add_member(client, ame, group["id"], "Marco")
    await _join(client, marco, group, "Marco")
    url = f"/groups/{group['id']}"

    renamed = await client.patch(url, json={"name": "  Sardinia 2026 "}, headers=marco)

    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Sardinia 2026"
    # Nothing else of the Group changed, and everyone in it reads the new name.
    assert [m["name"] for m in renamed.json()["members"]] == ["Ame", "Marco"]
    assert renamed.json()["invitation_token"] == group["invitation_token"]
    assert (await client.get(url, headers=ame)).json()["name"] == "Sardinia 2026"
    assert [g["name"] for g in (await client.get("/groups", headers=ame)).json()] == [
        "Sardinia 2026"
    ]

    # An Account outside the Group cannot, and a Group needs a name.
    assert (
        await client.patch(url, json={"name": "Hacked"}, headers=outsider)
    ).status_code == 403
    assert (await client.patch(url, json={"name": "  "}, headers=ame)).status_code == 422
    assert (await client.patch(url, json={"name": "x" * 81}, headers=ame)).status_code == 422
    assert (await client.patch("/groups/999999999", json={"name": "No"}, headers=ame)).status_code == 403
    assert (await client.get(url, headers=ame)).json()["name"] == "Sardinia 2026"


async def test_no_group_response_exposes_an_account_email_or_id(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "privacy")
    group = await _create_group(client, auth)
    added = await client.post(
        f"/groups/{group['id']}/members", json={"name": "Chiara"}, headers=auth
    )
    listed = await client.get("/groups", headers=auth)

    assert set(added.json()) == {
        "id",
        "name",
        "invitation_token",
        "members",
        "shared_expenses",
        "tally",
    }
    for member in added.json()["members"]:
        assert set(member) == {
            "id",
            "name",
            "position",
            "claimed",
            "is_me",
            "wallet_id",
            "match_wallet_id",
            "wallet_balance",
        }
    for response in (added, listed):
        assert "groups-privacy@example.com" not in response.text
        assert "account" not in response.text
