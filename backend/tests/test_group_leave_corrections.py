"""Leaving, rejoining and a late claim around corrected and deleted Shared
Expenses, through the HTTP seam (issues #145 and #143, ADR-0039).

Leaving drops every pending Draft that came from the Group — replacements
and removals too — and frees the Transactions the Account keeps. Coming
back, the Account is proposed whatever happened meanwhile to what it had
Approved: the replacement of a corrected Shared Expense, the removal of a
deleted one, nothing for one that did not change. A late claim never sees
a deleted Shared Expense.

Each test registers its own Accounts (emails `shared-correct-leave-…`):
the database is shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

from test_group_tally import _sides
from test_shared_expense_bundles import _approve_bundle
from test_shared_expense_corrections import (
    _ame_paid,
    _correct,
    _delete,
    _marco_approves,
)
from test_shared_expenses import (
    Auth,
    _balances,
    _drafts,
    _enter,
    _join,
    _member,
    _read_group,
    _register,
    _transactions_on,
)


async def _leave(client: AsyncClient, auth: Auth, group: dict) -> None:
    response = await client.post(f"/groups/{group['id']}/leave", headers=auth)
    assert response.status_code == 204, response.text


async def _wallet_for(client: AsyncClient, auth: Auth, group: dict, name: str) -> int:
    return _member(await _read_group(client, auth, group["id"]), name)["wallet_id"]


async def test_a_late_claim_brings_nothing_for_a_deleted_shared_expense(
    client: AsyncClient,
) -> None:
    ame, _marco, group, dinner, bank = await _ame_paid(client, "leave-late-deleted")
    taxi = await _enter(
        client, ame, group, amount="30.00", members=["Ame", "Chiara"], wallet_id=bank,
        description="Taxi",
    )
    assert taxi.status_code == 201, taxi.text
    taxi_entry = next(e for e in taxi.json()["shared_expenses"] if e["description"] == "Taxi")
    assert (await _delete(client, ame, group, taxi_entry)).status_code == 204
    chiara = await _register(client, "correct-leave-late-deleted-chiara")

    await _join(client, chiara, group, "Chiara")

    (draft,) = await _drafts(client, chiara)
    assert (draft["description"], draft["amount"], draft["purpose"]) == (
        "Dinner",
        "20.00",
        "new",
    )
    assert draft["shared_expense_id"] == dinner["id"]


async def test_leaving_removes_pending_replacement_and_removal_drafts_too(
    client: AsyncClient,
) -> None:
    ame, marco, group, dinner, bank = await _ame_paid(client, "leave-pending")
    taxi = await _enter(
        client, ame, group, amount="30.00", members=["Ame", "Marco"], wallet_id=bank,
        description="Taxi",
    )
    assert taxi.status_code == 201, taxi.text
    taxi_entry = next(e for e in taxi.json()["shared_expenses"] if e["description"] == "Taxi")
    for draft in await _drafts(client, marco):
        approved = await _approve_bundle(client, marco, [draft])
        assert approved.status_code == 201, approved.text
    assert (await _correct(client, ame, group, dinner, amount="90.00")).status_code == 200
    assert (await _delete(client, ame, group, taxi_entry)).status_code == 204
    assert sorted(d["purpose"] for d in await _drafts(client, marco)) == [
        "removal",
        "replacement",
    ]
    before = await _balances(client, marco)

    await _leave(client, marco, group)

    assert await _drafts(client, marco) == []
    # What he had Approved is still in his ledger, untouched.
    assert await _balances(client, marco) == before
    assert before["Ame"] == Decimal("-35.00")


async def test_a_transaction_from_a_shared_expense_is_free_once_its_account_has_left(
    client: AsyncClient,
) -> None:
    ame, marco, group, _dinner, _bank = await _ame_paid(client, "leave-unlock")
    await _marco_approves(client, marco)
    ames_wallet = await _wallet_for(client, marco, group, "Ame")
    (mine,) = await _transactions_on(client, marco, ames_wallet)
    url = f"/transactions/{mine['id']}"
    assert mine["locked_by_shared_expense"] is True
    assert (await client.patch(url, json={"amount": "5.00"}, headers=marco)).status_code == 422
    assert (await client.delete(url, headers=marco)).status_code == 422

    await _leave(client, marco, group)

    (mine,) = await _transactions_on(client, marco, ames_wallet)
    assert mine["locked_by_shared_expense"] is False
    edited = await client.patch(
        url, json={"amount": "5.00", "date": "2026-11-30"}, headers=marco
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["amount"], edited.json()["date"][:10]) == ("5.00", "2026-11-30")
    assert (await _balances(client, marco))["Ame"] == Decimal("-5.00")
    assert (await client.delete(url, headers=marco)).status_code == 200
    assert await _transactions_on(client, marco, ames_wallet) == []
    # Ame's side of the dinner is as it was.
    assert (await _balances(client, ame))["Marco"] == Decimal("20.00")


async def test_rejoining_proposes_the_replacement_of_what_was_corrected_meanwhile(
    client: AsyncClient,
) -> None:
    ame, marco, group, dinner, _bank = await _ame_paid(client, "leave-rejoin-corrected")
    await _marco_approves(client, marco)
    await _leave(client, marco, group)
    assert (await _correct(client, ame, group, dinner, amount="90.00")).status_code == 200
    # Nothing reaches an Account that is not in the Group.
    assert await _drafts(client, marco) == []

    rejoined = await _join(client, marco, group, "Marco")

    (draft,) = await _drafts(client, marco)
    assert (draft["purpose"], draft["type"], draft["amount"], draft["changed_by"]) == (
        "replacement",
        "expense",
        "30.00",
        "Ame",
    )
    assert draft["wallet_id"] == _member(rejoined, "Ame")["wallet_id"]
    (entry,) = rejoined["shared_expenses"]
    assert _sides(rejoined, entry)["Marco"] == "pending"
    # Still his own Approve; then his ledger says the corrected Share.
    assert (await _balances(client, marco))["Ame"] == Decimal("-20.00")
    approved = await _approve_bundle(client, marco, [draft])
    assert approved.status_code == 201, approved.text
    assert (await _balances(client, marco))["Ame"] == Decimal("-30.00")
    (only,) = await _transactions_on(client, marco, draft["wallet_id"])
    assert only["amount"] == "30.00"


async def test_rejoining_proposes_the_removal_of_what_was_deleted_meanwhile(
    client: AsyncClient,
) -> None:
    ame, marco, group, dinner, _bank = await _ame_paid(client, "leave-rejoin-deleted")
    await _marco_approves(client, marco)
    await _leave(client, marco, group)
    assert (await _delete(client, ame, group, dinner)).status_code == 204

    rejoined = await _join(client, marco, group, "Marco")

    assert rejoined["shared_expenses"] == []
    (draft,) = await _drafts(client, marco)
    assert (draft["purpose"], draft["amount"], draft["description"]) == (
        "removal",
        "20.00",
        "Dinner",
    )
    approved = await _approve_bundle(client, marco, [draft])
    assert approved.status_code == 201, approved.text
    assert approved.json() == []
    assert (await _balances(client, marco))["Ame"] == Decimal("0.00")
    assert await _drafts(client, marco) == []


async def test_rejoining_proposes_the_removal_when_the_correction_left_the_member_out(
    client: AsyncClient,
) -> None:
    ame, marco, group, dinner, _bank = await _ame_paid(client, "leave-rejoin-left-out")
    await _marco_approves(client, marco)
    await _leave(client, marco, group)
    corrected = await _correct(client, ame, group, dinner, members=["Ame", "Chiara"])
    assert corrected.status_code == 200, corrected.text

    await _join(client, marco, group, "Marco")

    (draft,) = await _drafts(client, marco)
    assert (draft["purpose"], draft["amount"]) == ("removal", "20.00")


async def test_rejoining_proposes_nothing_for_what_did_not_change_whatever_is_my_own_on_it(
    client: AsyncClient,
) -> None:
    """The Description and the Category of my Transaction are mine: having
    set them does not make my side stale. A correction of the Description
    alone changes nothing in what the Shared Expense means for me either."""
    ame, marco, group, dinner, _bank = await _ame_paid(client, "leave-rejoin-same")
    await _marco_approves(client, marco)
    ames_wallet = await _wallet_for(client, marco, group, "Ame")
    (mine,) = await _transactions_on(client, marco, ames_wallet)
    renamed = await client.patch(
        f"/transactions/{mine['id']}",
        json={"amount": "20.00", "date": "2026-12-01", "description": "My part"},
        headers=marco,
    )
    assert renamed.status_code == 200, renamed.text
    await _leave(client, marco, group)
    assert (
        await _correct(client, ame, group, dinner, description="Dinner at the port")
    ).status_code == 200

    rejoined = await _join(client, marco, group, "Marco")

    assert await _drafts(client, marco) == []
    (entry,) = rejoined["shared_expenses"]
    assert _sides(rejoined, entry)["Marco"] == "approved"
    (mine,) = await _transactions_on(client, marco, ames_wallet)
    assert (mine["description"], mine["locked_by_shared_expense"]) == ("My part", True)
