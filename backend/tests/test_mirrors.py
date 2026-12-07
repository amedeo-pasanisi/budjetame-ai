"""Mirroring through the HTTP seam (issue #156, ADR-0039/0040).

What I record on a Contact Wallet that carries a Contact link is proposed
to the other Account as a Draft Transaction on the Contact Wallet it holds
for me. It enters their ledger only by their Approve, and has no Discard.

Every test registers its own two (or three) Accounts, all signed in on the
same client, under emails prefixed `mirror-`: the database is shared for
the whole session.
"""

from decimal import Decimal
from functools import partial

from httpx import AsyncClient

from account_helpers import Auth, create_wallet, link, register, register_person
from conftest import RecordingNotifier

_register = partial(register, prefix="mirror")


async def _pair(client: AsyncClient, topic: str) -> tuple[Auth, Auth, int, int]:
    """Ame and Marco, linked: Ame, Marco, Ame's Contact Wallet "Marco" and
    Marco's Contact Wallet "Ame"."""
    ame = await _register(client, f"{topic}-ame")
    marco = await _register(client, f"{topic}-marco")
    mine, theirs = await link(client, ame, marco)
    return ame, marco, mine["id"], theirs["id"]


async def _bank(client: AsyncClient, auth: Auth, name: str = "Bank") -> int:
    response = await client.post(
        "/wallets",
        json={"name": name, "type": "checking", "opening_balance": "500.00"},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _balances(client: AsyncClient, auth: Auth) -> dict[str, Decimal]:
    response = await client.get("/wallets", headers=auth)
    assert response.status_code == 200
    return {wallet["name"]: Decimal(wallet["balance"]) for wallet in response.json()}


async def _transactions_on(client: AsyncClient, auth: Auth, wallet_id: int) -> list[dict]:
    response = await client.get(f"/transactions?wallet_id={wallet_id}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def _drafts(client: AsyncClient, auth: Auth) -> list[dict]:
    response = await client.get("/draft-transactions", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _transfer(
    client: AsyncClient,
    auth: Auth,
    source: int,
    destination: int,
    amount: str = "20.00",
    date: str = "2026-12-02",
    **more: object,
) -> dict:
    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": amount,
            "date": date,
            "source_wallet_id": source,
            "destination_wallet_id": destination,
            **more,
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _expense(
    client: AsyncClient,
    auth: Auth,
    wallet: int,
    amount: str = "3.50",
    date: str = "2026-12-02",
    **more: object,
) -> dict:
    response = await client.post(
        "/transactions",
        json={"type": "expense", "amount": amount, "date": date, "wallet_id": wallet, **more},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _approve(client: AsyncClient, auth: Auth, draft_id: int, body: dict | None = None):
    if body is None:
        return await client.post(f"/draft-transactions/{draft_id}/approve", headers=auth)
    return await client.post(
        f"/draft-transactions/{draft_id}/approve", json=body, headers=auth
    )


async def test_a_transfer_to_the_linked_contact_wallet_reaches_them_as_a_draft_transfer_from_theirs(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, from_ame = await _pair(client, "gave")
    bank = await _bank(client, ame)

    await _transfer(
        client, ame, bank, to_marco, amount="20.00", date="2026-12-02",
        description="Paying Marco back",
    )

    (draft,) = await _drafts(client, marco)
    assert (draft["type"], draft["amount"], draft["date"]) == (
        "transfer",
        "20.00",
        "2026-12-02",
    )
    # Marco received: from his Contact Wallet for me, to a Wallet he picks.
    assert draft["source_wallet_id"] == from_ame
    assert draft["destination_wallet_id"] is None
    assert draft["wallet_id"] is None
    assert draft["own_wallet_field"] == "destination_wallet_id"
    assert (draft["origin"], draft["purpose"], draft["bundle_kind"]) == ("mirror", "new", "mirror")
    # A Transfer typed by hand travels with its date and amount only.
    assert draft["description"] is None
    # Nothing reaches my own Drafts, and nothing is in Marco's ledger.
    assert await _drafts(client, ame) == []
    assert await _transactions_on(client, marco, from_ame) == []
    assert (await _balances(client, marco))["Ame"] == Decimal("0.00")


async def test_a_transfer_from_the_linked_contact_wallet_reaches_them_as_a_draft_transfer_to_theirs(
    client: AsyncClient,
) -> None:
    ame, marco, on_marco, to_ame = await _pair(client, "received")
    bank = await _bank(client, ame)

    await _transfer(client, ame, on_marco, bank, amount="15.00", date="2026-12-01")

    (draft,) = await _drafts(client, marco)
    # Marco sent it: from a Wallet he picks, to his Contact Wallet for me.
    assert (draft["type"], draft["amount"], draft["date"]) == ("transfer", "15.00", "2026-12-01")
    assert draft["source_wallet_id"] is None
    assert draft["destination_wallet_id"] == to_ame
    assert draft["own_wallet_field"] == "source_wallet_id"
    assert draft["description"] is None


async def test_an_expense_on_the_linked_contact_wallet_reaches_them_as_a_draft_transfer_with_its_description(
    client: AsyncClient,
) -> None:
    ame, marco, on_marco, to_ame = await _pair(client, "paid-for-me")

    await _expense(
        client, ame, on_marco, amount="3.50", date="2026-12-02", description="Coffee"
    )

    (draft,) = await _drafts(client, marco)
    # Marco paid for me: a Transfer from the Wallet he paid with, his to
    # pick, to his Contact Wallet for me — with what it was for.
    assert (draft["type"], draft["amount"], draft["date"]) == ("transfer", "3.50", "2026-12-02")
    assert draft["source_wallet_id"] is None
    assert draft["destination_wallet_id"] == to_ame
    assert draft["wallet_id"] is None
    assert draft["own_wallet_field"] == "source_wallet_id"
    assert draft["description"] == "Coffee"


async def test_category_and_geographic_location_never_travel(client: AsyncClient) -> None:
    ame, marco, on_marco, _to_ame = await _pair(client, "private")
    category = await client.post(
        "/categories",
        json={"name": "Mirror private bars", "type": "expense", "color": "#ef4444"},
        headers=ame,
    )
    assert category.status_code == 201, category.text
    cost = await client.post(
        "/recurring-costs",
        json={
            "name": "Mirror private coffee",
            "amount": "3.50",
            "interval_value": 1,
            "interval_unit": "months",
        },
        headers=ame,
    )
    assert cost.status_code == 201, cost.text

    await _expense(
        client,
        ame,
        on_marco,
        description="Coffee",
        category_id=category.json()["id"],
        links=[{"definition_id": cost.json()["id"]}, {"definition_id": cost.json()["id"]}],
        latitude="45.464200",
        longitude="9.190000",
        place_name="Bar Magenta",
        place_id="place-magenta",
    )

    (draft,) = await _drafts(client, marco)
    assert draft["category_id"] is None
    # My Recurring definitions stay in my Account (ADR-0041).
    assert draft["links"] == []
    assert "latitude" not in draft and "place_name" not in draft
    text = str(draft)
    for private in ("bars", "Magenta", "45.46", "9.19", "@"):
        assert private not in text


async def test_the_recurring_links_of_a_mirrored_draft_are_mine_to_fill(
    client: AsyncClient,
) -> None:
    """What the sender fixes on a mirrored Draft is the Transfer itself;
    the Recurring definitions it pays are the receiver's own (issue #167):
    Marco lists two months of what Ame owes him, and Approving pins them."""
    ame, marco, to_marco, from_ame = await _pair(client, "my-links")
    await _transfer(client, ame, await _bank(client, ame), to_marco, amount="60.00")
    marcos_bank = await _bank(client, marco, "Marco Bank")
    internet = await client.post(
        "/recurring-incomes",
        json={
            "name": "Mirror my-links internet",
            "amount": "30.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2030-03-01",
        },
        headers=marco,
    )
    assert internet.status_code == 201, internet.text
    entry = {"kind": "income", "definition_id": internet.json()["id"]}
    (draft,) = await _drafts(client, marco)

    filled = await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": marcos_bank, "links": [entry, entry]},
        headers=marco,
    )

    assert filled.status_code == 200, filled.text
    assert filled.json()["links"] == [entry, entry]
    approved = await _approve(client, marco, draft["id"])
    assert approved.status_code == 201, approved.text
    twin = approved.json()
    assert twin["mirror_role"] == "twin"
    assert [(link["kind"], link["occurrence_date"]) for link in twin["links"]] == [
        ("income", "2030-03-01"),
        ("income", "2030-04-01"),
    ]
    # Nothing of it reaches Ame: her side only turns Approved.
    assert await _drafts(client, ame) == []
    (mine,) = await _transactions_on(client, ame, to_marco)
    assert (mine["mirror_state"], mine["links"]) == ("approved", [])


async def test_a_mirrored_draft_names_the_person_it_came_from_on_each_side(
    client: AsyncClient,
) -> None:
    """Each side knows the other under one name (ADR-0040): the opener of
    the invitation, the name the inviter typed; the inviter, the name of
    its own Contact Wallet."""
    ame = await _register(client, "names-ame")
    marco = await _register(client, "names-marco")
    to_marco, to_ame = await link(
        client, ame, marco, inviter_name="Amedeo", invitee_name="Marco R."
    )

    await _expense(client, ame, to_marco["id"])
    await _expense(client, marco, to_ame["id"])

    (for_marco,) = await _drafts(client, marco)
    (for_ame,) = await _drafts(client, ame)
    assert for_marco["entered_by"] == "Amedeo"
    assert for_ame["entered_by"] == "Marco R."
    for draft in (for_marco, for_ame):
        assert "@" not in str(draft)


async def test_a_mirrored_draft_has_no_discard_and_only_my_own_wallet_is_mine_to_choose(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, _from_ame = await _pair(client, "locks")
    await _transfer(client, ame, await _bank(client, ame), to_marco)
    marcos_bank = await _bank(client, marco, "Marco Bank")
    other_contact = (await create_wallet(client, marco, "Somebody"))["id"]
    (draft,) = await _drafts(client, marco)
    url = f"/draft-transactions/{draft['id']}"

    discarded = await client.delete(url, headers=marco)

    assert discarded.status_code == 422
    assert discarded.json()["code"] == "draft.no_discard"
    assert "cannot be discarded" in discarded.json()["detail"]
    assert len(await _drafts(client, marco)) == 1

    for change in (
        {"amount": "19.00"},
        {"date": "2026-12-03"},
        {"type": "expense"},
        {"source_wallet_id": other_contact},
        {"source_wallet_id": None},
        {"wallet_id": marcos_bank},
    ):
        refused = await client.patch(url, json=change, headers=marco)
        assert refused.status_code == 422, change
        assert refused.json()["code"] == "draft.fixed_by_mirror", change

    # One tap cannot Approve it yet: Marco has not picked his own Wallet.
    early = await _approve(client, marco, draft["id"])
    assert early.status_code == 422
    assert len(await _drafts(client, marco)) == 1

    picked = await client.patch(
        url,
        json={"destination_wallet_id": marcos_bank, "description": "Ame paid me back"},
        headers=marco,
    )
    assert picked.status_code == 200, picked.text
    assert picked.json()["destination_wallet_id"] == marcos_bank
    assert picked.json()["source_wallet_id"] == draft["source_wallet_id"]
    assert picked.json()["entered_by"] == "Ame"


async def test_approving_makes_the_other_half_which_is_never_mirrored_back(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, from_ame = await _pair(client, "twin")
    bank = await _bank(client, ame)
    marcos_bank = await _bank(client, marco, "Marco Bank")

    mine = await _transfer(client, ame, bank, to_marco, amount="20.00")

    # My Transaction shows the other side as pending.
    assert (mine["mirror_role"], mine["mirror_state"]) == ("origin", "pending")
    (listed,) = await _transactions_on(client, ame, to_marco)
    assert (listed["mirror_role"], listed["mirror_state"]) == ("origin", "pending")

    (draft,) = await _drafts(client, marco)
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": marcos_bank},
        headers=marco,
    )
    approved = await _approve(client, marco, draft["id"])

    assert approved.status_code == 201, approved.text
    twin = approved.json()
    assert (twin["type"], twin["amount"], twin["date"]) == ("transfer", "20.00", "2026-12-02")
    assert (twin["source_wallet_id"], twin["destination_wallet_id"]) == (from_ame, marcos_bank)
    assert (twin["mirror_role"], twin["mirror_state"]) == ("twin", None)
    assert await _drafts(client, marco) == []
    # The two ledgers tell the same debt, each from its own side.
    assert (await _balances(client, marco))["Ame"] == Decimal("-20.00")
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("520.00")
    assert (await _balances(client, ame))["Marco"] == Decimal("20.00")
    # The twin sits on Marco's linked Contact Wallet and is not proposed
    # back to me.
    assert await _drafts(client, ame) == []
    (listed,) = await _transactions_on(client, ame, to_marco)
    assert (listed["mirror_role"], listed["mirror_state"]) == ("origin", "approved")
    # Nothing else of Marco's ledger shows on my Transaction.
    assert "Marco Bank" not in str(listed) and str(marcos_bank) not in (
        str(listed["source_wallet_id"]),
        str(listed["destination_wallet_id"]),
    )


async def test_approving_through_the_form_picks_my_wallet_and_cannot_change_the_rest(
    client: AsyncClient,
) -> None:
    ame, marco, on_marco, to_ame = await _pair(client, "form")
    marcos_bank = await _bank(client, marco, "Marco Bank")
    await _expense(client, ame, on_marco, amount="3.50", date="2026-12-02", description="Coffee")
    (draft,) = await _drafts(client, marco)
    body = {
        "type": "transfer",
        "amount": "3.50",
        "date": "2026-12-02",
        "source_wallet_id": marcos_bank,
        "destination_wallet_id": to_ame,
        "description": "Coffee for Ame",
    }

    for change in (
        {"amount": "3.00"},
        {"date": "2026-12-01"},
        {"destination_wallet_id": marcos_bank},
    ):
        refused = await _approve(client, marco, draft["id"], {**body, **change})
        assert refused.status_code == 422, change
    assert len(await _drafts(client, marco)) == 1

    approved = await _approve(client, marco, draft["id"], body)

    assert approved.status_code == 201, approved.text
    assert approved.json()["description"] == "Coffee for Ame"
    assert approved.json()["mirror_role"] == "twin"
    assert await _balances(client, marco) == {
        "Ame": Decimal("3.50"),
        "Marco Bank": Decimal("496.50"),
    }
    assert (await _balances(client, ame))["Marco"] == Decimal("-3.50")
    (mine,) = await _transactions_on(client, ame, on_marco)
    assert mine["mirror_state"] == "approved"
    # My own Description is mine: theirs never comes back.
    assert mine["description"] == "Coffee"


async def test_what_i_recorded_before_the_link_was_made_is_never_proposed(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "before-ame")
    marco = await _register(client, "before-marco")
    bank = await _bank(client, ame)
    to_marco = (await create_wallet(client, ame, "Marco"))["id"]
    # Years of history with Marco, before any link.
    old = await _transfer(client, ame, bank, to_marco, amount="100.00", date="2025-01-10")
    assert (old["mirror_role"], old["mirror_state"]) == (None, None)
    token = (
        await client.post(
            f"/wallets/{to_marco}/invitation", json={"name": "Ame"}, headers=ame
        )
    ).json()["invitation"]["token"]
    # Invited, not yet linked: still private.
    await _transfer(client, ame, bank, to_marco, amount="7.00")

    accepted = await client.post(
        f"/invitations/{token}/accept", json={"name": "Ame"}, headers=marco
    )
    assert accepted.status_code == 200, accepted.text

    assert await _drafts(client, marco) == []
    # From now on it is mirrored, whatever day it is dated.
    await _transfer(client, ame, bank, to_marco, amount="20.00", date="2024-06-01")
    (draft,) = await _drafts(client, marco)
    assert draft["amount"] == "20.00"
    rows = await _transactions_on(client, ame, to_marco)
    assert {row["amount"]: row["mirror_state"] for row in rows} == {
        "100.00": None,
        "7.00": None,
        "20.00": "pending",
    }


async def test_only_what_is_between_me_and_the_linked_person_is_mirrored(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, _from_ame = await _pair(client, "nobody")
    bank = await _bank(client, ame)
    savings = await _bank(client, ame, "Savings")
    stranger = (await create_wallet(client, ame, "Stranger"))["id"]

    await _transfer(client, ame, bank, stranger)
    await _expense(client, ame, stranger)
    await _transfer(client, ame, bank, savings)
    await _expense(client, ame, bank)
    # Between two people, neither of them me: nobody's mirror.
    between = await _transfer(client, ame, stranger, to_marco)
    back = await _transfer(client, ame, to_marco, stranger)

    assert (between["mirror_role"], between["mirror_state"]) == (None, None)
    assert (back["mirror_role"], back["mirror_state"]) == (None, None)
    assert await _drafts(client, marco) == []


async def test_only_the_account_on_the_link_is_proposed_the_mirror(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, _from_ame = await _pair(client, "third")
    chicca = await _register(client, "third-chicca")
    to_chicca, _ = await link(client, ame, chicca, invitee_name="Chicca")
    bank = await _bank(client, ame)

    await _transfer(client, ame, bank, to_marco, amount="20.00")
    await _transfer(client, ame, bank, to_chicca["id"], amount="9.00")

    assert [draft["amount"] for draft in await _drafts(client, marco)] == ["20.00"]
    assert [draft["amount"] for draft in await _drafts(client, chicca)] == ["9.00"]


async def test_an_import_never_produces_a_mirror(client: AsyncClient) -> None:
    ame, marco, to_marco, _from_ame = await _pair(client, "import")
    await _bank(client, ame)
    header = (
        "date,type,amount,wallet,source wallet,destination wallet,"
        "category,description,location"
    )
    rows = [
        "2026-12-02,transfer,20.00,,Bank,Marco,,,",
        "2026-12-03,expense,3.50,Marco,,,,Coffee,",
    ]
    preview = await client.post(
        "/import/preview",
        files={"file": ("import.csv", ("\n".join([header, *rows]) + "\n").encode(), "text/csv")},
        headers=ame,
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["ok_count"] == 2
    keys = (
        "type", "date", "amount", "wallet", "source_wallet",
        "destination_wallet", "category", "description", "latitude", "longitude",
    )

    confirmed = await client.post(
        "/import/confirm",
        json={"rows": [{key: row[key] for key in keys} for row in preview.json()["rows"]]},
        headers=ame,
    )

    assert confirmed.status_code == 201, confirmed.text
    imported = await _transactions_on(client, ame, to_marco)
    assert len(imported) == 2
    assert {row["mirror_role"] for row in imported} == {None}
    assert await _drafts(client, marco) == []


async def test_a_draft_of_my_own_assistant_is_mirrored_only_when_i_approve_it(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, from_ame = await _pair(client, "assistant")
    bank = await _bank(client, ame)
    dictated = await client.post(
        "/draft-transactions",
        json={
            "type": "transfer",
            "amount": "12.00",
            "date": "2026-12-02",
            "source_wallet_id": bank,
            "destination_wallet_id": to_marco,
            "description": "I gave Marco twelve",
        },
        headers=ame,
    )
    assert dictated.status_code == 201, dictated.text
    assert (dictated.json()["origin"], dictated.json()["bundle_kind"]) == ("assistant", None)
    # A Draft of mine reaches nobody.
    assert await _drafts(client, marco) == []

    approved = await _approve(client, ame, dictated.json()["id"])

    assert approved.status_code == 201, approved.text
    assert (approved.json()["mirror_role"], approved.json()["mirror_state"]) == (
        "origin",
        "pending",
    )
    (draft,) = await _drafts(client, marco)
    assert (draft["origin"], draft["amount"], draft["description"]) == ("mirror", "12.00", None)
    assert draft["source_wallet_id"] == from_ame


async def test_a_draft_of_my_own_assistant_can_still_be_discarded(client: AsyncClient) -> None:
    ame, marco, to_marco, _from_ame = await _pair(client, "own-discard")
    dictated = await client.post(
        "/draft-transactions",
        json={"type": "expense", "amount": "4.00", "date": "2026-12-02", "wallet_id": to_marco},
        headers=ame,
    )

    discarded = await client.delete(
        f"/draft-transactions/{dictated.json()['id']}", headers=ame
    )

    assert discarded.status_code == 204
    assert await _drafts(client, marco) == []


async def test_cutting_the_link_drops_the_pending_mirrors_and_keeps_the_approved_halves(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, to_ame = await _pair(client, "cut")
    bank = await _bank(client, ame)
    marcos_bank = await _bank(client, marco, "Marco Bank")
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    (draft,) = await _drafts(client, marco)
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": marcos_bank},
        headers=marco,
    )
    assert (await _approve(client, marco, draft["id"])).status_code == 201
    # One still pending in each direction.
    await _transfer(client, ame, bank, to_marco, amount="5.00")
    await _expense(client, marco, to_ame, amount="2.00")
    assert len(await _drafts(client, marco)) == 1 and len(await _drafts(client, ame)) == 1

    cut = await client.delete(f"/wallets/{to_ame}/link", headers=marco)

    assert cut.status_code == 200, cut.text
    assert await _drafts(client, marco) == []
    assert await _drafts(client, ame) == []
    # Each keeps its Transactions; nothing of the other side shows any more.
    mine = await _transactions_on(client, ame, to_marco)
    assert sorted(row["amount"] for row in mine) == ["20.00", "5.00"]
    assert {row["mirror_state"] for row in mine} == {None}
    assert (await _balances(client, marco))["Ame"] == Decimal("-22.00")
    # And what I record afterwards stays in my ledger.
    later = await _transfer(client, ame, bank, to_marco, amount="1.00")
    assert (later["mirror_role"], later["mirror_state"]) == (None, None)
    assert await _drafts(client, marco) == []


async def test_a_pending_mirror_goes_with_the_transaction_it_mirrors(
    client: AsyncClient,
) -> None:
    ame, marco, to_marco, _from_ame = await _pair(client, "withdrawn")
    mine = await _transfer(client, ame, await _bank(client, ame), to_marco)
    assert len(await _drafts(client, marco)) == 1

    deleted = await client.delete(f"/transactions/{mine['id']}", headers=ame)

    assert deleted.status_code == 200, deleted.text
    assert await _drafts(client, marco) == []


# -- The live signal (issue #159) ----------------------------------------------
# Each write that creates or removes the other Account's Draft, or turns a
# side Approved, tells exactly that Account; the acting one never.


async def _signal_pair(client: AsyncClient, topic: str):
    ame = await register_person(client, f"{topic}-ame", prefix="mirror")
    marco = await register_person(client, f"{topic}-marco", prefix="mirror")
    to_marco, from_ame = await link(client, ame, marco)
    bank = await _bank(client, ame.auth)
    return ame, marco, to_marco["id"], from_ame["id"], bank


async def test_recording_on_the_linked_contact_wallet_signals_the_other_account(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, marco, to_marco, _from_ame, bank = await _signal_pair(client, "signal-create")
    stranger = (await create_wallet(client, ame, "Stranger"))["id"]
    notifier.take()

    await _transfer(client, ame.auth, bank, to_marco)
    assert notifier.take() == [{marco.id}]

    # Nothing crosses, nobody is told.
    await _transfer(client, ame.auth, bank, stranger)
    assert notifier.take() == []


async def test_deleting_a_transaction_whose_mirror_is_pending_signals_the_other_account(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, marco, to_marco, _from_ame, bank = await _signal_pair(client, "signal-delete")
    mine = await _transfer(client, ame.auth, bank, to_marco)
    own = await _expense(client, ame.auth, bank)
    notifier.take()

    deleted = await client.delete(f"/transactions/{mine['id']}", headers=ame.auth)
    assert deleted.status_code == 200, deleted.text
    assert notifier.take() == [{marco.id}]

    await client.delete(f"/transactions/{own['id']}", headers=ame.auth)
    assert notifier.take() == []


async def test_approving_a_mirror_signals_who_recorded_it_and_my_assistants_draft_who_receives_it(
    recorded: tuple[AsyncClient, RecordingNotifier],
) -> None:
    client, notifier = recorded
    ame, marco, to_marco, from_ame, bank = await _signal_pair(client, "signal-approve")
    marcos_bank = await _bank(client, marco.auth, "Marco Bank")
    await _transfer(client, ame.auth, bank, to_marco)
    (draft,) = await _drafts(client, marco.auth)
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": marcos_bank},
        headers=marco.auth,
    )
    notifier.take()

    # Ame's side turns Approved.
    assert (await _approve(client, marco.auth, draft["id"])).status_code == 201
    assert notifier.take() == [{ame.id}]

    # Marco Approves what his own Assistant wrote on his linked Contact
    # Wallet: Ame receives the mirror.
    dictated = await client.post(
        "/draft-transactions",
        json={"type": "expense", "amount": "6.00", "date": "2026-12-02", "wallet_id": from_ame},
        headers=marco.auth,
    )
    notifier.take()
    assert (await _approve(client, marco.auth, dictated.json()["id"])).status_code == 201
    assert notifier.take() == [{ame.id}]

    # A Draft of his own Assistant on a Wallet of his own reaches nobody.
    own = await client.post(
        "/draft-transactions",
        json={"type": "expense", "amount": "1.00", "date": "2026-12-02", "wallet_id": marcos_bank},
        headers=marco.auth,
    )
    notifier.take()
    assert (await _approve(client, marco.auth, own.json()["id"])).status_code == 201
    assert notifier.take() == []
