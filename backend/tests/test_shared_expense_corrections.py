"""Correcting and deleting a Shared Expense through the HTTP seam (issue
#143, ADR-0039).

Any Account in the Group corrects or deletes any Shared Expense. Nobody
else's Transactions change by that: a side still pending changes or
disappears by itself, a side already Approved receives a bundle that
replaces or removes its Transactions when Approved. The Account that makes
the change is its own hand: its own Transactions change at once.

Each test registers its own Accounts (emails `shared-correct-…`): the
database is shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

from test_mirrors import _backup_and_restore
from test_shared_expense_bundles import _approve_bundle
from test_shared_expenses import (
    Auth,
    _balances,
    _category,
    _drafts,
    _enter,
    _member,
    _read_group,
    _shares,
    _transactions_on,
    _trio,
    _wallet,
)


async def _correct(
    client: AsyncClient,
    auth: Auth,
    group: dict,
    entry: dict,
    *,
    amount: str | None = None,
    payer: str | None = None,
    members: list[str] | None = None,
    shares: dict[str, str] | None = None,
    date: str | None = None,
    description: str | None = None,
    wallet_id: int | None = None,
    category_id: int | None = None,
):
    """Correct `entry`, sending the whole Shared Expense as the form does:
    what is not named keeps its value, and the split stays equal among the
    same Members unless `members` or `shares` says otherwise."""
    payload: dict = {
        "date": date or entry["date"],
        "amount": amount or entry["amount"],
        "description": description or entry["description"],
        "payer_member_id": (
            _member(group, payer)["id"] if payer else entry["payer_member_id"]
        ),
        "wallet_id": wallet_id,
        "category_id": category_id,
    }
    if shares is not None:
        payload["shares"] = [
            {"member_id": _member(group, name)["id"], "amount": share}
            for name, share in shares.items()
        ]
    elif members is not None:
        payload["member_ids"] = [_member(group, name)["id"] for name in members]
    else:
        payload["member_ids"] = [share["member_id"] for share in entry["shares"]]
    return await client.patch(
        f"/groups/{group['id']}/shared-expenses/{entry['id']}",
        json=payload,
        headers=auth,
    )


async def _delete(client: AsyncClient, auth: Auth, group: dict, entry: dict):
    return await client.delete(
        f"/groups/{group['id']}/shared-expenses/{entry['id']}", headers=auth
    )


async def _ame_paid(client: AsyncClient, topic: str) -> tuple[Auth, Auth, dict, dict, int]:
    """Ame paid a €60 dinner for the three of them from her Bank (€500).
    Returns Ame, Marco, the Group as Ame sees it, the Shared Expense and
    Ame's Bank."""
    ame, marco, group = await _trio(client, f"correct-{topic}")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    response = await _enter(
        client, ame, group, amount="60.00", members=["Ame", "Marco", "Chiara"], wallet_id=bank
    )
    assert response.status_code == 201, response.text
    group = response.json()
    return ame, marco, group, group["shared_expenses"][0], bank


async def _marco_approves(client: AsyncClient, marco: Auth) -> None:
    drafts = await _drafts(client, marco)
    response = await _approve_bundle(client, marco, drafts)
    assert response.status_code == 201, response.text


async def _side(client: AsyncClient, auth: Auth, group: dict, name: str) -> str:
    """The one word the Group says about a Member's side of its only
    Shared Expense."""
    (entry,) = (await _read_group(client, auth, group["id"]))["shared_expenses"]
    member_id = _member(group, name)["id"]
    return next(s["state"] for s in entry["sides"] if s["member_id"] == member_id)


def _ledger(transactions: list[dict]) -> list[tuple]:
    """What a Wallet's Transactions say, oldest first, opening aside."""
    return [
        (t["type"], t["amount"], t["date"], t["description"])
        for t in sorted(transactions, key=lambda t: t["id"])
        if t["type"] != "opening_balance"
    ]


# --- Who may correct, and what -------------------------------------------------


async def test_any_member_corrects_everything_and_the_group_shows_who_last_changed_it(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "anyone")
    assert entry["changed_by_member_id"] == _member(group, "Ame")["id"]

    response = await _correct(
        client,
        marco,
        group,
        entry,
        date="2026-12-02",
        amount="90.00",
        description="Dinner at the port",
        shares={"Ame": "50.00", "Chiara": "40.00"},
    )

    assert response.status_code == 200, response.text
    for auth in (ame, marco):
        page = await _read_group(client, auth, group["id"])
        (seen,) = page["shared_expenses"]
        assert seen["id"] == entry["id"]
        assert (seen["date"], seen["amount"], seen["description"]) == (
            "2026-12-02",
            "90.00",
            "Dinner at the port",
        )
        assert _shares(page, seen) == {"Ame": "50.00", "Chiara": "40.00"}
        assert seen["entered_by_member_id"] == _member(group, "Ame")["id"]
        assert seen["changed_by_member_id"] == _member(group, "Marco")["id"]


async def test_an_account_outside_the_group_can_neither_correct_nor_delete(
    client: AsyncClient,
) -> None:
    ame, _marco, group, entry, _bank = await _ame_paid(client, "outside")
    outsider, _other, others_group = await _trio(client, "correct-outside-other")

    assert (await _correct(client, outsider, group, entry, amount="1.00")).status_code == 403
    assert (await _delete(client, outsider, group, entry)).status_code == 403
    # Nor through a Group of one's own.
    assert (
        await _correct(client, outsider, others_group, entry, amount="1.00")
    ).status_code == 403
    assert (await _delete(client, outsider, others_group, entry)).status_code == 403
    (seen,) = (await _read_group(client, ame, group["id"]))["shared_expenses"]
    assert seen["amount"] == "60.00"


async def test_a_refused_correction_changes_nothing_for_anyone(client: AsyncClient) -> None:
    ame, marco, group, entry, bank = await _ame_paid(client, "refused")
    before = (await _balances(client, ame), await _drafts(client, marco))

    response = await _correct(
        client, ame, group, entry, amount="90.00", shares={"Ame": "50.00", "Marco": "30.00"}
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "The Shares must sum to the amount"
    (seen,) = (await _read_group(client, ame, group["id"]))["shared_expenses"]
    assert seen["amount"] == "60.00"
    assert (await _balances(client, ame), await _drafts(client, marco)) == before
    assert len(_ledger(await _transactions_on(client, ame, bank))) == 3


# --- A side still pending follows by itself --------------------------------------


async def test_a_pending_draft_follows_a_correction_and_goes_with_a_deletion(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "pending")
    (before,) = await _drafts(client, marco)
    assert (before["amount"], before["purpose"]) == ("20.00", "new")

    response = await _correct(
        client, ame, group, entry, amount="90.00", date="2026-12-03", description="Lunch"
    )

    assert response.status_code == 200, response.text
    (after,) = await _drafts(client, marco)
    assert (after["amount"], after["date"], after["description"], after["purpose"]) == (
        "30.00",
        "2026-12-03",
        "Lunch",
        "new",
    )

    assert (await _delete(client, ame, group, entry)).status_code == 204
    assert await _drafts(client, marco) == []


async def test_a_deleted_shared_expense_is_gone_from_the_group_for_everyone(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "gone")

    assert (await _delete(client, marco, group, entry)).status_code == 204

    for auth in (ame, marco):
        assert (await _read_group(client, auth, group["id"]))["shared_expenses"] == []
    # It cannot be corrected or deleted a second time.
    assert (await _correct(client, ame, group, entry, amount="1.00")).status_code == 403
    assert (await _delete(client, ame, group, entry)).status_code == 403


# --- The one who changes it is its own hand --------------------------------------


async def test_correcting_my_own_shared_expense_changes_my_transactions_at_once(
    client: AsyncClient,
) -> None:
    ame, _marco, group, _entry, _bank = await _trio_with_category(client)
    entry = group["shared_expenses"][0]
    bank, food = group["_bank"], group["_food"]

    response = await _correct(
        client, ame, group, entry, amount="90.00", date="2026-12-05", description="Lunch"
    )

    assert response.status_code == 200, response.text
    assert await _drafts(client, ame) == []
    mine = [t for t in await _transactions_on(client, ame, bank) if t["type"] != "opening_balance"]
    assert _ledger(mine) == [
        ("expense", "30.00", "2026-12-05", "Lunch"),
        ("transfer", "30.00", "2026-12-05", "Lunch"),
        ("transfer", "30.00", "2026-12-05", "Lunch"),
    ]
    # The Wallet I paid with and my Category are kept: I was not asked again.
    assert [t["category_id"] for t in sorted(mine, key=lambda t: t["id"])] == [food, None, None]
    assert all(t["shared_expense_id"] == entry["id"] for t in mine)
    assert await _balances(client, ame) == {
        "Bank": Decimal("410.00"),
        "Marco": Decimal("30.00"),
        "Chiara": Decimal("30.00"),
    }


async def _trio_with_category(client: AsyncClient) -> tuple[Auth, Auth, dict, dict, int]:
    """As `_ame_paid`, with a Category on Ame's own Share; the Group
    carries her Bank and Category under `_bank` and `_food`."""
    ame, marco, group = await _trio(client, "correct-own")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    food = await _category(client, ame, "Correction food")
    response = await _enter(
        client,
        ame,
        group,
        amount="60.00",
        members=["Ame", "Marco", "Chiara"],
        wallet_id=bank,
        category_id=food,
    )
    assert response.status_code == 201, response.text
    group = response.json() | {"_bank": bank, "_food": food}
    return ame, marco, group, group["shared_expenses"][0], bank


async def test_deleting_my_own_shared_expense_removes_my_transactions_at_once(
    client: AsyncClient,
) -> None:
    ame, _marco, group, entry, bank = await _ame_paid(client, "own-delete")

    assert (await _delete(client, ame, group, entry)).status_code == 204

    assert _ledger(await _transactions_on(client, ame, bank)) == []
    assert await _balances(client, ame) == {
        "Bank": Decimal("500.00"),
        "Marco": Decimal("0.00"),
        "Chiara": Decimal("0.00"),
    }
    assert await _drafts(client, ame) == []


async def test_a_corrector_who_approved_has_their_transactions_rewritten_and_one_who_did_not_keeps_a_draft(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "non-payer")
    marcos_group = await _read_group(client, marco, group["id"])
    ames_wallet = _member(marcos_group, "Ame")["wallet_id"]

    # Marco has not Approved: his correction leaves him a Draft, like anyone.
    assert (await _correct(client, marco, group, entry, amount="90.00")).status_code == 200
    (draft,) = await _drafts(client, marco)
    assert (draft["amount"], draft["purpose"]) == ("30.00", "new")
    assert await _transactions_on(client, marco, ames_wallet) == []

    # Once Approved, his next correction is his own hand.
    await _marco_approves(client, marco)
    assert (await _correct(client, marco, group, entry, amount="120.00")).status_code == 200
    assert await _drafts(client, marco) == []
    assert _ledger(await _transactions_on(client, marco, ames_wallet)) == [
        ("expense", "40.00", "2026-12-01", "Dinner")
    ]
    assert (await _balances(client, marco))["Ame"] == Decimal("-40.00")
    # Ame, who paid and did not make this change, is only proposed it.
    (ames,) = {(d["purpose"], d["changed_by"]) for d in await _drafts(client, ame)}
    assert ames == ("replacement", "Marco")


# --- A side already Approved is only ever proposed the change --------------------


async def test_an_account_that_approved_gets_a_replacement_bundle_that_replaces_in_one_step(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "replace")
    marcos_group = await _read_group(client, marco, group["id"])
    ames_wallet = _member(marcos_group, "Ame")["wallet_id"]
    await _marco_approves(client, marco)
    assert await _side(client, ame, group, "Marco") == "approved"

    assert (await _correct(client, ame, group, entry, amount="90.00")).status_code == 200

    # His ledger has not caught up: the Group says so (issue #144).
    assert await _side(client, ame, group, "Marco") == "pending"
    # Nobody else changed his ledger.
    assert _ledger(await _transactions_on(client, marco, ames_wallet)) == [
        ("expense", "20.00", "2026-12-01", "Dinner")
    ]
    (draft,) = await _drafts(client, marco)
    assert (draft["type"], draft["amount"], draft["purpose"], draft["wallet_id"]) == (
        "expense",
        "30.00",
        "replacement",
        ames_wallet,
    )
    assert draft["shared_expense_id"] == entry["id"]
    # A second correction replaces the pending replacement: still one bundle.
    assert (await _correct(client, ame, group, entry, amount="120.00")).status_code == 200
    (draft,) = await _drafts(client, marco)
    assert (draft["amount"], draft["purpose"]) == ("40.00", "replacement")
    # It has no Discard, and is never Approved outside its bundle.
    assert (
        await client.delete(f"/draft-transactions/{draft['id']}", headers=marco)
    ).status_code == 422
    alone = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
    assert alone.status_code == 422

    response = await _approve_bundle(client, marco, [draft])

    assert response.status_code == 201, response.text
    assert await _drafts(client, marco) == []
    assert _ledger(await _transactions_on(client, marco, ames_wallet)) == [
        ("expense", "40.00", "2026-12-01", "Dinner")
    ]
    assert (await _balances(client, marco))["Ame"] == Decimal("-40.00")
    assert await _side(client, ame, group, "Marco") == "approved"


async def test_a_replacement_keeps_the_category_i_had_chosen(client: AsyncClient) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "replace-category")
    food = await _category(client, marco, "Correction keeps food")
    drafts = await _drafts(client, marco)
    assert (await _approve_bundle(client, marco, drafts, category_id=food)).status_code == 201

    assert (await _correct(client, ame, group, entry, amount="90.00")).status_code == 200

    (draft,) = await _drafts(client, marco)
    assert draft["category_id"] == food
    (transaction,) = (await _approve_bundle(client, marco, [draft])).json()
    assert (transaction["amount"], transaction["category_id"]) == ("30.00", food)


async def test_a_replacement_that_cannot_be_saved_writes_nothing_and_keeps_the_old_transactions(
    client: AsyncClient,
) -> None:
    """Marco paid and Approved; after a correction his replacement is
    refused on a Wallet that cannot pay. Nothing of his changes by that."""
    ame, marco, group = await _trio(client, "correct-replace-refused")
    response = await client.post(
        f"/groups/{group['id']}/shared-expenses",
        json={
            "date": "2026-12-01",
            "amount": "60.00",
            "description": "Dinner",
            "payer_member_id": _member(group, "Marco")["id"],
            "member_ids": [member["id"] for member in group["members"]],
        },
        headers=ame,
    )
    assert response.status_code == 201, response.text
    entry = response.json()["shared_expenses"][0]
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")
    drafts = await _drafts(client, marco)
    assert (await _approve_bundle(client, marco, drafts, wallet_id=bank)).status_code == 201
    assert (await _correct(client, ame, group, entry, amount="90.00")).status_code == 200
    drafts = await _drafts(client, marco)
    assert [(d["type"], d["amount"], d["purpose"]) for d in drafts] == [
        ("expense", "30.00", "replacement"),
        ("transfer", "30.00", "replacement"),
        ("transfer", "30.00", "replacement"),
    ]

    marcos_group = await _read_group(client, marco, group["id"])
    not_his_own = _member(marcos_group, "Ame")["wallet_id"]

    refused = await _approve_bundle(client, marco, drafts, wallet_id=not_his_own)

    assert refused.status_code == 422
    assert len(await _drafts(client, marco)) == 3
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("240.00")

    approved = await _approve_bundle(client, marco, drafts, wallet_id=bank)
    assert approved.status_code == 201, approved.text
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("210.00")
    assert _ledger(await _transactions_on(client, marco, bank)) == [
        ("expense", "30.00", "2026-12-01", "Dinner"),
        ("transfer", "30.00", "2026-12-01", "Dinner"),
        ("transfer", "30.00", "2026-12-01", "Dinner"),
    ]


async def test_an_account_that_approved_gets_a_removal_on_a_deletion_and_approving_removes(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "remove")
    marcos_group = await _read_group(client, marco, group["id"])
    ames_wallet = _member(marcos_group, "Ame")["wallet_id"]
    await _marco_approves(client, marco)

    assert (await _delete(client, ame, group, entry)).status_code == 204

    # His Transaction stays until his own tap.
    assert (await _balances(client, marco))["Ame"] == Decimal("-20.00")
    (draft,) = await _drafts(client, marco)
    # The removal says what it removes, and where it came from.
    assert (
        draft["purpose"],
        draft["type"],
        draft["amount"],
        draft["date"],
        draft["description"],
        draft["wallet_id"],
        draft["shared_expense_id"],
        draft["group_name"],
        draft["entered_by"],
    ) == (
        "removal",
        "expense",
        "20.00",
        "2026-12-01",
        "Dinner",
        ames_wallet,
        entry["id"],
        "Sardinia",
        "Ame",
    )
    assert (
        await client.delete(f"/draft-transactions/{draft['id']}", headers=marco)
    ).status_code == 422
    alone = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
    assert alone.status_code == 422

    response = await _approve_bundle(client, marco, [draft])

    assert response.status_code == 201, response.text
    assert response.json() == []
    assert await _drafts(client, marco) == []
    assert _ledger(await _transactions_on(client, marco, ames_wallet)) == []
    assert (await _balances(client, marco))["Ame"] == Decimal("0.00")


async def test_a_correction_that_leaves_an_approved_account_no_share_proposes_a_removal(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "no-share")
    await _marco_approves(client, marco)

    response = await _correct(client, ame, group, entry, members=["Ame", "Chiara"])

    assert response.status_code == 200, response.text
    (draft,) = await _drafts(client, marco)
    assert (draft["purpose"], draft["amount"]) == ("removal", "20.00")
    # It names who made the change: whom to talk to.
    assert (draft["entered_by"], draft["changed_by"]) == ("Ame", "Ame")
    # Given a Share again before he Approved, it is a replacement once more.
    response = await _correct(
        client, ame, group, response.json()["shared_expenses"][0], members=["Ame", "Marco"]
    )
    assert response.status_code == 200, response.text
    (draft,) = await _drafts(client, marco)
    assert (draft["purpose"], draft["amount"]) == ("replacement", "30.00")


# --- Changing who paid -----------------------------------------------------------


async def test_handing_the_payment_to_someone_else_turns_my_side_into_one_expense_on_their_wallet(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, bank = await _ame_paid(client, "payer-away")

    response = await _correct(client, ame, group, entry, payer="Marco")

    assert response.status_code == 200, response.text
    assert _ledger(await _transactions_on(client, ame, bank)) == []
    marcos_wallet = _member(group, "Marco")["wallet_id"]
    assert _ledger(await _transactions_on(client, ame, marcos_wallet)) == [
        ("expense", "20.00", "2026-12-01", "Dinner")
    ]
    assert await _balances(client, ame) == {
        "Bank": Decimal("500.00"),
        "Marco": Decimal("-20.00"),
        "Chiara": Decimal("0.00"),
    }
    # Marco, now the payer, holds the payer's bundle, still to Approve.
    assert [(d["type"], d["amount"], d["purpose"]) for d in await _drafts(client, marco)] == [
        ("expense", "20.00", "new"),
        ("transfer", "20.00", "new"),
        ("transfer", "20.00", "new"),
    ]


async def test_becoming_the_payer_by_my_own_correction_needs_the_wallet_i_paid_with(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "payer-me")
    marcos_group = await _read_group(client, marco, group["id"])
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")

    refused = await _correct(client, marco, marcos_group, entry, payer="Marco")

    assert refused.status_code == 422
    assert refused.json()["detail"] == "Choose the Wallet you paid with"
    (seen,) = (await _read_group(client, marco, group["id"]))["shared_expenses"]
    assert seen["payer_member_id"] == _member(group, "Ame")["id"]
    assert len(await _drafts(client, marco)) == 1

    response = await _correct(
        client, marco, marcos_group, entry, payer="Marco", wallet_id=bank
    )

    assert response.status_code == 200, response.text
    assert await _drafts(client, marco) == []
    assert _ledger(await _transactions_on(client, marco, bank)) == [
        ("expense", "20.00", "2026-12-01", "Dinner"),
        ("transfer", "20.00", "2026-12-01", "Dinner"),
        ("transfer", "20.00", "2026-12-01", "Dinner"),
    ]
    # Ame, who had her own Transactions as the payer, is proposed the change.
    (ames,) = await _drafts(client, ame)
    assert (ames["type"], ames["amount"], ames["purpose"]) == ("expense", "20.00", "replacement")


# --- What a Shared Expense fixes on the Transactions it gave ----------------------


async def test_a_transaction_from_a_shared_expense_keeps_its_amount_and_date_and_stays_in_the_ledger(
    client: AsyncClient,
) -> None:
    ame, _marco, _group, _entry, bank = await _ame_paid(client, "locks")
    food = await _category(client, ame, "Correction lock food")
    transactions = sorted(
        (t for t in await _transactions_on(client, ame, bank) if t["type"] == "expense"),
        key=lambda t: t["id"],
    )
    (mine,) = transactions
    assert mine["locked_by_shared_expense"] is True
    url = f"/transactions/{mine['id']}"

    assert (await client.patch(url, json={"amount": "5.00"}, headers=ame)).status_code == 422
    assert (await client.patch(url, json={"date": "2026-11-30"}, headers=ame)).status_code == 422
    removed = await client.delete(url, headers=ame)
    assert removed.status_code == 422
    assert "Shared Expense" in removed.json()["detail"]

    # What is mine stays mine to set; the form sends the fixed fields back unchanged.
    kept = await client.patch(
        url,
        json={
            "amount": "20.00",
            "date": "2026-12-01",
            "category_id": food,
            "description": "My part of the dinner",
            "latitude": "39.2238",
            "longitude": "9.1217",
        },
        headers=ame,
    )
    assert kept.status_code == 200, kept.text
    assert (kept.json()["category_id"], kept.json()["description"]) == (
        food,
        "My part of the dinner",
    )
    assert (await _balances(client, ame))["Bank"] == Decimal("440.00")


# --- A correction changes lines in place: what is mine on them stays ------------


def _mine(transaction: dict) -> tuple:
    """What an Account may set on a Transaction that came from a Shared
    Expense: its Category, Description and Geographic Location."""
    return (
        transaction["category_id"],
        transaction["description"],
        transaction["latitude"],
        transaction["longitude"],
        transaction["place_name"],
    )


async def _make_it_mine(
    client: AsyncClient, auth: Auth, transaction: dict, food: int
) -> tuple:
    """Set all of `_mine` on a Transaction; answers it as the ledger has it."""
    response = await client.patch(
        f"/transactions/{transaction['id']}",
        json={
            "category_id": food,
            "description": "My part of the dinner",
            "latitude": "39.2238",
            "longitude": "9.1217",
            "place_name": "Cagliari",
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text
    mine = _mine(response.json())
    assert mine[:2] == (food, "My part of the dinner") and None not in mine
    return mine


async def test_correcting_keeps_what_i_set_on_my_own_transactions(
    client: AsyncClient,
) -> None:
    ame, _marco, group, entry, bank = await _ame_paid(client, "inplace-own")
    food = await _category(client, ame, "In place own food")
    before = {t["id"]: t for t in await _transactions_on(client, ame, bank)}
    (expense,) = [t for t in before.values() if t["type"] == "expense"]
    mine = await _make_it_mine(client, ame, expense, food)

    response = await _correct(client, ame, group, entry, amount="90.00")

    assert response.status_code == 200, response.text
    after = {t["id"]: t for t in await _transactions_on(client, ame, bank)}
    # The same Transactions with the new amounts: nothing was created anew.
    assert after.keys() == before.keys()
    assert {t["amount"] for t in after.values() if t["type"] != "opening_balance"} == {
        "30.00"
    }
    assert _mine(after[expense["id"]]) == mine


async def test_a_correction_that_leaves_one_of_my_lines_as_it_was_does_not_touch_it(
    client: AsyncClient,
) -> None:
    ame, _marco, group, entry, bank = await _ame_paid(client, "inplace-untouched")
    before = {t["id"]: t for t in await _transactions_on(client, ame, bank)}

    # Only Marco's and Chiara's Shares change: my own Expense is as it was.
    response = await _correct(
        client,
        ame,
        group,
        entry,
        shares={"Ame": "20.00", "Marco": "30.00", "Chiara": "10.00"},
    )

    assert response.status_code == 200, response.text
    after = {t["id"]: t for t in await _transactions_on(client, ame, bank)}
    assert after.keys() == before.keys()
    (expense,) = [t for t in after.values() if t["type"] == "expense"]
    assert expense == before[expense["id"]]
    assert sorted(t["amount"] for t in after.values() if t["type"] == "transfer") == [
        "10.00",
        "30.00",
    ]


async def test_a_corrected_description_reaches_my_transactions_unless_i_wrote_my_own(
    client: AsyncClient,
) -> None:
    ame, _marco, group, entry, bank = await _ame_paid(client, "inplace-description")
    (expense,) = [
        t for t in await _transactions_on(client, ame, bank) if t["type"] == "expense"
    ]
    renamed = await client.patch(
        f"/transactions/{expense['id']}",
        json={"description": "My part of the dinner"},
        headers=ame,
    )
    assert renamed.status_code == 200, renamed.text

    response = await _correct(client, ame, group, entry, description="Dinner at the port")

    assert response.status_code == 200, response.text
    assert _ledger(await _transactions_on(client, ame, bank)) == [
        ("expense", "20.00", "2026-12-01", "My part of the dinner"),
        ("transfer", "20.00", "2026-12-01", "Dinner at the port"),
        ("transfer", "20.00", "2026-12-01", "Dinner at the port"),
    ]


async def test_approving_a_replacement_keeps_what_i_set_on_the_transaction_it_replaces(
    client: AsyncClient,
) -> None:
    ame, marco, group, entry, _bank = await _ame_paid(client, "inplace-replace")
    await _marco_approves(client, marco)
    marcos_group = await _read_group(client, marco, group["id"])
    ames_wallet = _member(marcos_group, "Ame")["wallet_id"]
    food = await _category(client, marco, "In place replace food")
    (before,) = await _transactions_on(client, marco, ames_wallet)
    mine = await _make_it_mine(client, marco, before, food)

    corrected = await _correct(client, ame, group, entry, amount="90.00")
    assert corrected.status_code == 200, corrected.text
    response = await _approve_bundle(client, marco, await _drafts(client, marco))

    assert response.status_code == 201, response.text
    (after,) = await _transactions_on(client, marco, ames_wallet)
    assert (after["id"], after["amount"]) == (before["id"], "30.00")
    assert _mine(after) == mine
    assert [t["id"] for t in response.json()] == [before["id"]]


async def test_a_payer_approving_a_replacement_keeps_the_wallet_they_paid_with(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "correct-inplace-payer")
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")
    entered = await _enter(
        client,
        ame,
        group,
        amount="60.00",
        payer="Marco",
        members=["Ame", "Marco", "Chiara"],
        wallet_id=None,
    )
    assert entered.status_code == 201, entered.text
    (entry,) = entered.json()["shared_expenses"]
    approved = await _approve_bundle(
        client, marco, await _drafts(client, marco), wallet_id=bank
    )
    assert approved.status_code == 201, approved.text
    before = sorted(t["id"] for t in approved.json())

    corrected = await _correct(client, ame, group, entry, amount="90.00")
    assert corrected.status_code == 200, corrected.text
    # No Wallet is sent: the one Marco paid with is kept.
    response = await _approve_bundle(client, marco, await _drafts(client, marco))

    assert response.status_code == 201, response.text
    assert sorted(t["id"] for t in response.json()) == before
    assert _ledger(await _transactions_on(client, marco, bank)) == [
        ("expense", "30.00", "2026-12-01", "Dinner"),
        ("transfer", "30.00", "2026-12-01", "Dinner"),
        ("transfer", "30.00", "2026-12-01", "Dinner"),
    ]
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("210.00")

# --- A deleted Shared Expense holds nobody in the Group --------------------------


async def test_a_member_named_only_in_deleted_shared_expenses_can_be_removed(
    client: AsyncClient,
) -> None:
    ame, marco, group, dinner, _bank = await _ame_paid(client, "remove-deleted")
    # Chiara, whom nobody claims, paid a taxi for Ame and Marco.
    entered = await _enter(
        client,
        ame,
        group,
        amount="30.00",
        payer="Chiara",
        members=["Ame", "Marco"],
        wallet_id=None,
    )
    assert entered.status_code == 201, entered.text
    taxi = next(e for e in entered.json()["shared_expenses"] if e["id"] != dinner["id"])

    async def _marco_approves_every_bundle() -> int:
        drafts = await _drafts(client, marco)
        keys = sorted({draft["bundle_key"] for draft in drafts})
        for key in keys:
            bundle = [draft for draft in drafts if draft["bundle_key"] == key]
            response = await _approve_bundle(client, marco, bundle)
            assert response.status_code == 201, response.text
        return len(keys)

    assert await _marco_approves_every_bundle() == 2
    url = f"/groups/{group['id']}/members/{_member(group, 'Chiara')['id']}"
    assert (await client.delete(url, headers=ame)).status_code == 422

    assert (await _delete(client, ame, group, dinner)).status_code == 204
    assert (await _delete(client, ame, group, taxi)).status_code == 204
    removed = await client.delete(url, headers=ame)

    assert removed.status_code == 204, removed.text
    for auth in (ame, marco):
        page = await _read_group(client, auth, group["id"])
        assert [member["name"] for member in page["members"]] == ["Ame", "Marco"]
        assert page["shared_expenses"] == []
        assert [
            (row["member_id"], row["other_member_id"], row["amount"])
            for row in page["tally"]
        ] == [(_member(group, "Ame")["id"], _member(group, "Marco")["id"], "0.00")]
    # The removals Marco had not Approved yet are still his to Approve.
    waiting = await _drafts(client, marco)
    assert {draft["purpose"] for draft in waiting} == {"removal"}
    assert await _marco_approves_every_bundle() == 2
    assert await _drafts(client, marco) == []
    marcos_group = await _read_group(client, marco, group["id"])
    assert (
        await _transactions_on(client, marco, _member(marcos_group, "Ame")["wallet_id"])
        == []
    )


# --- A Restore: what was to change or go is no longer there ---------------------


async def test_a_restore_drops_the_replacements_and_removals_proposed_to_me_and_keeps_what_is_new(
    client: AsyncClient,
) -> None:
    ame, marco, group, dinner, bank = await _ame_paid(client, "restore")
    await _marco_approves(client, marco)
    coffee = await _enter(
        client, ame, group, amount="10.00", members=["Ame", "Marco"], wallet_id=bank,
        description="Coffee",
    )
    assert coffee.status_code == 201, coffee.text
    coffee = next(e for e in coffee.json()["shared_expenses"] if e["description"] == "Coffee")
    await _marco_approves(client, marco)
    taxi = await _enter(
        client, ame, group, amount="30.00", members=["Ame", "Marco"], wallet_id=bank,
        description="Taxi",
    )
    assert taxi.status_code == 201, taxi.text
    # Marco Approved the dinner and the coffee; the taxi still waits. Then
    # the dinner is corrected and the coffee deleted.
    assert (await _correct(client, ame, group, dinner, amount="90.00")).status_code == 200
    assert (await _delete(client, ame, group, coffee)).status_code == 204
    assert sorted(
        (draft["description"], draft["purpose"]) for draft in await _drafts(client, marco)
    ) == [("Coffee", "removal"), ("Dinner", "replacement"), ("Taxi", "new")]
    marcos_group = await _read_group(client, marco, group["id"])
    owed = (await _balances(client, marco))["Ame"]
    assert owed == Decimal("-25.00")

    await _backup_and_restore(client, marco)

    # The restored Transactions remember no Shared Expense: nothing is left
    # for a replacement to replace or a removal to remove. What is new stays.
    (kept,) = await _drafts(client, marco)
    assert (kept["description"], kept["purpose"], kept["amount"]) == ("Taxi", "new", "15.00")
    restored_group = await _read_group(client, marco, group["id"])
    ames_wallet = _member(restored_group, "Ame")["wallet_id"]
    assert kept["wallet_id"] == ames_wallet != _member(marcos_group, "Ame")["wallet_id"]
    assert (await _balances(client, marco))["Ame"] == owed
    approved = await _approve_bundle(client, marco, [kept])
    assert approved.status_code == 201, approved.text
    # Counted once each: the dinner and the coffee he had, and the taxi.
    assert (await _balances(client, marco))["Ame"] == Decimal("-40.00")
    assert await _drafts(client, marco) == []

