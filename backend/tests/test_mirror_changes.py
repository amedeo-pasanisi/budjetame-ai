"""Edits, deletions and Undo of a mirrored Transaction through the HTTP
seam (issue #158, ADR-0039/0040).

Editing or deleting either half of a mirrored pair is proposed to the other
Account, never applied to it: a replacement or a removal Draft, Approve
only. A mirror still pending follows the edit or the deletion by itself.

Every test registers its own Accounts (emails prefixed `mirror-`): the
database is shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

from account_helpers import Auth, accept, create_category, invite, link, register_person
from conftest import RecordingNotifier
from test_mirrors import (
    _approve,
    _balances,
    _bank,
    _drafts,
    _expense,
    _pair,
    _transactions_on,
    _transfer,
)


class Pair:
    """Ame paid Marco 20.00 on 2026-12-02 from her Bank; with `approved`,
    Marco Approved the mirror into his own Bank. `mine` is Ame's
    Transaction (the origin), `twin` Marco's."""

    def __init__(self) -> None:
        self.ame: Auth = {}
        self.marco: Auth = {}
        self.bank = 0
        self.to_marco = 0
        self.from_ame = 0
        self.marcos_bank = 0
        self.mine: dict = {}
        self.twin: dict = {}


async def _pending(client: AsyncClient, topic: str) -> Pair:
    """The payment with Marco's mirror still a Draft (`twin` empty)."""
    pair = Pair()
    pair.ame, pair.marco, pair.to_marco, pair.from_ame = await _pair(
        client, f"chg-{topic}"
    )
    pair.bank = await _bank(client, pair.ame)
    pair.marcos_bank = await _bank(client, pair.marco, "Marco Bank")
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


_UNDO_FIELDS = (
    "id",
    "type",
    "amount",
    "date",
    "wallet_id",
    "source_wallet_id",
    "destination_wallet_id",
    "category_id",
    "links",
    "description",
    "latitude",
    "longitude",
    "place_name",
    "place_id",
    "is_share",
    "mirror_key",
)


async def _undo(client: AsyncClient, auth: Auth, snapshot: dict):
    """What the app sends back to undo a deletion: the row it kept, without
    the read-only fields."""
    return await client.post(
        "/transactions/undo",
        json={field: snapshot[field] for field in _UNDO_FIELDS},
        headers=auth,
    )


async def _approve_change(client: AsyncClient, auth: Auth, draft_id: int):
    return await client.post(
        f"/draft-transactions/{draft_id}/approve-change", headers=auth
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


async def test_an_edit_of_the_description_reaches_a_pending_mirror_only_when_it_carries_one(
    client: AsyncClient,
) -> None:
    ame, marco, on_marco, _to_ame = await _pair(client, "chg-follow-description")
    bank = await _bank(client, ame)
    coffee = await _expense(client, ame, on_marco, description="Coffee")
    typed = await _transfer(client, ame, bank, on_marco, amount="9.00")

    await _edit(client, ame, coffee["id"], description="Two coffees")
    await _edit(client, ame, typed["id"], description="Pizza")

    drafts = {draft["amount"]: draft for draft in await _drafts(client, marco)}
    # What the contact paid for me says what it was for, and follows.
    assert drafts["3.50"]["description"] == "Two coffees"
    # A Transfer typed by hand travels with its date and amount only.
    assert drafts["9.00"]["description"] is None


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
        },
    )
    assert approved.status_code == 201, approved.text
    assert approved.json()["mirror_role"] == "twin"
    mine = await _one(client, pair.ame, pair.to_marco, pair.mine["id"])
    assert mine["mirror_state"] == "approved"


async def test_an_undo_without_the_key_brings_back_a_transaction_nobody_else_sees(
    client: AsyncClient,
) -> None:
    pair = await _pending(client, "undo-keyless")
    await _delete(client, pair.ame, pair.mine["id"])

    undone = await _undo(client, pair.ame, {**pair.mine, "mirror_key": None})

    assert undone.status_code == 201, undone.text
    assert (undone.json()["mirror_role"], undone.json()["mirror_state"]) == (None, None)
    assert await _drafts(client, pair.marco) == []


async def test_deleting_one_of_two_duplicate_entries_takes_back_only_its_own_mirror(
    client: AsyncClient,
) -> None:
    pending = await _pending(client, "dup-pending")
    again = await _transfer(
        client, pending.ame, pending.bank, pending.to_marco, amount="20.00", date="2026-12-02"
    )
    assert len(await _drafts(client, pending.marco)) == 2

    await _delete(client, pending.ame, again["id"])

    (left,) = await _drafts(client, pending.marco)
    assert left["bundle_key"] == f"mirror:{pending.mine['mirror_key']}"

    # Both Approved: the removal is of the twin of the one deleted only.
    pair = await _approved(client, "dup-approved")
    second = await _transfer(
        client, pair.ame, pair.bank, pair.to_marco, amount="20.00", date="2026-12-02"
    )
    (draft,) = await _drafts(client, pair.marco)
    other_twin = await _approve(
        client,
        pair.marco,
        draft["id"],
        {
            "type": "transfer",
            "amount": "20.00",
            "date": "2026-12-02",
            "source_wallet_id": pair.from_ame,
            "destination_wallet_id": pair.marcos_bank,
        },
    )
    assert other_twin.status_code == 201, other_twin.text

    await _delete(client, pair.ame, second["id"])
    (removal,) = await _drafts(client, pair.marco)
    approved = await _approve_change(client, pair.marco, removal["id"])

    assert approved.status_code == 200, approved.text
    (kept,) = await _transactions_on(client, pair.marco, pair.from_ame)
    assert kept["id"] == pair.twin["id"]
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


async def test_the_description_of_a_hand_typed_transfer_is_not_proposed_to_an_approved_half(
    client: AsyncClient,
) -> None:
    """A Transfer typed by hand travels with its date and amount only, so
    its Description is each Account's own."""
    pair = await _approved(client, "replace-description")

    edited = await _edit(client, pair.ame, pair.mine["id"], description="Rent share")

    assert edited.status_code == 200, edited.text
    assert edited.json()["mirror_state"] == "approved"
    assert await _drafts(client, pair.marco) == []


async def test_a_description_edit_of_what_they_paid_for_me_is_proposed_and_approving_sets_it(
    client: AsyncClient,
) -> None:
    """Story 49: an edit after Approve reaches the other person as a
    proposed replacement — the Description too, where the pair carries one
    (an Expense on the Contact Wallet)."""
    ame, marco, on_marco, to_ame = await _pair(client, "chg-describe-paid")
    marcos_bank = await _bank(client, marco, "Marco Bank")
    mine = await _expense(client, ame, on_marco, description="Coffee")
    (draft,) = await _drafts(client, marco)
    twin = await _approve(
        client,
        marco,
        draft["id"],
        {
            "type": "transfer",
            "amount": draft["amount"],
            "date": draft["date"],
            "source_wallet_id": marcos_bank,
            "destination_wallet_id": to_ame,
            "description": "Coffee",
        },
    )
    assert twin.status_code == 201, twin.text

    edited = await _edit(client, ame, mine["id"], description="Two coffees")

    assert edited.json()["mirror_state"] == "change_pending"
    (proposed,) = await _drafts(client, marco)
    assert (proposed["purpose"], proposed["amount"], proposed["description"]) == (
        "replacement",
        mine["amount"],
        "Two coffees",
    )
    approved = await _approve_change(client, marco, proposed["id"])
    assert approved.status_code == 200, approved.text
    (changed,) = approved.json()
    assert (changed["id"], changed["description"]) == (twin.json()["id"], "Two coffees")
    assert (changed["amount"], changed["date"]) == (mine["amount"], mine["date"])

    # The way back too: Marco's Description edit reaches Ame's Expense.
    await _edit(client, marco, twin.json()["id"], description="Coffee and croissant")
    (back,) = await _drafts(client, ame)
    assert (back["purpose"], back["description"]) == ("replacement", "Coffee and croissant")
    # Editing it back as it was withdraws the proposal.
    await _edit(client, marco, twin.json()["id"], description="Two coffees")
    assert await _drafts(client, ame) == []


async def test_a_replacement_is_approve_only_and_approved_as_a_change(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "replace-locks")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    (draft,) = await _drafts(client, pair.marco)

    discarded = await client.delete(
        f"/draft-transactions/{draft['id']}", headers=pair.marco
    )
    assert discarded.status_code == 422
    assert discarded.json()["code"] == "draft.no_discard"
    for change in (
        {"amount": "31.00"},
        {"date": "2026-12-09"},
        {"destination_wallet_id": pair.bank},
        {"description": "Mine"},
    ):
        patched = await client.patch(
            f"/draft-transactions/{draft['id']}", json=change, headers=pair.marco
        )
        assert patched.status_code in (403, 422), change
    # Approved like a new Draft it would add a second Transaction.
    alone = await _approve(client, pair.marco, draft["id"])
    assert alone.status_code == 422
    assert alone.json()["code"] == "draft.is_change"
    assert await _drafts(client, pair.marco) == [draft]


async def test_only_a_correction_or_a_removal_is_approved_as_a_change(
    client: AsyncClient,
) -> None:
    pair = await _pending(client, "not-a-change")
    (draft,) = await _drafts(client, pair.marco)

    refused = await _approve_change(client, pair.marco, draft["id"])

    assert refused.status_code == 422
    assert refused.json()["code"] == "draft.not_a_change"
    assert await _drafts(client, pair.marco) == [draft]
    # Another Account's Draft is not mine to Approve.
    assert (await _approve_change(client, pair.ame, draft["id"])).status_code == 403


async def test_a_replacement_on_a_frozen_wallet_is_refused_with_the_rules_code(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "replace-frozen")
    # Marco pays Ame back by hand, so his Contact Wallet for her is at
    # zero and can be frozen with the twin on it.
    await _transfer(client, pair.marco, pair.marcos_bank, pair.from_ame, amount="20.00")
    frozen = await client.post(f"/wallets/{pair.from_ame}/freeze", headers=pair.marco)
    assert frozen.status_code == 200, frozen.text
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    (draft,) = await _drafts(client, pair.marco)

    refused = await _approve_change(client, pair.marco, draft["id"])

    assert refused.status_code == 422, refused.text
    assert (refused.json()["code"], refused.json()["params"]) == ("wallet.frozen", {})
    assert await _drafts(client, pair.marco) == [draft]


async def test_approving_a_replacement_changes_my_twin_in_place(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "replace-approve")
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00", date="2026-12-05")
    (draft,) = await _drafts(client, pair.marco)

    approved = await _approve_change(client, pair.marco, draft["id"])

    assert approved.status_code == 200, approved.text
    (twin,) = approved.json()
    assert twin["id"] == pair.twin["id"]
    assert (twin["amount"], twin["date"]) == ("30.00", "2026-12-05")
    assert twin["description"] == "Ame paid me back"
    assert (twin["mirror_role"], twin["mirror_state"]) == ("twin", None)
    assert await _drafts(client, pair.marco) == []
    balances = await _balances(client, pair.marco)
    assert balances["Ame"] == Decimal("-30.00")
    assert balances["Marco Bank"] == Decimal("530.00")
    mine = await _one(client, pair.ame, pair.to_marco, pair.mine["id"])
    assert mine["mirror_state"] == "approved"
    # Nothing comes back to me.
    assert await _drafts(client, pair.ame) == []


async def test_a_replacement_keeps_my_category_location_recurring_link_and_description(
    client: AsyncClient,
) -> None:
    """Ame recorded what Marco paid for her, with her own details; Marco
    corrects the amount on his half, and Ame Approves the correction."""
    ame, marco, on_marco, to_ame = await _pair(client, "chg-keeps-mine")
    marcos_bank = await _bank(client, marco, "Marco Bank")
    category = await client.post(
        "/categories",
        json={"name": "Chg keeps bars", "type": "expense", "color": "#ef4444"},
        headers=ame,
    )
    cost = await client.post(
        "/recurring-costs",
        json={
            "name": "Chg keeps coffee",
            "amount": "3.50",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2026-11-01",
        },
        headers=ame,
    )
    assert cost.status_code == 201, cost.text
    water = await client.post(
        "/recurring-costs",
        json={
            "name": "Chg keeps water",
            "amount": "1.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2026-11-01",
        },
        headers=ame,
    )
    assert water.status_code == 201, water.text
    coffee_id, water_id = cost.json()["id"], water.json()["id"]
    mine = await _expense(
        client,
        ame,
        on_marco,
        description="Coffee at the bar",
        category_id=category.json()["id"],
        # One payment for two months of coffee and one of water (ADR-0041).
        links=[
            {"definition_id": coffee_id},
            {"definition_id": water_id},
            {"definition_id": coffee_id},
        ],
        latitude="45.464200",
        longitude="9.190000",
        place_name="Bar Magenta",
        place_id="place-magenta",
    )
    (draft,) = await _drafts(client, marco)
    twin = await _approve(
        client,
        marco,
        draft["id"],
        {
            "type": "transfer",
            "amount": "3.50",
            "date": "2026-12-02",
            "source_wallet_id": marcos_bank,
            "destination_wallet_id": to_ame,
            "description": "Ame's coffee",
        },
    )
    assert twin.status_code == 201, twin.text

    await _edit(client, marco, twin.json()["id"], amount="4.00", date="2026-12-03")
    (proposed,) = await _drafts(client, ame)
    assert (proposed["type"], proposed["amount"], proposed["wallet_id"]) == (
        "expense",
        "4.00",
        on_marco,
    )
    assert proposed["entered_by"] == "Marco"
    # The replacement carries every link my Transaction has, in order
    # (issue #167) — and, like the rest of it, they are not mine to change.
    assert proposed["links"] == [
        {"kind": "cost", "definition_id": coffee_id},
        {"kind": "cost", "definition_id": water_id},
        {"kind": "cost", "definition_id": coffee_id},
    ]
    for links in ([], [{"kind": "cost", "definition_id": water_id}]):
        refused = await client.patch(
            f"/draft-transactions/{proposed['id']}", json={"links": links}, headers=ame
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "draft.fixed_by_mirror"
    approved = await _approve_change(client, ame, proposed["id"])

    assert approved.status_code == 200, approved.text
    (changed,) = approved.json()
    assert (changed["id"], changed["amount"], changed["date"]) == (
        mine["id"],
        "4.00",
        "2026-12-03",
    )
    assert changed["description"] == "Coffee at the bar"
    assert changed["category_id"] == category.json()["id"]
    # The same links on the same Occurrences: nothing was resolved anew.
    assert changed["links"] == mine["links"]
    assert [link["definition_id"] for link in changed["links"]] == [
        coffee_id,
        water_id,
        coffee_id,
    ]
    assert (changed["latitude"], changed["longitude"]) == (
        mine["latitude"],
        mine["longitude"],
    )
    assert (changed["place_name"], changed["place_id"]) == ("Bar Magenta", "place-magenta")
    assert (changed["mirror_role"], changed["mirror_state"]) == ("origin", "approved")
    # Marco's own Description stays his too.
    (his,) = await _transactions_on(client, marco, to_ame)
    assert (his["description"], his["mirror_state"]) == ("Ame's coffee", None)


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


async def test_a_replacement_still_pending_lists_the_links_my_transaction_has_now(
    client: AsyncClient,
) -> None:
    """Marco links his half while Ame's correction of it is still waiting:
    the replacement lists what his Transaction pays now (issue #167), and
    still does after Ame corrects again."""
    pair = await _approved(client, "replace-links")
    incomes = []
    for name in ("Chg relinks internet", "Chg relinks gas"):
        created = await client.post(
            "/recurring-incomes",
            json={
                "name": name,
                "amount": "10.00",
                "interval_value": 1,
                "interval_unit": "months",
                "start_date": "2026-11-01",
            },
            headers=pair.marco,
        )
        assert created.status_code == 201, created.text
        incomes.append(created.json()["id"])
    internet, gas = incomes
    await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    (first,) = await _drafts(client, pair.marco)
    assert first["links"] == []

    linked = await _edit(
        client, pair.marco, pair.twin["id"], links=[{"definition_id": internet}]
    )

    assert linked.status_code == 200, linked.text
    (waiting,) = await _drafts(client, pair.marco)
    assert (waiting["id"], waiting["amount"]) == (first["id"], "30.00")
    assert waiting["links"] == [{"kind": "income", "definition_id": internet}]

    kept = linked.json()["links"][0]["id"]
    await _edit(
        client,
        pair.marco,
        pair.twin["id"],
        links=[{"link_id": kept}, {"definition_id": gas}],
    )
    await _edit(client, pair.ame, pair.mine["id"], amount="35.00")

    (second,) = await _drafts(client, pair.marco)
    assert (second["id"], second["amount"]) == (first["id"], "35.00")
    assert second["links"] == [
        {"kind": "income", "definition_id": internet},
        {"kind": "income", "definition_id": gas},
    ]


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
    assert (draft["entered_by"], draft["own_wallet_field"]) == ("Ame", None)
    assert len(await _transactions_on(client, pair.marco, pair.from_ame)) == 1
    # Approve only.
    assert (
        await client.delete(f"/draft-transactions/{draft['id']}", headers=pair.marco)
    ).status_code == 422
    assert (await _approve(client, pair.marco, draft["id"])).status_code == 422

    approved = await _approve_change(client, pair.marco, draft["id"])

    assert approved.status_code == 200, approved.text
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

    approved = await _approve_change(client, pair.ame, draft["id"])

    assert approved.status_code == 200, approved.text
    (mine,) = approved.json()
    assert (mine["id"], mine["amount"]) == (pair.mine["id"], "18.00")
    assert (mine["mirror_role"], mine["mirror_state"]) == ("origin", "approved")
    twin = await _one(client, pair.marco, pair.from_ame, pair.twin["id"])
    assert twin["mirror_state"] is None
    assert await _drafts(client, pair.marco) == []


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

    approved = await _approve_change(client, pair.ame, draft["id"])

    assert approved.status_code == 200, approved.text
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

    approved = await _approve_change(client, pair.ame, to_ame["id"])

    assert approved.status_code == 200, approved.text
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
    assert undone.json()["mirror_key"] == pair.mine["mirror_key"]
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
    mine = await _one(client, pair.ame, pair.to_marco, pair.mine["id"])
    assert mine["mirror_state"] == "approved"


async def test_undoing_after_the_removal_was_approved_proposes_the_mirror_again(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "undo-late")
    await _delete(client, pair.ame, pair.mine["id"])
    (removal,) = await _drafts(client, pair.marco)
    await _approve_change(client, pair.marco, removal["id"])

    undone = await _undo(client, pair.ame, pair.mine)

    assert undone.status_code == 201, undone.text
    assert undone.json()["mirror_state"] == "pending"
    (draft,) = await _drafts(client, pair.marco)
    assert (draft["purpose"], draft["amount"]) == ("new", "20.00")


async def test_an_undo_cannot_tie_a_transaction_to_a_pair_it_is_not_a_half_of(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "undo-forged")
    savings = await _bank(client, pair.ame, "Savings")
    private = await _transfer(client, pair.ame, pair.bank, savings, amount="5.00")
    await _delete(client, pair.ame, private["id"])

    undone = await _undo(
        client, pair.ame, {**private, "mirror_key": pair.mine["mirror_key"]}
    )

    assert undone.status_code == 201, undone.text
    assert undone.json()["mirror_role"] is None
    assert await _drafts(client, pair.marco) == []

    # Nor a second entry on the Contact Wallet to a pair the first one holds.
    again = await _transfer(client, pair.ame, pair.bank, pair.to_marco, amount="5.00")
    (fresh,) = await _drafts(client, pair.marco)
    await _delete(client, pair.ame, again["id"])
    undone = await _undo(
        client, pair.ame, {**again, "mirror_key": pair.mine["mirror_key"]}
    )
    assert undone.status_code == 201, undone.text
    assert undone.json()["mirror_role"] is None
    assert fresh not in await _drafts(client, pair.marco)


async def test_an_undo_after_the_link_was_cut_and_made_again_proposes_nothing(
    client: AsyncClient,
) -> None:
    """Mirroring starts when a link is made (issues #156, #160): a
    Transaction first recorded under an earlier link is never proposed
    over a later one, Undo or not."""
    pair = await _pending(client, "undo-relink")
    assert (await _delete(client, pair.ame, pair.mine["id"])).status_code == 200
    cut = await client.delete(f"/wallets/{pair.to_marco}/link", headers=pair.ame)
    assert cut.status_code == 200, cut.text
    token = await invite(client, pair.ame, pair.to_marco)
    await accept(client, pair.marco, token, wallet_id=pair.from_ame)

    undone = await _undo(client, pair.ame, pair.mine)

    assert undone.status_code == 201, undone.text
    assert (undone.json()["mirror_role"], undone.json()["mirror_state"]) == (None, None)
    assert await _drafts(client, pair.marco) == []
    # It is an ordinary Transaction now: an edit proposes nothing either.
    await _edit(client, pair.ame, pair.mine["id"], amount="21.00")
    assert await _drafts(client, pair.marco) == []


async def test_an_undo_with_a_key_no_deleted_transaction_held_proposes_nothing(
    client: AsyncClient,
) -> None:
    """A client can send any key: one that never belonged to this
    Transaction on this link is ignored, even when no pair has it."""
    ame, marco, to_marco, _from_ame = await _pair(client, "chg-undo-unused-key")
    bank = await _bank(client, ame)
    savings = await _bank(client, ame, "Savings")
    private = await _transfer(client, ame, bank, savings, amount="5.00")
    assert (await _delete(client, ame, private["id"])).status_code == 200

    # Brought back onto the Contact Wallet with a made-up key.
    forged = await _undo(
        client,
        ame,
        {**private, "destination_wallet_id": to_marco, "mirror_key": "f" * 32},
    )

    assert forged.status_code == 201, forged.text
    assert (forged.json()["mirror_role"], forged.json()["mirror_state"]) == (None, None)
    assert await _drafts(client, marco) == []


# --- after the link is cut ----------------------------------------------------


async def test_after_the_link_is_cut_a_change_to_either_half_is_proposed_to_nobody(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "cut-after")
    cut = await client.delete(f"/wallets/{pair.to_marco}/link", headers=pair.ame)
    assert cut.status_code == 200, cut.text

    edited = await _edit(client, pair.ame, pair.mine["id"], amount="30.00")
    assert edited.status_code == 200, edited.text
    assert edited.json()["mirror_state"] is None
    assert (await _delete(client, pair.marco, pair.twin["id"])).status_code == 200

    assert await _drafts(client, pair.marco) == []
    assert await _drafts(client, pair.ame) == []


async def test_cutting_the_link_drops_the_replacement_and_the_removal_still_pending(
    client: AsyncClient,
) -> None:
    edited = await _approved(client, "cut-replacement")
    await _edit(client, edited.ame, edited.mine["id"], amount="30.00")
    deleted = await _approved(client, "cut-removal")
    await _delete(client, deleted.marco, deleted.twin["id"])

    await client.delete(f"/wallets/{edited.from_ame}/link", headers=edited.marco)
    await client.delete(f"/wallets/{deleted.to_marco}/link", headers=deleted.ame)

    assert await _drafts(client, edited.marco) == []
    assert len(await _transactions_on(client, edited.marco, edited.from_ame)) == 1
    assert await _drafts(client, deleted.ame) == []
    assert len(await _transactions_on(client, deleted.ame, deleted.to_marco)) == 1


# -- The live signal (issue #159) ----------------------------------------------


async def _signal_approved(client: AsyncClient, topic: str):
    """`_approved` with Accounts that have ids, for a recording notifier."""
    ame = await register_person(client, f"chg-{topic}-ame", prefix="mirror")
    marco = await register_person(client, f"chg-{topic}-marco", prefix="mirror")
    to_marco, from_ame = await link(client, ame, marco)
    bank = await _bank(client, ame.auth)
    marcos_bank = await _bank(client, marco.auth, "Marco Bank")
    mine = await _transfer(client, ame.auth, bank, to_marco["id"])
    (draft,) = await _drafts(client, marco.auth)
    twin = await _approve(
        client,
        marco.auth,
        draft["id"],
        {
            "type": "transfer",
            "amount": "20.00",
            "date": "2026-12-02",
            "source_wallet_id": from_ame["id"],
            "destination_wallet_id": marcos_bank,
        },
    )
    assert twin.status_code == 201, twin.text
    return ame, marco, mine, twin.json(), bank


async def test_an_edit_signals_the_other_side_only_when_something_reaches_it(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, marco, mine, _twin, bank = await _signal_approved(client, "signal-edit")
    own = await _expense(client, ame.auth, bank)
    notifier.take()

    await _edit(client, ame.auth, mine["id"], amount="30.00")
    assert notifier.take() == [{marco.id}]

    # The Description of a hand-typed Transfer does not travel.
    await _edit(client, ame.auth, mine["id"], description="Pizza")
    assert notifier.take() == []

    await _edit(client, ame.auth, own["id"], amount="1.00")
    assert notifier.take() == []


async def test_an_undo_and_an_approved_change_signal_the_other_side(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, marco, mine, twin, _bank_id = await _signal_approved(client, "signal-undo")
    await _delete(client, ame.auth, mine["id"])
    notifier.take()

    undone = await _undo(client, ame.auth, mine)
    assert undone.status_code == 201, undone.text
    assert notifier.take() == [{marco.id}]

    await _edit(client, marco.auth, twin["id"], amount="18.00")
    (draft,) = await _drafts(client, ame.auth)
    notifier.take()

    approved = await _approve_change(client, ame.auth, draft["id"])
    assert approved.status_code == 200, approved.text
    assert notifier.take() == [{marco.id}]

    refused = await _approve_change(client, ame.auth, draft["id"])
    assert refused.status_code == 403
    assert notifier.take() == []


# --- a Share pair (issue #157) ------------------------------------------------


async def _share_pair(client: AsyncClient, topic: str):
    """Ame paid 40.00 for a dinner with Marco, half each, and Marco
    Approved his Share — an Expense on his Contact Wallet for Ame — with a
    Category of his own. Ame, Marco, Ame's Share Transfer, Marco's Expense,
    Marco's Category."""
    ame, marco, to_marco, _from_ame = await _pair(client, f"chg-{topic}")
    bank = await _bank(client, ame)
    written = await client.post(
        "/shared-expenses",
        json={
            "date": "2026-12-03",
            "amount": "40.00",
            "description": "Dinner at Gino's",
            "wallet_id": bank,
            "contact_wallet_ids": [to_marco],
            "include_me": True,
        },
        headers=ame,
    )
    assert written.status_code == 201, written.text
    share = next(t for t in written.json()["transactions"] if t["type"] == "transfer")
    assert share["is_share"] is True
    mine = await create_category(client, marco, f"Chg {topic} dinners")
    (draft,) = await _drafts(client, marco)
    approved = await _approve(
        client,
        marco,
        draft["id"],
        {
            "type": "expense",
            "amount": draft["amount"],
            "date": draft["date"],
            "wallet_id": draft["wallet_id"],
            "category_id": mine["id"],
            "description": draft["description"],
        },
    )
    assert approved.status_code == 201, approved.text
    return ame, marco, share, approved.json(), mine


async def test_correcting_my_share_proposes_their_expense_with_their_category_kept(
    client: AsyncClient,
) -> None:
    ame, marco, share, twin, category = await _share_pair(client, "share-edit")

    edited = await _edit(client, ame, share["id"], amount="25.00")

    assert edited.status_code == 200, edited.text
    assert (edited.json()["is_share"], edited.json()["mirror_state"]) == (True, "change_pending")
    (draft,) = await _drafts(client, marco)
    assert (draft["purpose"], draft["type"], draft["amount"]) == ("replacement", "expense", "25.00")
    assert (draft["wallet_id"], draft["category_id"]) == (twin["wallet_id"], category["id"])

    approved = await _approve_change(client, marco, draft["id"])

    assert approved.status_code == 200, approved.text
    (changed,) = approved.json()
    assert (changed["id"], changed["type"], changed["amount"]) == (twin["id"], "expense", "25.00")
    assert (changed["category_id"], changed["description"]) == (category["id"], "Dinner at Gino's")


async def test_a_description_edit_of_my_share_is_proposed_with_their_category_kept(
    client: AsyncClient,
) -> None:
    ame, marco, share, twin, category = await _share_pair(client, "share-describe")

    edited = await _edit(client, ame, share["id"], description="Dinner and wine at Gino's")

    assert edited.json()["mirror_state"] == "change_pending"
    (draft,) = await _drafts(client, marco)
    assert (draft["purpose"], draft["amount"], draft["description"]) == (
        "replacement",
        twin["amount"],
        "Dinner and wine at Gino's",
    )
    approved = await _approve_change(client, marco, draft["id"])
    assert approved.status_code == 200, approved.text
    (changed,) = approved.json()
    assert (changed["id"], changed["description"], changed["category_id"]) == (
        twin["id"],
        "Dinner and wine at Gino's",
        category["id"],
    )


async def test_an_amount_edit_alone_keeps_the_description_the_receiver_gave(
    client: AsyncClient,
) -> None:
    """What travels is what was edited: Marco renamed his Share (proposed
    to Ame, still waiting), and Ame correcting the amount proposes the
    amount, not her Description over his."""
    ame, marco, share, twin, _category = await _share_pair(client, "share-own-words")
    renamed = await _edit(client, marco, twin["id"], description="Gino's")
    assert renamed.status_code == 200, renamed.text

    await _edit(client, ame, share["id"], amount="25.00")

    (draft,) = await _drafts(client, marco)
    assert (draft["amount"], draft["description"]) == ("25.00", "Gino's")


async def test_correcting_their_share_expense_proposes_my_share_transfer_back(
    client: AsyncClient,
) -> None:
    ame, marco, share, twin, _category = await _share_pair(client, "share-twin-edit")

    await _edit(client, marco, twin["id"], amount="15.00")

    (draft,) = await _drafts(client, ame)
    # My own half as it would become: still my Share Transfer, not the
    # shape their Expense would be mirrored as.
    assert (draft["purpose"], draft["type"], draft["amount"]) == ("replacement", "transfer", "15.00")
    assert (draft["source_wallet_id"], draft["destination_wallet_id"]) == (
        share["source_wallet_id"],
        share["destination_wallet_id"],
    )
    approved = await _approve_change(client, ame, draft["id"])
    assert approved.status_code == 200, approved.text
    (changed,) = approved.json()
    assert (changed["id"], changed["amount"], changed["is_share"]) == (share["id"], "15.00", True)


async def test_undoing_the_deletion_of_a_share_still_pending_proposes_it_again_as_an_expense(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, from_ame = await _pair(client, "chg-share-undo")
    bank = await _bank(client, ame)
    written = await client.post(
        "/shared-expenses",
        json={
            "date": "2026-12-03",
            "amount": "40.00",
            "description": "Dinner at Gino's",
            "wallet_id": bank,
            "contact_wallet_ids": [to_marco],
            "include_me": False,
        },
        headers=ame,
    )
    (share,) = written.json()["transactions"]
    await _delete(client, ame, share["id"])
    assert await _drafts(client, marco) == []

    undone = await _undo(client, ame, share)

    assert undone.status_code == 201, undone.text
    assert (undone.json()["is_share"], undone.json()["mirror_state"]) == (True, "pending")
    (draft,) = await _drafts(client, marco)
    assert (draft["type"], draft["amount"], draft["wallet_id"]) == ("expense", "40.00", from_ame)
    assert draft["description"] == "Dinner at Gino's"


# --- once the link has ended (issue #160) ---------------------------------------


async def test_once_the_link_is_cut_an_approved_twin_reads_as_an_ordinary_transaction(
    client: AsyncClient,
) -> None:
    pair = await _approved(client, "cut-twin")
    cut = await client.delete(f"/wallets/{pair.from_ame}/link", headers=pair.marco)
    assert cut.status_code == 200, cut.text

    twin = await _one(client, pair.marco, pair.from_ame, pair.twin["id"])
    assert (twin["mirror_role"], twin["mirror_state"], twin["mirror_key"]) == (None, None, None)
    mine = await _one(client, pair.ame, pair.to_marco, pair.mine["id"])
    assert (mine["mirror_role"], mine["mirror_state"], mine["mirror_key"]) == (None, None, None)

    edited = await _edit(client, pair.marco, pair.twin["id"], amount="18.00")

    assert edited.status_code == 200, edited.text
    assert (edited.json()["mirror_role"], edited.json()["mirror_state"]) == (None, None)
    assert await _drafts(client, pair.ame) == []
    # Deleted and undone, it is still one nobody else sees.
    await _delete(client, pair.marco, pair.twin["id"])
    undone = await _undo(client, pair.marco, edited.json())
    assert undone.status_code == 201, undone.text
    assert undone.json()["mirror_role"] is None
    assert await _drafts(client, pair.ame) == []
