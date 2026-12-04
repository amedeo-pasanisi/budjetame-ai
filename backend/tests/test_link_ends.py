"""Every way a Contact link ends, through the HTTP seam (issue #160,
ADR-0040): deleting a linked Contact Wallet, deleting the Account, and a
Restore. Each drops the pending mirrored Drafts between the two Accounts in
both directions, leaves Approved Transactions and the other side's Contact
Wallet alone, signals the other Account — and the two can link again with
a new invitation, mirroring from that moment. Cutting by hand is in
test_contact_links.py and test_mirrors.py.

Every test registers its own Accounts under emails prefixed `ends-`: the
database is shared for the whole session.
"""

from decimal import Decimal
from io import BytesIO

from httpx import AsyncClient
from openpyxl import load_workbook

from account_helpers import (
    Person,
    accept,
    create_wallet,
    invite,
    link,
    register_person,
    transactions_on,
    wallet,
    wallets,
)
from conftest import RecordingNotifier

BACKUP_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _person(client: AsyncClient, name: str) -> Person:
    return await register_person(client, name, prefix="ends")


async def _bank(client: AsyncClient, who: Person, name: str = "Bank") -> int:
    response = await client.post(
        "/wallets",
        json={"name": name, "type": "checking", "opening_balance": "500.00"},
        headers=who.auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _transfer(
    client: AsyncClient, who: Person, source: int, destination: int, amount: str
) -> dict:
    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": amount,
            "date": "2026-12-03",
            "source_wallet_id": source,
            "destination_wallet_id": destination,
        },
        headers=who.auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _drafts(client: AsyncClient, who: Person) -> list[dict]:
    response = await client.get("/draft-transactions", headers=who.auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _approve_into(
    client: AsyncClient, who: Person, draft: dict, own_wallet: int
) -> None:
    """Approve a mirrored Transfer, picking my own Wallet for the open leg."""
    field = draft["own_wallet_field"]
    patched = await client.patch(
        f"/draft-transactions/{draft['id']}", json={field: own_wallet}, headers=who.auth
    )
    assert patched.status_code == 200, patched.text
    approved = await client.post(
        f"/draft-transactions/{draft['id']}/approve", headers=who.auth
    )
    assert approved.status_code == 201, approved.text


async def _approved_and_pending_both_ways(
    client: AsyncClient, ame: Person, marco: Person, to_marco: int, to_ame: int
) -> tuple[int, int]:
    """One Approved pair (Ame lent Marco 20), then one pending Draft each
    way: Ame lent 5 more, Marco gave 2 back. Ame's and Marco's Banks."""
    bank = await _bank(client, ame)
    marcos_bank = await _bank(client, marco, "Marco Bank")
    await _transfer(client, ame, bank, to_marco, "20.00")
    (draft,) = await _drafts(client, marco)
    await _approve_into(client, marco, draft, marcos_bank)
    await _transfer(client, ame, bank, to_marco, "5.00")
    await _transfer(client, marco, marcos_bank, to_ame, "2.00")
    assert len(await _drafts(client, marco)) == 1
    assert len(await _drafts(client, ame)) == 1
    return bank, marcos_bank


async def _relink_and_mirror(
    client: AsyncClient,
    inviter: Person,
    invitee: Person,
    inviter_wallet: int,
    invitee_wallet: int,
    inviter_bank: int,
) -> None:
    """A new invitation ties the two Contact Wallets again; what the inviter
    records from now on is mirrored, nothing from before is."""
    token = await invite(client, inviter, inviter_wallet)
    relinked = await accept(client, invitee, token, wallet_id=invitee_wallet)
    assert relinked["linked"] is True
    assert await _drafts(client, invitee) == []

    await _transfer(client, inviter, inviter_bank, inviter_wallet, "7.00")

    (proposed,) = await _drafts(client, invitee)
    assert proposed["amount"] == "7.00"


# -- Deleting a linked Contact Wallet ------------------------------------------


async def test_deleting_a_linked_frozen_contact_wallet_cuts_the_link_and_drops_my_pending_drafts(
    client: AsyncClient,
) -> None:
    """A deletable Wallet has no Transaction, so deleting it cuts the link
    rather than being refused: nothing of mine is lost (CONTEXT.md)."""
    ame = await _person(client, "wallet-ame")
    marco = await _person(client, "wallet-marco")
    to_marco, to_ame = await link(client, ame, marco)
    marcos_bank = await _bank(client, marco, "Marco Bank")
    marcos = await _transfer(client, marco, marcos_bank, to_ame["id"], "9.00")
    assert len(await _drafts(client, ame)) == 1
    assert (await client.post(f"/wallets/{to_marco['id']}/freeze", headers=ame.auth)).status_code == 200

    deleted = await client.delete(f"/wallets/{to_marco['id']}", headers=ame.auth)

    assert deleted.status_code == 200, deleted.text
    assert await _drafts(client, ame) == []
    # Marco keeps his Contact Wallet and his Transaction; nothing says
    # "pending" on it any more.
    theirs = await wallet(client, marco, to_ame["id"])
    assert (theirs["linked"], theirs["balance"]) == (False, "9.00")
    (kept,) = await transactions_on(client, marco, to_ame["id"])
    assert kept["id"] == marcos["id"]
    assert kept["mirror_state"] is None


async def test_undoing_the_delete_brings_the_wallet_back_unlinked_and_a_new_invitation_links_it_again(
    client: AsyncClient,
) -> None:
    ame = await _person(client, "undo-ame")
    marco = await _person(client, "undo-marco")
    to_marco, to_ame = await link(client, ame, marco)
    await client.post(f"/wallets/{to_marco['id']}/freeze", headers=ame.auth)
    deleted = await client.delete(f"/wallets/{to_marco['id']}", headers=ame.auth)
    assert deleted.status_code == 200, deleted.text

    undone = await client.post("/wallets/undo", json=deleted.json(), headers=ame.auth)

    assert undone.status_code == 201, undone.text
    assert (undone.json()["frozen"], undone.json()["linked"]) == (True, False)
    assert (await wallet(client, marco, to_ame["id"]))["linked"] is False
    unfrozen = await client.post(f"/wallets/{to_marco['id']}/unfreeze", headers=ame.auth)
    assert unfrozen.status_code == 200, unfrozen.text
    await _relink_and_mirror(
        client, ame, marco, to_marco["id"], to_ame["id"], await _bank(client, ame)
    )


# -- Deleting the Account --------------------------------------------------------


async def test_deleting_an_account_drops_the_pending_drafts_both_ways_and_leaves_the_other_its_ledger(
    client: AsyncClient,
) -> None:
    ame = await _person(client, "account-ame")
    marco = await _person(client, "account-marco")
    to_marco, to_ame = await link(client, ame, marco)
    _, marcos_bank = await _approved_and_pending_both_ways(
        client, ame, marco, to_marco["id"], to_ame["id"]
    )

    assert (await client.delete("/auth/me", headers=ame.auth)).status_code == 204

    assert await _drafts(client, marco) == []
    theirs = await wallet(client, marco, to_ame["id"])
    assert theirs["linked"] is False
    # Marco's Approved half (-20) and his own repayment (+2) stay.
    assert Decimal(theirs["balance"]) == Decimal("-18.00")
    kept = await transactions_on(client, marco, to_ame["id"])
    assert sorted(row["amount"] for row in kept) == ["2.00", "20.00"]
    assert {row["mirror_state"] for row in kept} == {None}
    # Recording on it now reaches nobody.
    await _transfer(client, marco, marcos_bank, to_ame["id"], "1.00")
    assert await _drafts(client, marco) == []


# -- Backup and Restore -----------------------------------------------------------


async def _backup(client: AsyncClient, who: Person) -> bytes:
    response = await client.get("/backup/export", headers=who.auth)
    assert response.status_code == 200, response.text
    return response.content


async def _restore(client: AsyncClient, who: Person, content: bytes):
    return await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", content, BACKUP_MEDIA_TYPE)},
        headers=who.auth,
    )


def _every_cell(content: bytes) -> set[str]:
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    try:
        return {
            str(cell)
            for sheet in workbook.worksheets
            for row in sheet.iter_rows(values_only=True)
            for cell in row
            if cell is not None
        }
    finally:
        workbook.close()


async def test_a_backup_carries_no_contact_link(client: AsyncClient) -> None:
    """Only the Contact Wallet travels — not the link, not the name the
    other person typed, not whether it was linked."""
    ame = await _person(client, "backup-ame")
    marco = await _person(client, "backup-marco")
    _, to_ame = await link(client, ame, marco, inviter_name="Ame Typed-Name")
    assert to_ame["linked_name"] == "Ame Typed-Name"
    renamed = await client.patch(
        f"/wallets/{to_ame['id']}", json={"name": "My Ame"}, headers=marco.auth
    )
    assert renamed.status_code == 200, renamed.text

    cells = _every_cell(await _backup(client, marco))

    assert "My Ame" in cells
    assert "Ame Typed-Name" not in cells
    assert not {cell for cell in cells if "link" in cell.lower()}


async def test_a_restore_cuts_every_link_and_drops_the_pending_drafts_both_ways(
    client: AsyncClient,
) -> None:
    ame = await _person(client, "restore-ame")
    marco = await _person(client, "restore-marco")
    bea = await _person(client, "restore-bea")
    to_marco, to_ame = await link(client, ame, marco)
    beas_side, _ = await link(client, bea, ame, inviter_name="Bea", invitee_name="Ame")
    backup = await _backup(client, ame)
    await _approved_and_pending_both_ways(client, ame, marco, to_marco["id"], to_ame["id"])

    restored = await _restore(client, ame, backup)

    assert restored.status_code == 200, restored.text
    assert await _drafts(client, ame) == []
    assert await _drafts(client, marco) == []
    assert not any(w["linked"] for w in await wallets(client, ame))
    assert (await wallet(client, marco, to_ame["id"]))["linked"] is False
    assert (await wallet(client, bea, beas_side["id"]))["linked"] is False
    # Marco keeps his Approved half and his repayment, with no state shown.
    kept = await transactions_on(client, marco, to_ame["id"])
    assert sorted(row["amount"] for row in kept) == ["2.00", "20.00"]
    assert {row["mirror_state"] for row in kept} == {None}


async def test_after_a_restore_a_new_invitation_links_the_restored_wallet_again(
    client: AsyncClient,
) -> None:
    ame = await _person(client, "relink-ame")
    marco = await _person(client, "relink-marco")
    await _bank(client, ame)
    await link(client, ame, marco)
    (marcos_side,) = [w for w in await wallets(client, marco) if w["name"] == "Ame"]
    assert marcos_side["linked"] is True
    backup = await _backup(client, ame)

    assert (await _restore(client, ame, backup)).status_code == 200

    by_name = {w["name"]: w for w in await wallets(client, ame)}
    restored_marco = by_name["Marco"]
    assert restored_marco["linked"] is False
    await _relink_and_mirror(
        client, ame, marco, restored_marco["id"], marcos_side["id"], by_name["Bank"]["id"]
    )


async def test_a_refused_restore_keeps_the_link(client: AsyncClient) -> None:
    ame = await _person(client, "refused-ame")
    marco = await _person(client, "refused-marco")
    to_marco, _ = await link(client, ame, marco)

    refused = await _restore(client, ame, b"not an xlsx file")

    assert refused.status_code == 422
    assert (await wallet(client, ame, to_marco["id"]))["linked"] is True


# -- The live signal (issue #159) --------------------------------------------------
# Each end tells the Accounts on the other side of the links it cut, read
# before the write; a refused or link-less write tells nobody.


async def test_deleting_a_linked_wallet_signals_the_other_account(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame = await _person(client, "signal-wallet-ame")
    marco = await _person(client, "signal-wallet-marco")
    to_marco, _ = await link(client, ame, marco)
    stranger = await create_wallet(client, ame, "Stranger")
    notifier.take()

    # Active: refused, nobody told.
    refused = await client.delete(f"/wallets/{to_marco['id']}", headers=ame.auth)
    assert refused.status_code == 422
    assert notifier.take() == []

    await client.post(f"/wallets/{to_marco['id']}/freeze", headers=ame.auth)
    deleted = await client.delete(f"/wallets/{to_marco['id']}", headers=ame.auth)
    assert deleted.status_code == 200, deleted.text
    assert notifier.take() == [{marco.id}]

    await client.post(f"/wallets/{stranger['id']}/freeze", headers=ame.auth)
    notifier.take()
    assert (await client.delete(f"/wallets/{stranger['id']}", headers=ame.auth)).status_code == 200
    assert notifier.take() == []


async def test_deleting_an_account_signals_everyone_it_was_linked_to(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame = await _person(client, "signal-account-ame")
    marco = await _person(client, "signal-account-marco")
    bea = await _person(client, "signal-account-bea")
    loner = await _person(client, "signal-account-loner")
    await link(client, ame, marco)
    await link(client, bea, ame, inviter_name="Bea", invitee_name="Ame")
    notifier.take()

    assert (await client.delete("/auth/me", headers=ame.auth)).status_code == 204
    assert notifier.take() == [{marco.id, bea.id}]

    assert (await client.delete("/auth/me", headers=loner.auth)).status_code == 204
    assert notifier.take() == []


async def test_a_restore_signals_everyone_it_cut_and_a_refused_one_nobody(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame = await _person(client, "signal-restore-ame")
    marco = await _person(client, "signal-restore-marco")
    bea = await _person(client, "signal-restore-bea")
    await link(client, ame, marco)
    await link(client, bea, ame, inviter_name="Bea", invitee_name="Ame")
    backup = await _backup(client, ame)
    notifier.take()

    assert (await _restore(client, ame, b"not an xlsx file")).status_code == 422
    assert notifier.take() == []

    assert (await _restore(client, ame, backup)).status_code == 200
    assert notifier.take() == [{marco.id, bea.id}]

    # Nothing left to cut: a second Restore tells nobody.
    assert (await _restore(client, ame, backup)).status_code == 200
    assert notifier.take() == []
