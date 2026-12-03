"""Leaving a Group and the mirroring of hand-recorded Transactions, through
the HTTP seam (issues #145 and #146, ADR-0037/0039).

Mirroring lasts for as long as two Accounts share at least one Group. When
a leave ends that, what either records with the other stays in its own
ledger, and the mirrors still pending between them go: a Draft with no
Discard must never outlive the tie that lets its author correct it. While
they still share another Group nothing changes, whichever Group the
Contact Wallet was first linked in.

Each test registers its own Accounts (emails `mirror-leave-…`): the
database is shared for the whole session.
"""

from httpx import AsyncClient

from test_mirrors import (
    Auth,
    _create_group,
    _drafts,
    _expense,
    _join,
    _member,
    _transactions_on,
    _transfer,
    _trio,
    _wallet,
    _wallet_id,
)


async def _leave(client: AsyncClient, auth: Auth, group_id: int) -> None:
    response = await client.post(f"/groups/{group_id}/leave", headers=auth)
    assert response.status_code == 204, response.text


async def test_mirroring_stops_when_a_leave_ends_the_last_shared_group_and_resumes_on_rejoin(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-stop")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    ames_wallet = await _wallet_id(client, marco, "Ame")

    await _leave(client, marco, group["id"])

    # Neither side's hand reaches the other any more.
    apart = await _transfer(client, ame, bank, to_marco, amount="5.00")
    coffee = await _expense(client, marco, ames_wallet, amount="1.20")
    assert (apart["mirror_role"], apart["mirror_state"]) == (None, None)
    assert (coffee["mirror_role"], coffee["mirror_state"]) == (None, None)
    assert await _drafts(client, marco) == []
    assert await _drafts(client, ame) == []

    await _join(client, marco, group, "Marco")

    # Back in the Group, from now on: what was recorded apart stays private.
    assert await _drafts(client, marco) == []
    assert await _drafts(client, ame) == []
    again = await _transfer(client, ame, bank, to_marco, amount="7.00")
    assert (again["mirror_role"], again["mirror_state"]) == ("origin", "pending")
    (draft,) = await _drafts(client, marco)
    assert (draft["origin"], draft["amount"], draft["source_wallet_id"]) == (
        "mirror",
        "7.00",
        ames_wallet,
    )


async def test_leaving_drops_the_mirrors_still_pending_between_the_two_in_both_directions(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-pending")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    ames_wallet = await _wallet_id(client, marco, "Ame")
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    await _expense(client, marco, ames_wallet, amount="3.50")
    assert [draft["origin"] for draft in await _drafts(client, marco)] == ["mirror"]
    assert [draft["origin"] for draft in await _drafts(client, ame)] == ["mirror"]

    await _leave(client, marco, group["id"])

    assert await _drafts(client, marco) == []
    assert await _drafts(client, ame) == []
    # Both keep what they recorded themselves; nobody waits on the other.
    (sent,) = await _transactions_on(client, ame, to_marco)
    assert (sent["amount"], sent["mirror_state"]) == ("20.00", None)
    (paid,) = await _transactions_on(client, marco, ames_wallet)
    assert (paid["amount"], paid["mirror_state"]) == ("3.50", None)


async def test_a_mirror_already_approved_stays_in_both_ledgers_after_a_leave(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-approved")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    ames_wallet = await _wallet_id(client, marco, "Ame")
    cash = await _wallet(client, marco, "Cash", opening="0.00")
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    (draft,) = await _drafts(client, marco)
    picked = await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": cash},
        headers=marco,
    )
    assert picked.status_code == 200, picked.text
    approved = await client.post(
        f"/draft-transactions/{draft['id']}/approve", headers=marco
    )
    assert approved.status_code == 201, approved.text

    await _leave(client, marco, group["id"])

    (twin,) = await _transactions_on(client, marco, ames_wallet)
    assert (twin["amount"], twin["mirror_role"]) == ("20.00", "twin")
    (origin,) = await _transactions_on(client, ame, to_marco)
    assert (origin["amount"], origin["mirror_state"]) == ("20.00", "approved")


async def test_while_they_still_share_another_group_a_leave_changes_nothing_between_them(
    client: AsyncClient,
) -> None:
    """Ame's Contact Wallet for Marco was linked in the Group she leaves; in
    the Group they keep, Marco goes by another name and so has another
    Wallet of hers. The first Wallet still stands for him."""
    ame, marco, sardinia = await _trio(client, "leave-other-group")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    ames_wallet = await _wallet_id(client, marco, "Ame")
    flat = await _create_group(client, marco, me="Marco B", name="Flat")
    added = await client.post(
        f"/groups/{flat['id']}/members", json={"wallet_id": ames_wallet}, headers=marco
    )
    assert added.status_code == 201, added.text
    ames_flat = await _join(client, ame, added.json(), "Ame")
    assert _member(ames_flat, "Marco B")["wallet_id"] != to_marco
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    await _expense(client, marco, ames_wallet, amount="3.50")

    await _leave(client, ame, sardinia["id"])

    # The mirrors pending between them are still there, both ways.
    assert [draft["amount"] for draft in await _drafts(client, marco)] == ["20.00"]
    assert [draft["amount"] for draft in await _drafts(client, ame)] == ["3.50"]
    # And what she records on the Wallet that has always been Marco still
    # reaches him, on his one Contact Wallet for her.
    later = await _transfer(client, ame, bank, to_marco, amount="8.00")
    assert (later["mirror_role"], later["mirror_state"]) == ("origin", "pending")
    newest = next(d for d in await _drafts(client, marco) if d["amount"] == "8.00")
    assert (newest["source_wallet_id"], newest["entered_by"]) == (ames_wallet, "Ame")
    # His hand reaches her too, as before.
    back = await _expense(client, marco, ames_wallet, amount="2.00")
    assert back["mirror_state"] == "pending"
    assert sorted(d["amount"] for d in await _drafts(client, ame)) == ["2.00", "3.50"]

    # Once she leaves the Flat as well, nothing is shared: it all stops.
    await _leave(client, ame, flat["id"])
    assert await _drafts(client, marco) == []
    assert await _drafts(client, ame) == []
    apart = await _transfer(client, ame, bank, to_marco, amount="1.00")
    assert apart["mirror_role"] is None
