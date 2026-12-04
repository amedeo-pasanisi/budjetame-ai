"""Mirroring a Shared Expense through the HTTP seam (issue #157, ADR-0040).

A Transfer the Shared Expense form wrote to a linked Contact Wallet is a
Share: it arrives at the other person as what it is for them — an Expense
of their Share on their Contact Wallet for me, with the Description, the
Category theirs to choose. A Transfer typed by hand still arrives as a
Transfer with its date and amount only.

Every test registers its own Accounts, all signed in on the same client,
under emails prefixed `share-mirror-`: the database is shared for the
whole session.
"""

from decimal import Decimal
from functools import partial

from httpx import AsyncClient

from account_helpers import (
    Auth,
    create_category,
    create_wallet,
    link,
    register,
    register_person,
    transactions_on,
)
from conftest import RecordingNotifier

_register = partial(register, prefix="share-mirror")


async def _bank(client: AsyncClient, auth: Auth) -> int:
    response = await client.post(
        "/wallets",
        json={"name": "Bank", "type": "checking", "opening_balance": "500.00"},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _drafts(client: AsyncClient, auth: Auth) -> list[dict]:
    response = await client.get("/draft-transactions", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _balance(client: AsyncClient, auth: Auth, wallet_id: int) -> Decimal:
    response = await client.get("/wallets", headers=auth)
    assert response.status_code == 200, response.text
    return Decimal(next(w for w in response.json() if w["id"] == wallet_id)["balance"])


async def _share(client: AsyncClient, auth: Auth, **payload: object) -> list[dict]:
    response = await client.post(
        "/shared-expenses",
        json={"date": "2026-12-03", **payload},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["transactions"]


async def _dinner_for_three(
    client: AsyncClient, topic: str
) -> tuple[Auth, Auth, Auth, int, dict, dict, dict, dict]:
    """Ame, Chicca and Marco, Ame linked with each: Ame's Bank, then Ame's
    Contact Wallets "Chicca" and "Marco", Chicca's "Ame" and Marco's "Ame"."""
    ame = await _register(client, f"{topic}-ame")
    chicca = await _register(client, f"{topic}-chicca")
    marco = await _register(client, f"{topic}-marco")
    to_chicca, chicca_for_ame = await link(client, ame, chicca, invitee_name="Chicca")
    to_marco, marco_for_ame = await link(client, ame, marco, invitee_name="Marco")
    bank = await _bank(client, ame)
    return ame, chicca, marco, bank, to_chicca, to_marco, chicca_for_ame, marco_for_ame


async def test_each_linked_share_reaches_its_person_as_a_draft_expense_on_their_contact_wallet(
    client: AsyncClient,
) -> None:
    ame, chicca, marco, bank, to_chicca, to_marco, chicca_for_ame, marco_for_ame = (
        await _dinner_for_three(client, "dinner")
    )
    category = await create_category(client, ame, "Share mirror dinners")

    await _share(
        client,
        ame,
        amount="60.00",
        description="Dinner at Gino's",
        wallet_id=bank,
        category_id=category["id"],
        contact_wallet_ids=[to_chicca["id"], to_marco["id"]],
    )

    for person, for_ame in ((chicca, chicca_for_ame), (marco, marco_for_ame)):
        (draft,) = await _drafts(client, person)
        # What it is for them: their Share, spent on their Contact Wallet
        # for me, on the day, with what it was for.
        assert (draft["type"], draft["amount"], draft["date"]) == (
            "expense",
            "20.00",
            "2026-12-03",
        )
        assert draft["wallet_id"] == for_ame["id"]
        assert draft["description"] == "Dinner at Gino's"
        # The Category is theirs to choose; there is no Wallet of theirs to pick.
        assert draft["category_id"] is None
        assert draft["own_wallet_field"] is None
        assert (draft["source_wallet_id"], draft["destination_wallet_id"]) == (None, None)
        assert (draft["origin"], draft["purpose"], draft["entered_by"]) == (
            "mirror",
            "new",
            "Ame",
        )
        # Nothing about the other people or the total: one Draft of 20.
        assert "60.00" not in draft.values()
        assert all("Chicca" not in str(v) and "Marco" not in str(v) for v in draft.values())
        assert await transactions_on(client, person, for_ame["id"]) == []
    # Nothing comes back to me.
    assert await _drafts(client, ame) == []


async def test_a_ticked_contact_wallet_with_no_contact_link_gets_nothing_and_save_succeeds(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "unlinked-ame")
    marco = await _register(client, "unlinked-marco")
    to_marco, marco_for_ame = await link(client, ame, marco)
    to_nonna = await create_wallet(client, ame, "Nonna")
    bank = await _bank(client, ame)

    written = await _share(
        client,
        ame,
        amount="30.00",
        description="Pizza",
        wallet_id=bank,
        contact_wallet_ids=[to_nonna["id"], to_marco["id"]],
        include_me=False,
    )

    assert [t["amount"] for t in written] == ["15.00", "15.00"]
    (draft,) = await _drafts(client, marco)
    assert (draft["type"], draft["amount"], draft["wallet_id"]) == (
        "expense",
        "15.00",
        marco_for_ame["id"],
    )
    # The Transfer to Nonna is mine alone, with no other side to show.
    nonna_line, marco_line = written
    assert nonna_line["mirror_state"] is None
    assert marco_line["mirror_state"] == "pending"


async def test_a_transfer_typed_by_hand_still_arrives_as_a_transfer_with_date_and_amount_only(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "by-hand-ame")
    marco = await _register(client, "by-hand-marco")
    to_marco, marco_for_ame = await link(client, ame, marco)
    bank = await _bank(client, ame)

    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "20.00",
            "date": "2026-12-03",
            "source_wallet_id": bank,
            "destination_wallet_id": to_marco["id"],
            "description": "Dinner at Gino's",
        },
        headers=ame,
    )
    assert response.status_code == 201, response.text

    (draft,) = await _drafts(client, marco)
    assert (draft["type"], draft["amount"], draft["date"], draft["description"]) == (
        "transfer",
        "20.00",
        "2026-12-03",
        None,
    )
    assert draft["source_wallet_id"] == marco_for_ame["id"]
    assert draft["own_wallet_field"] == "destination_wallet_id"


async def test_after_approve_their_contact_wallet_balance_is_the_negative_of_mine(
    client: AsyncClient,
) -> None:
    ame, chicca, marco, bank, to_chicca, to_marco, chicca_for_ame, marco_for_ame = (
        await _dinner_for_three(client, "approve")
    )
    await _share(
        client,
        ame,
        amount="60.00",
        description="Dinner at Gino's",
        wallet_id=bank,
        contact_wallet_ids=[to_chicca["id"], to_marco["id"]],
        my_share="25.00",
        contact_shares=["15.00", "20.00"],
    )
    groceries = await create_category(client, chicca, "Share mirror eating out")

    # Chicca chooses her Category in the form; Marco approves in one tap.
    (chicca_draft,) = await _drafts(client, chicca)
    approved = await client.post(
        f"/draft-transactions/{chicca_draft['id']}/approve",
        json={
            "type": "expense",
            "amount": "15.00",
            "date": "2026-12-03",
            "wallet_id": chicca_for_ame["id"],
            "category_id": groceries["id"],
            "description": "Dinner with Ame",
        },
        headers=chicca,
    )
    assert approved.status_code == 201, approved.text
    assert approved.json()["category_id"] == groceries["id"]
    assert approved.json()["description"] == "Dinner with Ame"
    (marco_draft,) = await _drafts(client, marco)
    approved = await client.post(
        f"/draft-transactions/{marco_draft['id']}/approve", headers=marco
    )
    assert approved.status_code == 201, approved.text
    assert approved.json()["description"] == "Dinner at Gino's"

    assert await _balance(client, ame, to_chicca["id"]) == Decimal("15.00")
    assert await _balance(client, chicca, chicca_for_ame["id"]) == Decimal("-15.00")
    assert await _balance(client, ame, to_marco["id"]) == Decimal("20.00")
    assert await _balance(client, marco, marco_for_ame["id"]) == Decimal("-20.00")
    # My side of each now reads Approved; the Approved halves are never
    # mirrored back.
    for contact in (to_chicca, to_marco):
        (line,) = await transactions_on(client, ame, contact["id"])
        assert line["mirror_state"] == "approved"
    assert await _drafts(client, ame) == []


async def test_a_share_keeps_its_amount_date_and_contact_wallet_only_the_category_is_theirs(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "fixed-ame")
    marco = await _register(client, "fixed-marco")
    to_marco, marco_for_ame = await link(client, ame, marco)
    bank = await _bank(client, ame)
    marco_bank = await _bank(client, marco)
    await _share(
        client,
        ame,
        amount="40.00",
        description="Tickets",
        wallet_id=bank,
        contact_wallet_ids=[to_marco["id"]],
    )
    (draft,) = await _drafts(client, marco)
    as_sent = {
        "type": "expense",
        "amount": "20.00",
        "date": "2026-12-03",
        "wallet_id": marco_for_ame["id"],
    }

    for change in (
        {"wallet_id": marco_bank},
        {"amount": "10.00"},
        {"type": "transfer", "wallet_id": None, "source_wallet_id": marco_bank,
         "destination_wallet_id": marco_for_ame["id"]},
    ):
        refused = await client.post(
            f"/draft-transactions/{draft['id']}/approve",
            json={**as_sent, **change},
            headers=marco,
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "draft.fixed_by_mirror"
    assert len(await _drafts(client, marco)) == 1


async def test_a_contact_wallet_that_paid_reaches_them_as_a_transfer_with_the_description(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "they-paid-ame")
    marco = await _register(client, "they-paid-marco")
    to_marco, marco_for_ame = await link(client, ame, marco)

    await _share(
        client,
        ame,
        amount="12.00",
        description="Cinema",
        paid_by_wallet_id=to_marco["id"],
        contact_wallet_ids=[],
    )

    (draft,) = await _drafts(client, marco)
    # Marco paid for me: a Transfer from the Wallet he paid with to his
    # Contact Wallet for me.
    assert (draft["type"], draft["amount"], draft["description"]) == (
        "transfer",
        "12.00",
        "Cinema",
    )
    assert draft["destination_wallet_id"] == marco_for_ame["id"]
    assert draft["own_wallet_field"] == "source_wallet_id"


async def test_saving_a_shared_expense_signals_exactly_the_linked_people_it_was_for(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame = await register_person(client, "ame", prefix="share-mirror")
    chicca = await register_person(client, "chicca", prefix="share-mirror")
    marco = await register_person(client, "marco", prefix="share-mirror")
    to_chicca, _ = await link(client, ame, chicca, invitee_name="Chicca")
    to_marco, _ = await link(client, ame, marco, invitee_name="Marco")
    to_nonna = await create_wallet(client, ame, "Nonna")
    bank = await _bank(client, ame.auth)
    notifier.take()

    await _share(
        client,
        ame.auth,
        amount="60.00",
        wallet_id=bank,
        contact_wallet_ids=[to_chicca["id"], to_marco["id"], to_nonna["id"]],
    )
    assert notifier.take() == [{chicca.id, marco.id}]

    # Only an unlinked Contact Wallet: nobody else to tell.
    await _share(
        client, ame.auth, amount="10.00", wallet_id=bank, contact_wallet_ids=[to_nonna["id"]]
    )
    assert notifier.take() == []

    # A refused Save tells nobody.
    refused = await client.post(
        "/shared-expenses",
        json={
            "date": "2026-12-03",
            "amount": "10.00",
            "contact_wallet_ids": [to_marco["id"]],
        },
        headers=ame.auth,
    )
    assert refused.status_code == 422
    assert notifier.take() == []
