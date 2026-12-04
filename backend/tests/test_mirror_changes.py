"""Edits and deletions of a mirrored Transaction through the HTTP seam
(issue #147, ADR-0039).

Editing or deleting either half of a mirrored pair is proposed to the other
Account, never applied to it: a replacement or a removal Draft, Approve
only. A mirror still pending follows the edit or the deletion by itself.

Every test registers its own Accounts (emails prefixed `mirror-`, topics
prefixed `chg-`): the database is shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

from test_mirrors import (
    Auth,
    _approve,
    _backup_and_restore,
    _balances,
    _drafts,
    _expense,
    _transactions_on,
    _transfer,
    _trio,
    _wallet,
    _wallet_id,
)


class Pair:
    """Ame paid Marco 20.00 on 2026-12-02 from her Bank; Marco Approved the
    mirror into his own Bank. `mine` is Ame's Transaction (the origin),
    `twin` Marco's."""

    def __init__(self) -> None:
        self.ame: Auth = {}
        self.marco: Auth = {}
        self.group_id = 0
        self.bank = 0
        self.to_marco = 0
        self.from_ame = 0
        self.marcos_bank = 0
        self.mine: dict = {}
        self.twin: dict = {}


async def _pending(client: AsyncClient, topic: str) -> Pair:
    """The same payment with Marco's mirror still a Draft (`twin` empty)."""
    pair = Pair()
    pair.ame, pair.marco, group = await _trio(client, f"chg-{topic}")
    pair.group_id = group["id"]
    pair.bank = await _wallet(client, pair.ame, "Bank", opening="500.00")
    pair.to_marco = await _wallet_id(client, pair.ame, "Marco")
    pair.from_ame = await _wallet_id(client, pair.marco, "Ame")
    pair.marcos_bank = await _wallet(client, pair.marco, "Marco Bank")
    pair.mine = await _transfer(
        client, pair.ame, pair.bank, pair.to_marco, amount="20.00", date="2026-12-02"
    )
    return pair


async def _approved(client: AsyncClient, topic: str) -> Pair:
    pair = await _pending(client, topic)
    (draft,) = await _drafts(client, pair.marco)
    approved = await _approve(
        client,
        pair.marco,
        draft["id"],
        {
            "type": "transfer",
            "amount": "20.00",
            "date": "2026-12-02",
            "source_wallet_id": pair.from_ame,
            "destination_wallet_id": pair.marcos_bank,
            "description": "Ame paid me back",
        },
    )
    assert approved.status_code == 201, approved.text
    pair.twin = approved.json()
    return pair


async def _edit(client: AsyncClient, auth: Auth, transaction_id: int, **changes: object):
    return await client.patch(
        f"/transactions/{transaction_id}", json=changes, headers=auth
    )


async def _delete(client: AsyncClient, auth: Auth, transaction_id: int):
    return await client.delete(f"/transactions/{transaction_id}", headers=auth)


async def _undo(client: AsyncClient, auth: Auth, snapshot: dict):
    """What the app sends back to undo a deletion: the row it kept."""
    fields = (
        "id",
        "type",
        "amount",
        "date",
        "wallet_id",
        "source_wallet_id",
        "destination_wallet_id",
        "category_id",
        "recurring_cost_id",
        "recurring_income_id",
        "occurrence_date",
        "description",
        "latitude",
        "longitude",
        "place_name",
        "place_id",
        "mirror_key",
    )
    return await client.post(
        "/transactions/undo",
        json={field: snapshot[field] for field in fields},
        headers=auth,
    )


async def _approve_bundle(client: AsyncClient, auth: Auth, bundle_key: str):
    return await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": bundle_key},
        headers=auth,
    )


async def _one(client: AsyncClient, auth: Auth, wallet_id: int, transaction_id: int) -> dict:
    return next(
        row
        for row in await _transactions_on(client, auth, wallet_id)
        if row["id"] == transaction_id
    )


# --- a mirror still pending follows by itself ---------------------------------


async def test_editing_my_transaction_updates_the_mirror_still_pending_in_place(
    client: AsyncClient,
) -> None:
    pair = await _pending(client, "follow-edit")
    (before,) = await _drafts(client, pair.marco)

    edited = await _edit(
        client, pair.ame, pair.mine["id"], amount="25.50", date="2026-12-03"
    )

    assert edited.status_code == 200, edited.text
    assert edited.json()["mirror_state"] == "pending"
    (after,) = await _drafts(client, pair.marco)
    assert after["id"] == before["id"]
    assert (after["amount"], after["date"], after["purpose"]) == (
        "25.50",
        "2026-12-03",
        "new",
    )
    assert after["source_wallet_id"] == pair.from_ame


async def test_what_does_not_travel_does_not_touch_the_pending_mirror(
    client: AsyncClient,
) -> None:
    pair = await _pending(client, "follow-private")
    (before,) = await _drafts(client, pair.marco)

    edited = await _edit(client, pair.ame, pair.mine["id"], description="Pizza")

    assert edited.status_code == 200, edited.text
    assert await _drafts(client, pair.marco) == [before]


async def test_deleting_my_transaction_removes_the_mirror_still_pending_and_undo_restores_it(
    client: AsyncClient,
) -> None:
    pair = await _pending(client, "follow-delete")

    assert (await _delete(client, pair.ame, pair.mine["id"])).status_code == 200
    assert await _drafts(client, pair.marco) == []

    undone = await _undo(client, pair.ame, pair.mine)

    assert undone.status_code == 201, undone.text
    assert (undone.json()["mirror_role"], undone.json()["mirror_state"]) == (
        "origin",
        "pending",
    )
    (draft,) = await _drafts(client, pair.marco)
    assert (draft["origin"], draft["purpose"], draft["amount"], draft["date"]) == (
        "mirror",
        "new",
        "20.00",
        "2026-12-02",
    )
    assert draft["source_wallet_id"] == pair.from_ame
    # Approved, it is the other half again.
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": pair.marcos_bank},
        headers=pair.marco,
    )
    approved = await _approve(client, pair.marco, draft["id"])
    assert approved.status_code == 201, approved.text
    assert approved.json()["mirror_role"] == "twin"
    mine = await _one(client, pair.ame, pair.to_marco, pair.mine["id"])
    assert mine["mirror_state"] == "approved"


# --- an Approved pair: the change is proposed ---------------------------------


async def test_editing_my_half_of_a_pair_proposes_a_replacement_and_leaves_the_twin_alone(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "replace")

    edited = await _edit(
        client, pair.ame, pair.mine["id"], amount="30.00", date="2026-12-05"
    )

    assert edited.status_code == 200, edited.text
    assert edited.json()["mirror_state"] == "change_pending"
    (draft,) = await _drafts(client, pair.marco)
    assert (draft["origin"], draft["purpose"]) == ("mirror", "replacement")
    assert (draft["type"], draft["amount"], draft["date"]) == (
        "transfer",
        "30.00",
        "2026-12-05",
    )
    # It is Marco's own Transaction with the new amount and date.
    assert (draft["source_wallet_id"], draft["destination_wallet_id"]) == (
        pair.from_ame,
        pair.marcos_bank,
    )
    assert draft["description"] == "Ame paid me back"
    assert draft["entered_by"] == "Ame"
    assert draft["own_wallet_field"] is None
    # Untouched until Approved.
    twin = await _one(client, pair.marco, pair.from_ame, pair.twin["id"])
    assert (twin["amount"], twin["date"]) == ("20.00", "2026-12-02")
    assert (await _balances(client, pair.marco))["Ame"] == Decimal("-20.00")


async def test_a_replacement_is_approve_only(client: AsyncClient) -> None:
    pair = await _approved(client, "replace-locks")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    (draft,) = await _drafts(client, pair.marco)

    discarded = await client.delete(
        f"/draft-transactions/{draft['id']}", headers=pair.marco
    )
    assert discarded.status_code == 422
    for change in (
        {"amount": "31.00"},
        {"date": "2026-12-09"},
        {"destination_wallet_id": pair.from_ame},
        {"description": "Mine"},
    ):
        patched = await client.patch(
            f"/draft-transactions/{draft['id']}", json=change, headers=pair.marco
        )
        assert patched.status_code == 422, change
    # Approved alone it would add a second Transaction beside the twin.
    alone = await _approve(client, pair.marco, draft["id"])
    assert alone.status_code == 422
    assert alone.json()["detail"] == (
        "A correction or a removal is Approved as a whole, from its card"
    )
    assert await _drafts(client, pair.marco) == [draft]


async def test_approving_a_replacement_changes_my_twin_and_keeps_what_is_mine_on_it(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "replace-approve")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00", date="2026-12-05")
    (draft,) = await _drafts(client, pair.marco)

    approved = await _approve_bundle(client, pair.marco, draft["bundle_key"])

    assert approved.status_code == 201, approved.text
    (twin,) = approved.json()
    assert twin["id"] == pair.twin["id"]
    assert (twin["amount"], twin["date"]) == ("30.00", "2026-12-05")
    assert twin["description"] == "Ame paid me back"
    assert (twin["mirror_role"], twin["mirror_state"]) == ("twin", None)
    assert await _drafts(client, pair.marco) == []
    assert (await _balances(client, pair.marco))["Ame"] == Decimal("-30.00")
    assert (await _balances(client, pair.marco))["Marco Bank"] == Decimal("30.00")
    mine = await _one(client, pair.ame, pair.to_marco, pair.mine["id"])
    assert mine["mirror_state"] == "approved"
    # Nothing comes back to me.
    assert await _drafts(client, pair.ame) == []


async def test_editing_again_updates_the_replacement_and_editing_back_withdraws_it(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "replace-again")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    (first,) = await _drafts(client, pair.marco)

    await _edit(client, pair.ame, pair.mine["id"], amount="35.00")

    (second,) = await _drafts(client, pair.marco)
    assert (second["id"], second["amount"]) == (first["id"], "35.00")

    back = await _edit(client, pair.ame, pair.mine["id"], amount="20.00")

    assert back.json()["mirror_state"] == "approved"
    assert await _drafts(client, pair.marco) == []


async def test_deleting_my_half_of_a_pair_proposes_a_removal_and_leaves_the_twin_alone(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "remove")

    assert (await _delete(client, pair.ame, pair.mine["id"])).status_code == 200

    (draft,) = await _drafts(client, pair.marco)
    assert (draft["origin"], draft["purpose"]) == ("mirror", "removal")
    assert (draft["type"], draft["amount"], draft["date"]) == (
        "transfer",
        "20.00",
        "2026-12-02",
    )
    assert (draft["source_wallet_id"], draft["destination_wallet_id"]) == (
        pair.from_ame,
        pair.marcos_bank,
    )
    assert draft["entered_by"] == "Ame"
    assert len(await _transactions_on(client, pair.marco, pair.from_ame)) == 1
    # Approve only.
    assert (
        await client.delete(f"/draft-transactions/{draft['id']}", headers=pair.marco)
    ).status_code == 422
    assert (await _approve(client, pair.marco, draft["id"])).status_code == 422

    approved = await _approve_bundle(client, pair.marco, draft["bundle_key"])

    assert approved.status_code == 201, approved.text
    assert approved.json() == []
    assert await _transactions_on(client, pair.marco, pair.from_ame) == []
    assert await _drafts(client, pair.marco) == []
    assert (await _balances(client, pair.marco))["Ame"] == Decimal("0.00")


async def test_a_pending_replacement_becomes_a_removal_when_i_delete_my_half(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "replace-then-remove")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")

    assert (await _delete(client, pair.ame, pair.mine["id"])).status_code == 200

    (draft,) = await _drafts(client, pair.marco)
    assert (draft["purpose"], draft["amount"]) == ("removal", "20.00")


# --- the twin's owner proposes in the same way --------------------------------


async def test_editing_the_twin_proposes_a_replacement_to_whoever_recorded_the_origin(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "twin-edit")

    edited = await _edit(client, pair.marco, pair.twin["id"], amount="18.00")

    assert edited.status_code == 200, edited.text
    assert (edited.json()["mirror_role"], edited.json()["mirror_state"]) == (
        "twin",
        "change_pending",
    )
    (draft,) = await _drafts(client, pair.ame)
    assert (draft["origin"], draft["purpose"]) == ("mirror", "replacement")
    assert (draft["amount"], draft["date"]) == ("18.00", "2026-12-02")
    assert (draft["source_wallet_id"], draft["destination_wallet_id"]) == (
        pair.bank,
        pair.to_marco,
    )
    assert draft["entered_by"] == "Marco"
    mine = await _one(client, pair.ame, pair.to_marco, pair.mine["id"])
    assert (mine["amount"], mine["mirror_state"]) == ("20.00", "approved")

    approved = await _approve_bundle(client, pair.ame, draft["bundle_key"])

    assert approved.status_code == 201, approved.text
    (mine,) = approved.json()
    assert (mine["id"], mine["amount"]) == (pair.mine["id"], "18.00")
    assert (mine["mirror_role"], mine["mirror_state"]) == ("origin", "approved")
    twin = await _one(client, pair.marco, pair.from_ame, pair.twin["id"])
    assert twin["mirror_state"] is None
    assert await _drafts(client, pair.marco) == []


async def test_the_origin_may_be_an_expense_and_its_replacement_stays_one(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "chg-expense-origin")
    on_marco = await _wallet_id(client, ame, "Marco")
    to_ame = await _wallet_id(client, marco, "Ame")
    marcos_bank = await _wallet(client, marco, "Marco Bank", opening="100.00")
    mine = await _expense(client, ame, on_marco, amount="3.50", description="Coffee")
    (draft,) = await _drafts(client, marco)
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"source_wallet_id": marcos_bank},
        headers=marco,
    )
    twin = (await _approve(client, marco, draft["id"])).json()

    await _edit(client, marco, twin["id"], amount="4.00")

    (proposed,) = await _drafts(client, ame)
    assert (proposed["type"], proposed["amount"], proposed["wallet_id"]) == (
        "expense",
        "4.00",
        on_marco,
    )
    assert proposed["description"] == "Coffee"
    approved = await _approve_bundle(client, ame, proposed["bundle_key"])
    assert approved.status_code == 201, approved.text
    assert (approved.json()[0]["id"], approved.json()[0]["amount"]) == (
        mine["id"],
        "4.00",
    )
    assert (await _balances(client, marco))["Ame"] == Decimal("4.00")
    assert to_ame


async def test_deleting_the_twin_proposes_a_removal_to_whoever_recorded_the_origin(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "twin-delete")

    assert (await _delete(client, pair.marco, pair.twin["id"])).status_code == 200

    (draft,) = await _drafts(client, pair.ame)
    assert (draft["purpose"], draft["amount"], draft["entered_by"]) == (
        "removal",
        "20.00",
        "Marco",
    )
    assert len(await _transactions_on(client, pair.ame, pair.to_marco)) == 1

    approved = await _approve_bundle(client, pair.ame, draft["bundle_key"])

    assert approved.status_code == 201, approved.text
    assert await _transactions_on(client, pair.ame, pair.to_marco) == []
    assert (await _balances(client, pair.ame))["Bank"] == Decimal("500.00")


async def test_when_both_edit_approving_either_proposal_settles_the_pair(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "both-edit")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    await _edit(client, pair.marco, pair.twin["id"], amount="18.00")
    (to_ame,) = await _drafts(client, pair.ame)
    (to_marco,) = await _drafts(client, pair.marco)
    assert (to_ame["amount"], to_marco["amount"]) == ("18.00", "30.00")

    approved = await _approve_bundle(client, pair.ame, to_ame["bundle_key"])

    assert approved.status_code == 201, approved.text
    assert approved.json()[0]["amount"] == "18.00"
    # Both halves say 18.00 now: Marco's stale proposal is withdrawn.
    assert await _drafts(client, pair.marco) == []
    assert await _drafts(client, pair.ame) == []


# --- undo ---------------------------------------------------------------------


async def test_undoing_the_deletion_of_my_half_restores_the_pair(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "undo-pair")
    assert (await _delete(client, pair.ame, pair.mine["id"])).status_code == 200
    assert len(await _drafts(client, pair.marco)) == 1

    undone = await _undo(client, pair.ame, pair.mine)

    assert undone.status_code == 201, undone.text
    assert (undone.json()["mirror_role"], undone.json()["mirror_state"]) == (
        "origin",
        "approved",
    )
    assert await _drafts(client, pair.marco) == []
    # Still a pair: a later edit is proposed, not mirrored anew.
    await _edit(client, pair.ame, pair.mine["id"], amount="21.00")
    (draft,) = await _drafts(client, pair.marco)
    assert draft["purpose"] == "replacement"


async def test_undoing_the_deletion_of_the_twin_restores_the_pair(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "undo-twin")
    assert (await _delete(client, pair.marco, pair.twin["id"])).status_code == 200

    undone = await _undo(client, pair.marco, pair.twin)

    assert undone.status_code == 201, undone.text
    assert undone.json()["mirror_role"] == "twin"
    assert await _drafts(client, pair.ame) == []
    assert await _drafts(client, pair.marco) == []


async def test_undoing_after_the_removal_was_approved_proposes_the_mirror_again(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "undo-late")
    await _delete(client, pair.ame, pair.mine["id"])
    (removal,) = await _drafts(client, pair.marco)
    await _approve_bundle(client, pair.marco, removal["bundle_key"])

    undone = await _undo(client, pair.ame, pair.mine)

    assert undone.status_code == 201, undone.text
    assert undone.json()["mirror_state"] == "pending"
    (draft,) = await _drafts(client, pair.marco)
    assert (draft["purpose"], draft["amount"]) == ("new", "20.00")


async def test_an_undo_cannot_tie_a_transaction_to_a_pair_it_is_not_a_half_of(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "undo-forged")
    other = await _wallet(client, pair.ame, "Savings")
    private = await _transfer(client, pair.ame, pair.bank, other, amount="5.00")
    await _delete(client, pair.ame, private["id"])

    undone = await _undo(
        client, pair.ame, {**private, "mirror_key": pair.mine["mirror_key"]}
    )

    assert undone.status_code == 201, undone.text
    assert undone.json()["mirror_role"] is None
    assert await _drafts(client, pair.marco) == []


# --- Restore ------------------------------------------------------------------


async def test_a_change_proposed_to_me_goes_with_the_transaction_my_restore_replaced(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "restore")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    assert len(await _drafts(client, pair.marco)) == 1

    await _backup_and_restore(client, pair.marco)

    # Marco's restored Transaction no longer remembers the pair: there is
    # nothing left for the proposal to replace.
    assert await _drafts(client, pair.marco) == []


# --- when the two no longer share a Group -------------------------------------


async def _leave(client: AsyncClient, auth: Auth, group_id: int) -> None:
    response = await client.post(f"/groups/{group_id}/leave", headers=auth)
    assert response.status_code == 204, response.text


async def test_a_leave_drops_the_replacement_and_the_removal_still_pending_between_the_two(
    client: AsyncClient,
) -> None:
    edited = await _approved(client, "leave-replacement")
    await _edit(client, edited.ame, edited.mine["id"], amount="30.00")
    assert len(await _drafts(client, edited.marco)) == 1

    await _leave(client, edited.marco, edited.group_id)

    # No Discard, and nobody left to withdraw it: it goes.
    assert await _drafts(client, edited.marco) == []
    assert len(await _transactions_on(client, edited.marco, edited.from_ame)) == 1

    deleted = await _approved(client, "leave-removal")
    await _delete(client, deleted.marco, deleted.twin["id"])
    assert len(await _drafts(client, deleted.ame)) == 1

    # Whoever leaves, the proposal between the two goes.
    await _leave(client, deleted.marco, deleted.group_id)

    assert await _drafts(client, deleted.ame) == []
    assert len(await _transactions_on(client, deleted.ame, deleted.to_marco)) == 1


async def test_after_a_leave_a_change_to_either_half_is_proposed_to_nobody(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "leave-after")
    await _leave(client, pair.marco, pair.group_id)

    edited = await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    assert edited.status_code == 200, edited.text
    assert (await _delete(client, pair.marco, pair.twin["id"])).status_code == 200

    assert await _drafts(client, pair.marco) == []
    assert await _drafts(client, pair.ame) == []


async def test_a_removal_goes_with_the_account_that_proposed_it(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "account-gone")
    await _delete(client, pair.ame, pair.mine["id"])
    assert len(await _drafts(client, pair.marco)) == 1

    gone = await client.delete("/auth/me", headers=pair.ame)

    assert gone.status_code in (200, 204), gone.text
    assert await _drafts(client, pair.marco) == []
    assert len(await _transactions_on(client, pair.marco, pair.from_ame)) == 1
