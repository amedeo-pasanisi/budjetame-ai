"""Leaving a Group, and the end of a Group, through the HTTP seam (issue
#145, ADR-0037).

An Account leaves by releasing its claim: the Member stays in the Group as
a name, with its Shares and payments; the Account keeps its Wallets and
Transactions and loses only the pending Drafts that came from that Group.
Deleting an Account releases its claims the same way. Nobody deletes a
Group: it is removed when no Account claims any of its Members.

Each test registers its own Accounts (emails `shared-leave-…`): the
database is shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

from test_group_tally import _sides
from test_shared_expense_bundles import _enter
from test_shared_expenses import (
    Auth,
    _balances,
    _drafts,
    _join,
    _member,
    _read_group,
    _register,
    _shares,
    _transactions_on,
    _trio,
    _wallet,
)


async def _leave(client: AsyncClient, auth: Auth, group_id: int):
    return await client.post(f"/groups/{group_id}/leave", headers=auth)


async def _group_names(client: AsyncClient, auth: Auth) -> list[str]:
    response = await client.get("/groups", headers=auth)
    assert response.status_code == 200, response.text
    return [group["name"] for group in response.json()]


async def _dinner(client: AsyncClient, ame: Auth, group: dict, **overrides) -> dict:
    """Ame's €60 dinner for the three of them, paid from her Bank."""
    bank = await _wallet(client, ame, overrides.pop("bank", "Bank"), opening="500.00")
    response = await _enter(
        client,
        ame,
        group,
        amount="60.00",
        payer="Ame",
        members=["Ame", "Marco", "Chiara"],
        wallet_id=bank,
        **overrides,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_after_leaving_the_group_is_gone_for_the_account_and_refused_like_a_foreign_one(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-gone")
    assert await _group_names(client, marco) == ["Sardinia"]

    left = await _leave(client, marco, group["id"])

    assert left.status_code == 204, left.text
    assert await _group_names(client, marco) == []
    for response in (
        await client.get(f"/groups/{group['id']}", headers=marco),
        await client.post(
            f"/groups/{group['id']}/members", json={"name": "Dora"}, headers=marco
        ),
        await _enter(client, marco, group, amount="9.00", payer="Ame", members=["Ame"]),
        await _leave(client, marco, group["id"]),
    ):
        assert response.status_code == 403
        assert response.json() == {"detail": "Group not found"}
    # Nothing changed for who stays.
    assert await _group_names(client, ame) == ["Sardinia"]


async def test_an_account_outside_the_group_cannot_leave_it(client: AsyncClient) -> None:
    _ame, _marco, group = await _trio(client, "leave-outside")
    outsider = await _register(client, "leave-outside-zed")

    refused = await _leave(client, outsider, group["id"])
    missing = await _leave(client, outsider, 999_999_999)

    assert (refused.status_code, missing.status_code) == (403, 403)
    assert refused.json() == missing.json() == {"detail": "Group not found"}


async def test_leaving_keeps_the_member_with_its_shares_and_payments_now_unclaimed(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-member")
    await _dinner(client, ame, group)
    taxi = await _enter(
        client, ame, group, amount="30.00", payer="Marco", members=["Ame", "Marco"],
        description="Taxi",
    )
    assert taxi.status_code == 201, taxi.text

    assert (await _leave(client, marco, group["id"])).status_code == 204

    page = await _read_group(client, ame, group["id"])
    member = _member(page, "Marco")
    assert (member["claimed"], member["is_me"], member["position"]) == (False, False, 1)
    # Ame's own Contact Wallet for him is still the same one.
    assert member["wallet_id"] == _member(group, "Marco")["wallet_id"]
    by_description = {entry["description"]: entry for entry in page["shared_expenses"]}
    assert _shares(page, by_description["Dinner"]) == {
        "Ame": "20.00",
        "Marco": "20.00",
        "Chiara": "20.00",
    }
    assert by_description["Taxi"]["payer_member_id"] == member["id"]
    assert _shares(page, by_description["Taxi"]) == {"Ame": "15.00", "Marco": "15.00"}
    # His side is nobody's any more: the Group says no word about a ledger.
    assert _sides(page, by_description["Dinner"])["Marco"] == "unclaimed"
    # A Member with history is still never removed, claimed or not.
    removed = await client.delete(
        f"/groups/{group['id']}/members/{member['id']}", headers=ame
    )
    assert removed.status_code == 422


async def test_leaving_keeps_the_accounts_wallets_and_transactions(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-ledger")
    await _dinner(client, ame, group)
    (draft,) = await _drafts(client, marco)
    approved = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
    assert approved.status_code == 201, approved.text
    marcos_group = await _read_group(client, marco, group["id"])
    ames_wallet = _member(marcos_group, "Ame")["wallet_id"]
    before = await _balances(client, marco)
    assert before == {"Ame": Decimal("-20.00"), "Chiara": Decimal("0.00")}

    assert (await _leave(client, marco, group["id"])).status_code == 204

    assert await _balances(client, marco) == before
    (transaction,) = await _transactions_on(client, marco, ames_wallet)
    assert (transaction["type"], transaction["amount"], transaction["description"]) == (
        "expense",
        "20.00",
        "Dinner",
    )
    # The Wallets no longer speak of a Group he is not in.
    wallets = (await client.get("/wallets", headers=marco)).json()
    assert [wallet["groups"] for wallet in wallets] == [[], []]
    # And who stays keeps their own side as it was.
    assert (await _balances(client, ame))["Marco"] == Decimal("20.00")


async def test_leaving_removes_the_pending_drafts_that_came_from_that_group_only(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-drafts")
    await _dinner(client, ame, group)
    # A second Group of the same two people, with its own pending Draft.
    other = await client.post(
        "/groups", json={"name": "Flat", "member_name": "Ame"}, headers=ame
    )
    assert other.status_code == 201, other.text
    added = await client.post(
        f"/groups/{other.json()['id']}/members",
        json={"wallet_id": _member(group, "Marco")["wallet_id"]},
        headers=ame,
    )
    assert added.status_code == 201, added.text
    flat = added.json()
    await _join(client, marco, flat, "Marco")
    rent = await _enter(
        client,
        ame,
        flat,
        amount="800.00",
        payer="Ame",
        members=["Ame", "Marco"],
        wallet_id=await _wallet(client, ame, "Card", opening="900.00"),
        description="Rent",
    )
    assert rent.status_code == 201, rent.text
    # And a Draft of his own, from no Group at all.
    cash = await _wallet(client, marco, "Cash", opening="50.00")
    own = await client.post(
        "/draft-transactions",
        json={
            "type": "expense",
            "amount": "4.00",
            "date": "2026-12-02",
            "wallet_id": cash,
            "description": "Coffee",
        },
        headers=marco,
    )
    assert own.status_code == 201, own.text
    assert sorted(d["description"] for d in await _drafts(client, marco)) == [
        "Coffee",
        "Dinner",
        "Rent",
    ]

    assert (await _leave(client, marco, group["id"])).status_code == 204

    assert sorted(d["description"] for d in await _drafts(client, marco)) == [
        "Coffee",
        "Rent",
    ]
    # Ame's ledger and the Shared Expense itself are as they were.
    assert len((await _read_group(client, ame, group["id"]))["shared_expenses"]) == 1


async def test_an_account_can_rejoin_through_the_link_and_claim_the_same_member_again(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-rejoin")
    await _dinner(client, ame, group)
    coffee = await _enter(
        client,
        ame,
        group,
        amount="4.00",
        payer="Ame",
        members=["Ame", "Marco"],
        wallet_id=await _wallet(client, ame, "Card", opening="900.00"),
        description="Coffee",
    )
    assert coffee.status_code == 201, coffee.text
    # He Approves the dinner and leaves the coffee pending.
    dinner_draft = next(d for d in await _drafts(client, marco) if d["description"] == "Dinner")
    approved = await client.post(
        f"/draft-transactions/{dinner_draft['id']}/approve", headers=marco
    )
    assert approved.status_code == 201, approved.text
    before = await _read_group(client, marco, group["id"])
    wallets_before = await _balances(client, marco)
    assert (await _leave(client, marco, group["id"])).status_code == 204
    assert await _drafts(client, marco) == []

    preview = await client.get(f"/invitations/{group['invitation_token']}", headers=marco)
    assert preview.status_code == 200, preview.text
    assert preview.json()["joined_group_id"] is None
    assert {"id": _member(group, "Marco")["id"], "name": "Marco"} in preview.json()[
        "unclaimed_members"
    ]
    rejoined = await _join(client, marco, group, "Marco")

    assert _member(rejoined, "Marco")["is_me"] is True
    assert await _group_names(client, marco) == ["Sardinia"]
    # The same Contact Wallets stand for the same people: nothing is asked
    # again and no Wallet is created twice.
    for name in ("Ame", "Chiara"):
        assert _member(rejoined, name)["wallet_id"] == _member(before, name)["wallet_id"]
        assert _member(rejoined, name)["match_wallet_id"] is None
    assert await _balances(client, marco) == wallets_before
    # What was still pending is proposed again; what he Approved is not.
    (pending,) = await _drafts(client, marco)
    assert (pending["description"], pending["amount"], pending["purpose"]) == (
        "Coffee",
        "2.00",
        "new",
    )
    assert pending["wallet_id"] == _member(rejoined, "Ame")["wallet_id"]
    # The Group says the same of his side as before he left.
    states = {
        entry["description"]: _sides(rejoined, entry)["Marco"]
        for entry in rejoined["shared_expenses"]
    }
    assert states == {"Dinner": "approved", "Coffee": "pending"}


async def test_another_account_can_claim_the_member_someone_left(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-other-claimer")
    await _dinner(client, ame, group)
    assert (await _leave(client, marco, group["id"])).status_code == 204
    newcomer = await _register(client, "leave-other-claimer-new")

    joined = await _join(client, newcomer, group, "Marco")

    assert _member(joined, "Marco")["is_me"] is True
    (draft,) = await _drafts(client, newcomer)
    assert (draft["type"], draft["amount"], draft["contact_name"]) == ("expense", "20.00", "Ame")
    # The one who left learns nothing of it.
    assert await _drafts(client, marco) == []
    assert (await client.get(f"/groups/{group['id']}", headers=marco)).status_code == 403


async def test_there_is_no_way_to_delete_a_group(client: AsyncClient) -> None:
    ame, _marco, group = await _trio(client, "leave-no-delete")

    response = await client.delete(f"/groups/{group['id']}", headers=ame)

    assert response.status_code == 405
    assert await _group_names(client, ame) == ["Sardinia"]


async def test_a_group_nobody_claims_any_more_is_removed(client: AsyncClient) -> None:
    ame, marco, group = await _trio(client, "leave-last")
    await _dinner(client, ame, group)
    (draft,) = await _drafts(client, marco)
    approved = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
    assert approved.status_code == 201, approved.text
    ames_before = await _balances(client, ame)
    marcos_before = await _balances(client, marco)
    assert (await _leave(client, marco, group["id"])).status_code == 204
    # Still there while Ame is in it: the link works.
    token = group["invitation_token"]
    assert (await client.get(f"/invitations/{token}", headers=marco)).status_code == 200

    assert (await _leave(client, ame, group["id"])).status_code == 204

    # The Group is gone for good: its link leads nowhere, for anyone.
    for auth in (ame, marco):
        assert (await client.get(f"/invitations/{token}", headers=auth)).status_code == 403
        assert (await client.get(f"/groups/{group['id']}", headers=auth)).status_code == 403
        assert await _group_names(client, auth) == []
    rejoin = await client.post(
        f"/invitations/{token}/join", json={"name": "Ame"}, headers=ame
    )
    assert rejoin.status_code == 403
    # Both ledgers are exactly as they were: ending a Group removes no
    # Wallet and no Transaction.
    assert await _balances(client, ame) == ames_before
    assert await _balances(client, marco) == marcos_before
    wallets = (await client.get("/wallets", headers=ame)).json()
    assert all(wallet["groups"] == [] for wallet in wallets)


async def test_deleting_an_account_releases_its_claims_like_leaving(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-account")
    await _dinner(client, ame, group)
    ames_before = await _balances(client, ame)

    assert (await client.delete("/auth/me", headers=marco)).status_code == 204

    page = await _read_group(client, ame, group["id"])
    member = _member(page, "Marco")
    assert member["claimed"] is False
    assert member["wallet_id"] == _member(group, "Marco")["wallet_id"]
    (entry,) = page["shared_expenses"]
    assert _shares(page, entry) == {"Ame": "20.00", "Marco": "20.00", "Chiara": "20.00"}
    assert await _balances(client, ame) == ames_before
    # The Member can be claimed again, and its history comes with it.
    newcomer = await _register(client, "leave-account-new")
    await _join(client, newcomer, group, "Marco")
    (draft,) = await _drafts(client, newcomer)
    assert (draft["amount"], draft["contact_name"]) == ("20.00", "Ame")


async def test_deleting_the_last_account_of_a_group_removes_the_group(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "leave-account-last")
    await _dinner(client, ame, group)
    token = group["invitation_token"]
    assert (await _leave(client, marco, group["id"])).status_code == 204
    marcos_before = await _balances(client, marco)

    assert (await client.delete("/auth/me", headers=ame)).status_code == 204

    assert (await client.get(f"/invitations/{token}", headers=marco)).status_code == 403
    assert await _balances(client, marco) == marcos_before
