"""Groups and Members through the HTTP seam (issue #139, ADR-0037/0038).

Every test registers its own Accounts — a Group is the one thing two
Accounts can both be asked about, so the rules are driven by two or more
signed-in Accounts on the same client, each with its own token. Emails are
prefixed `groups-` and unique per test: the database is shared for the
whole session.
"""

from httpx import AsyncClient


async def _register(client: AsyncClient, name: str) -> dict[str, str]:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={"email": f"groups-{name}@example.com", "password": "hunter2-hunter2"},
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
