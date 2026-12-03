"""A Group's invitation link and joining through it, over the HTTP seam
(issue #140, ADR-0037/0038).

Every test registers its own Accounts and drives the rules with two or more
of them signed in on the same client, each with its own token. Emails are
prefixed `invite-` and unique per test: the database is shared for the
whole session.
"""

from httpx import AsyncClient


async def _register(client: AsyncClient, name: str) -> dict[str, str]:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={"email": f"invite-{name}@example.com", "password": "hunter2-hunter2"},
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


async def _contact_wallet(client: AsyncClient, auth: dict[str, str], name: str) -> int:
    response = await client.post(
        "/wallets", json={"name": name, "type": "contact"}, headers=auth
    )
    assert response.status_code == 201
    return response.json()["id"]


async def _wallets(client: AsyncClient, auth: dict[str, str]) -> list[dict]:
    response = await client.get("/wallets?include_frozen=true", headers=auth)
    assert response.status_code == 200
    return response.json()


async def _wallet_names(client: AsyncClient, auth: dict[str, str]) -> list[str]:
    return sorted(wallet["name"] for wallet in await _wallets(client, auth))


def _member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def _join(
    client: AsyncClient, auth: dict[str, str], token: str, **how: object
) -> dict:
    response = await client.post(f"/invitations/{token}/join", json=how, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_group_has_an_invitation_token_its_members_can_read(
    client: AsyncClient,
) -> None:
    auth = await _register(client, "token")

    group = await _create_group(client, auth)

    assert len(group["invitation_token"]) >= 20
    assert (await _read_group(client, auth, group["id"]))[
        "invitation_token"
    ] == group["invitation_token"]
    other = await _create_group(client, auth, name="Flat")
    assert other["invitation_token"] != group["invitation_token"]


async def test_the_invitation_shows_only_the_groups_name_and_its_unclaimed_members(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "preview-owner")
    guest = await _register(client, "preview-guest")
    group = await _create_group(client, owner, name="Sardinia", me="Ame")
    group = await _add_member(client, owner, group["id"], "Marco")
    group = await _add_member(client, owner, group["id"], "Chiara")

    response = await client.get(
        f"/invitations/{group['invitation_token']}", headers=guest
    )

    assert response.status_code == 200
    assert response.json() == {
        "group_name": "Sardinia",
        "unclaimed_members": [
            {"id": _member(group, "Marco")["id"], "name": "Marco"},
            {"id": _member(group, "Chiara")["id"], "name": "Chiara"},
        ],
        "joined_group_id": None,
    }


async def test_an_invitation_needs_a_signed_in_account_and_a_live_token(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "live-owner")
    guest = await _register(client, "live-guest")
    group = await _create_group(client, owner)
    token = group["invitation_token"]

    assert (await client.get(f"/invitations/{token}")).status_code == 401
    assert (
        await client.post(f"/invitations/{token}/join", json={"name": "Zoe"})
    ).status_code == 401
    unknown = await client.get("/invitations/not-a-token", headers=guest)
    assert unknown.status_code == 403
    assert (
        await client.post(
            "/invitations/not-a-token/join", json={"name": "Zoe"}, headers=guest
        )
    ).status_code == 403


async def test_revoking_replaces_the_link_and_the_old_one_stops_working(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "revoke-owner")
    guest = await _register(client, "revoke-guest")
    group = await _create_group(client, owner)
    old = group["invitation_token"]

    response = await client.post(
        f"/groups/{group['id']}/invitation/revoke", headers=owner
    )

    assert response.status_code == 200
    new = response.json()["invitation_token"]
    assert new != old
    assert (await _read_group(client, owner, group["id"]))["invitation_token"] == new
    assert (await client.get(f"/invitations/{old}", headers=guest)).status_code == 403
    assert (
        await client.post(f"/invitations/{old}/join", json={"name": "Zoe"}, headers=guest)
    ).status_code == 403
    assert (await client.get(f"/invitations/{new}", headers=guest)).status_code == 200


async def test_joining_by_claiming_an_unclaimed_member_shows_both_the_same_group(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "claim-owner")
    guest = await _register(client, "claim-guest")
    group = await _create_group(client, owner, name="Sardinia", me="Ame")
    group = await _add_member(client, owner, group["id"], "Marco")
    marco = _member(group, "Marco")

    joined = await _join(
        client, guest, group["invitation_token"], member_id=marco["id"]
    )

    assert joined["id"] == group["id"]
    assert [
        (m["name"], m["position"], m["claimed"], m["is_me"]) for m in joined["members"]
    ] == [("Ame", 0, True, False), ("Marco", 1, True, True)]
    seen_by_owner = await _read_group(client, owner, group["id"])
    assert [
        (m["name"], m["claimed"], m["is_me"]) for m in seen_by_owner["members"]
    ] == [("Ame", True, True), ("Marco", True, False)]
    # The owner's Contact Wallet for Marco is untouched by the claim.
    assert _member(seen_by_owner, "Marco")["wallet_id"] == marco["wallet_id"]
    assert (await client.get("/groups", headers=guest)).json() == [
        {"id": group["id"], "name": "Sardinia", "member_count": 2}
    ]
    preview = await client.get(
        f"/invitations/{group['invitation_token']}", headers=guest
    )
    assert preview.json() == {
        "group_name": "Sardinia",
        "unclaimed_members": [],
        "joined_group_id": group["id"],
    }


async def test_joining_under_a_new_name_adds_me_at_the_end_of_the_member_order(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "new-owner")
    guest = await _register(client, "new-guest")
    group = await _create_group(client, owner, me="Ame")
    await _add_member(client, owner, group["id"], "Marco")

    joined = await _join(client, guest, group["invitation_token"], name="Zoe")

    assert [
        (m["name"], m["position"], m["claimed"], m["is_me"]) for m in joined["members"]
    ] == [
        ("Ame", 0, True, False),
        ("Marco", 1, False, False),
        ("Zoe", 2, True, True),
    ]


async def test_a_join_is_refused_when_it_would_break_a_member_rule(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "refuse-owner")
    guest = await _register(client, "refuse-guest")
    late = await _register(client, "refuse-late")
    group = await _create_group(client, owner, me="Ame")
    group = await _add_member(client, owner, group["id"], "Marco")
    group = await _add_member(client, owner, group["id"], "Chiara")
    other_group = await _create_group(client, owner, name="Flat", me="Ame")
    other_group = await _add_member(client, owner, other_group["id"], "Elsewhere")
    token = group["invitation_token"]
    join = f"/invitations/{token}/join"
    await _join(client, guest, token, member_id=_member(group, "Marco")["id"])

    # One Account claims at most one Member per Group, the creator included.
    for auth, how in (
        (guest, {"member_id": _member(group, "Chiara")["id"]}),
        (guest, {"name": "Again"}),
        (owner, {"name": "Twice"}),
    ):
        response = await client.post(join, json=how, headers=auth)
        assert response.status_code == 422
        assert response.json()["detail"] == "You are already a Member of this Group"
    # A Member an Account claimed is taken.
    taken = await client.post(
        join, json={"member_id": _member(group, "Marco")["id"]}, headers=late
    )
    assert taken.status_code == 422
    assert taken.json()["detail"] == "This Member is already claimed by an Account"
    # A Member of another Group is as absent as one that does not exist.
    foreign = await client.post(
        join, json={"member_id": _member(other_group, "Elsewhere")["id"]}, headers=late
    )
    assert foreign.status_code == 403
    # A new name must be free in the Group, case-insensitively.
    assert (
        await client.post(join, json={"name": "chiara"}, headers=late)
    ).status_code == 409
    # Exactly one way in.
    for how in ({}, {"name": "Zoe", "member_id": 1}, {"name": "  "}):
        assert (await client.post(join, json=how, headers=late)).status_code == 422
    assert (await client.get("/groups", headers=late)).json() == []


async def test_joining_gives_me_a_contact_wallet_for_every_other_member(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "wallets-owner")
    guest = await _register(client, "wallets-guest")
    group = await _create_group(client, owner, me="Ame")
    group = await _add_member(client, owner, group["id"], "Marco")
    group = await _add_member(client, owner, group["id"], "Chiara")

    joined = await _join(
        client, guest, group["invitation_token"], member_id=_member(group, "Marco")["id"]
    )

    wallets = {w["name"]: w for w in await _wallets(client, guest)}
    assert sorted(wallets) == ["Ame", "Chiara"]
    assert {w["type"] for w in wallets.values()} == {"contact"}
    assert [(m["name"], m["wallet_id"], m["match_wallet_id"]) for m in joined["members"]] == [
        ("Ame", wallets["Ame"]["id"], None),
        ("Marco", None, None),
        ("Chiara", wallets["Chiara"]["id"], None),
    ]
    # The owner's ledger gained nothing from the join.
    assert await _wallet_names(client, owner) == ["Chiara", "Marco"]


async def test_a_member_named_like_one_of_my_contact_wallets_waits_for_my_answer(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "match-owner")
    guest = await _register(client, "match-guest")
    group = await _create_group(client, owner, me="Ame")
    await _add_member(client, owner, group["id"], "Marco")
    await _add_member(client, owner, group["id"], "Chiara")
    mine = await _contact_wallet(client, guest, "marco")

    joined = await _join(client, guest, group["invitation_token"], name="Zoe")

    # Nothing is reused or created for Marco until the guest says who it is.
    assert await _wallet_names(client, guest) == ["Ame", "Chiara", "marco"]
    marco = _member(joined, "Marco")
    assert (marco["wallet_id"], marco["match_wallet_id"]) == (None, mine)
    # Reading the Group again does not answer in the guest's place.
    again = await _read_group(client, guest, group["id"])
    assert _member(again, "Marco")["wallet_id"] is None
    assert await _wallet_names(client, guest) == ["Ame", "Chiara", "marco"]


async def test_same_person_links_my_existing_contact_wallet(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "same-owner")
    guest = await _register(client, "same-guest")
    group = await _create_group(client, owner, me="Ame")
    await _add_member(client, owner, group["id"], "Marco")
    mine = await _contact_wallet(client, guest, "Marco")
    joined = await _join(client, guest, group["invitation_token"], name="Zoe")
    marco = _member(joined, "Marco")

    response = await client.post(
        f"/groups/{group['id']}/members/{marco['id']}/link",
        json={"wallet_id": mine},
        headers=guest,
    )

    assert response.status_code == 200
    resolved = _member(response.json(), "Marco")
    assert (resolved["wallet_id"], resolved["match_wallet_id"]) == (mine, None)
    assert await _wallet_names(client, guest) == ["Ame", "Marco"]


async def test_someone_else_creates_a_contact_wallet_under_the_name_i_type(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "else-owner")
    guest = await _register(client, "else-guest")
    group = await _create_group(client, owner, me="Ame")
    await _add_member(client, owner, group["id"], "Marco")
    mine = await _contact_wallet(client, guest, "Marco")
    joined = await _join(client, guest, group["invitation_token"], name="Zoe")
    link = f"/groups/{group['id']}/members/{_member(joined, 'Marco')['id']}/link"

    # The other Marco needs a name no Wallet of mine has.
    taken = await client.post(link, json={"name": "marco"}, headers=guest)
    assert taken.status_code == 409
    assert taken.json()["detail"] == "A Wallet with this name already exists"

    response = await client.post(link, json={"name": "Marco B."}, headers=guest)

    assert response.status_code == 200
    wallets = {w["name"]: w["id"] for w in await _wallets(client, guest)}
    assert sorted(wallets) == ["Ame", "Marco", "Marco B."]
    resolved = _member(response.json(), "Marco")
    assert resolved["wallet_id"] == wallets["Marco B."] != mine
    # The Member keeps its name in the Group: only my Wallet is called otherwise.
    assert _member(await _read_group(client, owner, group["id"]), "Marco")
    # Answered once: the question is closed.
    closed = await client.post(link, json={"wallet_id": mine}, headers=guest)
    assert closed.status_code == 422


async def test_an_answer_must_be_an_active_contact_wallet_of_mine_free_in_the_group(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "answer-owner")
    guest = await _register(client, "answer-guest")
    group = await _create_group(client, owner, me="Ame")
    await _add_member(client, owner, group["id"], "Marco")
    await _contact_wallet(client, guest, "Marco")
    await _contact_wallet(client, guest, "Ame")
    foreign_wallet = await _contact_wallet(client, owner, "Owner only")
    cash = await client.post(
        "/wallets", json={"name": "Answer cash", "type": "cash"}, headers=guest
    )
    frozen = await _contact_wallet(client, guest, "Answer frozen")
    await client.post(f"/wallets/{frozen}/freeze", headers=guest)
    joined = await _join(client, guest, group["invitation_token"], name="Zoe")
    group_id = group["id"]
    marco = _member(joined, "Marco")["id"]
    ame = _member(joined, "Ame")["id"]
    zoe = _member(joined, "Zoe")["id"]
    wallets = {w["name"]: w["id"] for w in await _wallets(client, guest)}

    async def answer(member_id: int, **how: object) -> int:
        response = await client.post(
            f"/groups/{group_id}/members/{member_id}/link", json=how, headers=guest
        )
        return response.status_code

    assert await answer(marco, wallet_id=foreign_wallet) == 403
    assert await answer(marco, wallet_id=cash.json()["id"]) == 422
    assert await answer(marco, wallet_id=frozen) == 422
    assert await answer(marco) == 422
    assert await answer(marco, wallet_id=wallets["Marco"], name="Both") == 422
    # My own Member has no Contact Wallet.
    assert await answer(zoe, wallet_id=wallets["Marco"]) == 422
    # One Contact Wallet stands for one Member of a Group.
    assert await answer(ame, wallet_id=wallets["Ame"]) == 200
    assert await answer(marco, wallet_id=wallets["Ame"]) == 422
    # A Member of another Group cannot be reached through this one.
    other = await _create_group(client, guest, name="Other", me="Zoe")
    other = await _add_member(client, guest, other["id"], "Answer elsewhere")
    assert await answer(_member(other, "Answer elsewhere")["id"], name="X") == 403


async def test_a_member_whose_name_is_held_by_another_kind_of_wallet_needs_a_new_name(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "held-owner")
    guest = await _register(client, "held-guest")
    group = await _create_group(client, owner, me="Ame")
    await _add_member(client, owner, group["id"], "Marco")
    await client.post("/wallets", json={"name": "Marco", "type": "cash"}, headers=guest)

    joined = await _join(client, guest, group["invitation_token"], name="Zoe")

    # A Cash Wallet cannot be "the same person": no match is offered, and
    # nothing is created under a taken name.
    marco = _member(joined, "Marco")
    assert (marco["wallet_id"], marco["match_wallet_id"]) == (None, None)
    response = await client.post(
        f"/groups/{group['id']}/members/{marco['id']}/link",
        json={"name": "Marco (Sardinia)"},
        headers=guest,
    )
    assert response.status_code == 200
    assert _member(response.json(), "Marco")["wallet_id"] is not None


async def test_a_member_added_later_by_someone_else_is_resolved_when_i_open_the_group(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "later-owner")
    guest = await _register(client, "later-guest")
    group = await _create_group(client, owner, me="Ame")
    await _join(client, guest, group["invitation_token"], name="Zoe")
    known = await _contact_wallet(client, guest, "Chiara")

    await _add_member(client, owner, group["id"], "Marco")
    await _add_member(client, owner, group["id"], "Chiara")
    third = await _register(client, "later-third")
    await _join(client, third, group["invitation_token"], name="Leo")

    # Nothing reaches the guest's ledger until the guest opens the Group.
    assert await _wallet_names(client, guest) == ["Ame", "Chiara"]
    opened = await _read_group(client, guest, group["id"])
    wallets = {w["name"]: w["id"] for w in await _wallets(client, guest)}
    assert sorted(wallets) == ["Ame", "Chiara", "Leo", "Marco"]
    assert [(m["name"], m["wallet_id"], m["match_wallet_id"]) for m in opened["members"]] == [
        ("Ame", wallets["Ame"], None),
        ("Zoe", None, None),
        ("Marco", wallets["Marco"], None),
        ("Chiara", None, known),
        ("Leo", wallets["Leo"], None),
    ]
    # And the owner, who added neither Zoe nor Leo, gets them the same way.
    seen_by_owner = await _read_group(client, owner, group["id"])
    assert all(
        m["wallet_id"] is not None for m in seen_by_owner["members"] if not m["is_me"]
    )
    assert await _wallet_names(client, owner) == ["Chiara", "Leo", "Marco", "Zoe"]


async def test_any_claimed_member_can_change_the_members_and_revoke_the_link(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "any-owner")
    guest = await _register(client, "any-guest")
    group = await _create_group(client, owner, me="Ame")
    group = await _add_member(client, owner, group["id"], "Marco")
    await _join(client, guest, group["invitation_token"], name="Zoe")
    members = f"/groups/{group['id']}/members"

    added = await client.post(members, json={"name": "Chiara"}, headers=guest)
    assert added.status_code == 201
    renamed = await client.patch(
        f"{members}/{_member(added.json(), 'Chiara')['id']}",
        json={"name": "Chiara R."},
        headers=guest,
    )
    assert renamed.status_code == 200
    removed = await client.delete(
        f"{members}/{_member(group, 'Marco')['id']}", headers=guest
    )
    assert removed.status_code == 204
    revoked = await client.post(
        f"/groups/{group['id']}/invitation/revoke", headers=guest
    )
    assert revoked.status_code == 200
    assert revoked.json()["invitation_token"] != group["invitation_token"]
    seen_by_owner = await _read_group(client, owner, group["id"])
    assert [m["name"] for m in seen_by_owner["members"]] == ["Ame", "Zoe", "Chiara R."]
    assert seen_by_owner["invitation_token"] == revoked.json()["invitation_token"]


async def test_an_account_outside_the_group_still_gets_403_for_everything_in_it(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "outside-owner")
    guest = await _register(client, "outside-guest")
    outsider = await _register(client, "outside-outsider")
    group = await _create_group(client, owner, me="Ame")
    group = await _add_member(client, owner, group["id"], "Marco")
    await _join(client, guest, group["invitation_token"], name="Zoe")
    base = f"/groups/{group['id']}"
    marco = _member(group, "Marco")["id"]
    wallet = await _contact_wallet(client, outsider, "Outside contact")

    for method, path, body in (
        ("GET", base, None),
        ("POST", f"{base}/members", {"name": "Intruder"}),
        ("PATCH", f"{base}/members/{marco}", {"name": "Renamed"}),
        ("DELETE", f"{base}/members/{marco}", None),
        ("POST", f"{base}/members/{marco}/link", {"wallet_id": wallet}),
        ("POST", f"{base}/invitation/revoke", None),
    ):
        response = await client.request(method, path, json=body, headers=outsider)
        assert response.status_code == 403, (method, path)
        assert response.json() == {"detail": "Group not found"}
    assert (await client.get("/groups", headers=outsider)).json() == []
    # The link was not replaced by the outsider's attempt.
    assert (await _read_group(client, owner, group["id"]))[
        "invitation_token"
    ] == group["invitation_token"]


async def test_a_contact_wallet_says_which_groups_its_person_is_in(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "row-owner")
    guest = await _register(client, "row-guest")
    trip = await _create_group(client, owner, name="Sardinia", me="Ame")
    await _add_member(client, owner, trip["id"], "Marco")
    flat = await _create_group(client, owner, name="Flat", me="Ame")
    wallets = {w["name"]: w for w in await _wallets(client, owner)}
    await client.post(
        f"/groups/{flat['id']}/members",
        json={"wallet_id": wallets["Marco"]["id"]},
        headers=owner,
    )
    await _contact_wallet(client, owner, "Row loner")
    await client.post("/wallets", json={"name": "Row cash", "type": "cash"}, headers=owner)

    listed = {w["name"]: w["groups"] for w in await _wallets(client, owner)}

    assert listed == {
        "Marco": [
            {"id": trip["id"], "name": "Sardinia"},
            {"id": flat["id"], "name": "Flat"},
        ],
        "Row loner": [],
        "Row cash": [],
    }
    # The guest's Wallet for the owner names the one Group they share.
    await _join(client, guest, trip["invitation_token"], name="Zoe")
    assert {w["name"]: w["groups"] for w in await _wallets(client, guest)} == {
        "Ame": [{"id": trip["id"], "name": "Sardinia"}],
        "Marco": [{"id": trip["id"], "name": "Sardinia"}],
    }
    # A single-Wallet answer carries them too.
    renamed = await client.patch(
        f"/wallets/{wallets['Marco']['id']}", json={"name": "Marco R."}, headers=owner
    )
    assert [g["name"] for g in renamed.json()["groups"]] == ["Sardinia", "Flat"]


async def test_a_contact_wallet_that_stands_for_a_member_cannot_be_deleted(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "delete-owner")
    group = await _create_group(client, owner, me="Ame")
    group = await _add_member(client, owner, group["id"], "Marco")
    linked = _member(group, "Marco")["wallet_id"]
    free = await _contact_wallet(client, owner, "Delete free")

    # Freezing follows the existing rules: a €0 Contact Wallet freezes.
    for wallet_id in (linked, free):
        frozen = await client.post(f"/wallets/{wallet_id}/freeze", headers=owner)
        assert frozen.status_code == 200

    refused = await client.delete(f"/wallets/{linked}", headers=owner)
    assert refused.status_code == 422
    assert refused.json()["detail"] == "This wallet stands for a Member of a Group"
    assert (await client.delete(f"/wallets/{free}", headers=owner)).status_code == 200
    # Still the Member's Wallet, frozen and untouched.
    assert _member(await _read_group(client, owner, group["id"]), "Marco")[
        "wallet_id"
    ] == linked

    # Once the Member is gone from the Group, the Wallet is an ordinary one.
    removed = await client.delete(
        f"/groups/{group['id']}/members/{_member(group, 'Marco')['id']}", headers=owner
    )
    assert removed.status_code == 204
    assert (await client.delete(f"/wallets/{linked}", headers=owner)).status_code == 200


async def test_no_invitation_or_join_response_exposes_an_account_email_or_id(
    client: AsyncClient,
) -> None:
    owner = await _register(client, "leak-owner")
    guest = await _register(client, "leak-guest")
    group = await _create_group(client, owner, me="Ame")
    await _add_member(client, owner, group["id"], "Marco")
    token = group["invitation_token"]

    preview = await client.get(f"/invitations/{token}", headers=guest)
    joined = await client.post(
        f"/invitations/{token}/join", json={"name": "Zoe"}, headers=guest
    )

    for response in (preview, joined):
        assert "example.com" not in response.text
        assert "account_id" not in response.text
        assert "email" not in response.text
