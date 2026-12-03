"""Mirroring a hand-recorded Transaction through the HTTP seam (issue #146,
ADR-0038/0039).

What I record by hand on the Contact Wallet of a Member another Account
claimed is proposed to that Account as a Draft Transaction carrying the
date and amount only. Once Approved, the two Transactions are a pair.

Every test registers its own Accounts, two or more signed in on the same
client. Emails are prefixed `mirror-` and unique per test: the database is
shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

Auth = dict[str, str]

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _register(client: AsyncClient, name: str) -> Auth:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={"email": f"mirror-{name}@example.com", "password": "hunter2-hunter2"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_group(
    client: AsyncClient, auth: Auth, me: str = "Ame", name: str = "Sardinia"
) -> dict:
    response = await client.post(
        "/groups", json={"name": name, "member_name": me}, headers=auth
    )
    assert response.status_code == 201
    return response.json()


async def _add_member(client: AsyncClient, auth: Auth, group_id: int, name: str) -> dict:
    response = await client.post(
        f"/groups/{group_id}/members", json={"name": name}, headers=auth
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _read_group(client: AsyncClient, auth: Auth, group_id: int) -> dict:
    response = await client.get(f"/groups/{group_id}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def _member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def _join(client: AsyncClient, auth: Auth, group: dict, name: str) -> dict:
    """Join by claiming the unclaimed Member `name`."""
    response = await client.post(
        f"/invitations/{group['invitation_token']}/join",
        json={"member_id": _member(group, name)["id"]},
        headers=auth,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _wallet(
    client: AsyncClient, auth: Auth, name: str, type: str = "checking", opening: str = "0.00"
) -> int:
    payload: dict[str, str] = {"name": name, "type": type}
    if type != "contact":
        payload["opening_balance"] = opening
    response = await client.post("/wallets", json=payload, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _wallet_id(client: AsyncClient, auth: Auth, name: str) -> int:
    response = await client.get("/wallets?include_frozen=true", headers=auth)
    assert response.status_code == 200
    return next(wallet["id"] for wallet in response.json() if wallet["name"] == name)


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


async def _trio(client: AsyncClient, topic: str) -> tuple[Auth, Auth, dict]:
    """Ame's Group with Marco (claimed by a second Account) and Chiara
    (nobody's). Ame has a Contact Wallet named after each, Marco one named
    Ame. Returns Ame, Marco and the Group as Ame sees it."""
    ame = await _register(client, f"{topic}-ame")
    marco = await _register(client, f"{topic}-marco")
    group = await _create_group(client, ame)
    await _add_member(client, ame, group["id"], "Marco")
    group = await _add_member(client, ame, group["id"], "Chiara")
    await _join(client, marco, group, "Marco")
    return ame, marco, await _read_group(client, ame, group["id"])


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
        json={
            "type": "expense",
            "amount": amount,
            "date": date,
            "wallet_id": wallet,
            **more,
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_paying_a_member_back_reaches_them_as_a_draft_transfer_from_my_contact_wallet(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "payback")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    from_ame = await _wallet_id(client, marco, "Ame")

    await _transfer(client, ame, bank, to_marco, amount="20.00", date="2026-12-02")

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
    assert draft["origin"] == "mirror"
    assert draft["purpose"] == "new"
    assert draft["entered_by"] == "Ame"
    assert draft["own_wallet_field"] == "destination_wallet_id"
    # Nothing reaches Ame's own Drafts, and nothing is in Marco's ledger.
    assert await _drafts(client, ame) == []
    assert await _transactions_on(client, marco, from_ame) == []


async def _approve(client: AsyncClient, auth: Auth, draft_id: int, body: dict | None = None):
    if body is None:
        return await client.post(f"/draft-transactions/{draft_id}/approve", headers=auth)
    return await client.post(
        f"/draft-transactions/{draft_id}/approve", json=body, headers=auth
    )


async def _backup_and_restore(client: AsyncClient, auth: Auth) -> None:
    backup = await client.get("/backup/export", headers=auth)
    assert backup.status_code == 200
    restored = await client.post(
        "/backup/restore", files={"file": ("backup.xlsx", backup.content, XLSX)}, headers=auth
    )
    assert restored.status_code == 200, restored.text


async def test_money_they_sent_me_and_what_they_paid_for_me_reach_them_as_a_transfer_to_my_contact_wallet(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "received")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    on_marco = await _wallet_id(client, ame, "Marco")
    to_ame = await _wallet_id(client, marco, "Ame")

    await _transfer(client, ame, on_marco, bank, amount="15.00", date="2026-12-01")
    await _expense(client, ame, on_marco, amount="3.50", date="2026-12-02")

    sent, paid = await _drafts(client, marco)
    for draft, amount, day in ((sent, "15.00", "2026-12-01"), (paid, "3.50", "2026-12-02")):
        # Marco paid: from a Wallet he picks, to his Contact Wallet for me.
        assert (draft["type"], draft["amount"], draft["date"]) == ("transfer", amount, day)
        assert draft["source_wallet_id"] is None
        assert draft["destination_wallet_id"] == to_ame
        assert draft["wallet_id"] is None
        assert (draft["origin"], draft["entered_by"]) == ("mirror", "Ame")
        assert draft["own_wallet_field"] == "source_wallet_id"


async def test_only_the_date_and_amount_travel(client: AsyncClient) -> None:
    ame, marco, _group = await _trio(client, "private")
    on_marco = await _wallet_id(client, ame, "Marco")
    category = await client.post(
        "/categories",
        json={"name": "Coffee", "type": "expense", "color": "#ef4444"},
        headers=ame,
    )
    assert category.status_code == 201, category.text

    mine = await _expense(
        client,
        ame,
        on_marco,
        description="Secret coffee",
        category_id=category.json()["id"],
        latitude="45.464200",
        longitude="9.190000",
        place_name="Bar Magenta",
        place_id="place-magenta",
    )
    assert mine["description"] == "Secret coffee"

    (draft,) = await _drafts(client, marco)
    assert draft["description"] is None
    assert draft["category_id"] is None
    assert draft["recurring_cost_id"] is None and draft["recurring_income_id"] is None
    text = str(draft)
    for private in ("Secret", "Coffee", "Magenta", "45.46", "9.19", "@"):
        assert private not in text
    # Nor does my Transaction's id, or anything of a Group: a mirror is
    # between two people, in no Group.
    assert "latitude" not in draft and "place_name" not in draft
    assert (draft["group_id"], draft["group_name"], draft["shared_expense_id"]) == (
        None,
        None,
        None,
    )


async def test_a_mirrored_draft_has_approve_and_no_discard_and_only_my_own_wallet_is_mine_to_choose(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "locks")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    await _transfer(client, ame, bank, await _wallet_id(client, ame, "Marco"))
    marcos_bank = await _wallet(client, marco, "Marco Bank")
    other_contact = await _wallet(client, marco, "Somebody", type="contact")
    (draft,) = await _drafts(client, marco)
    url = f"/draft-transactions/{draft['id']}"

    discarded = await client.delete(url, headers=marco)
    assert discarded.status_code == 422
    assert "cannot be discarded" in discarded.json()["detail"]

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
        assert refused.json()["detail"] == (
            "A Draft that mirrors a Transaction keeps its amount, date and Contact "
            "Wallet: only the Wallet of your own can be chosen"
        )

    # One tap cannot Approve it yet: Marco has not picked his own Wallet.
    early = await _approve(client, marco, draft["id"])
    assert early.status_code == 422
    assert len(await _drafts(client, marco)) == 1

    picked = await client.patch(
        url, json={"destination_wallet_id": marcos_bank, "description": "Ame paid me back"},
        headers=marco,
    )
    assert picked.status_code == 200, picked.text
    assert picked.json()["destination_wallet_id"] == marcos_bank
    assert picked.json()["source_wallet_id"] == draft["source_wallet_id"]
    assert picked.json()["entered_by"] == "Ame"


async def test_approving_makes_the_other_half_which_is_never_mirrored_back(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "twin")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    from_ame = await _wallet_id(client, marco, "Ame")
    marcos_bank = await _wallet(client, marco, "Marco Bank")

    mine = await _transfer(client, ame, bank, to_marco, amount="20.00")

    # My Transaction shows the other side as pending.
    assert (mine["mirror_role"], mine["mirror_state"]) == ("origin", "pending")
    (listed,) = await _transactions_on(client, ame, to_marco)
    assert (listed["mirror_role"], listed["mirror_state"]) == ("origin", "pending")
    # The Draft counts for nothing in Marco's ledger.
    assert await _balances(client, marco) == {
        "Ame": Decimal("0.00"),
        "Chiara": Decimal("0.00"),
        "Marco Bank": Decimal("0.00"),
    }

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
    assert twin["description"] is None
    assert await _drafts(client, marco) == []
    # The two ledgers agree: Marco owes me 20 less, I am owed 20 more... each
    # sees the same debt from its own side.
    assert (await _balances(client, marco))["Ame"] == Decimal("-20.00")
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("20.00")
    assert (await _balances(client, ame))["Marco"] == Decimal("20.00")
    # The twin is on my Contact Wallet in Marco's ledger and is not
    # proposed back to me.
    assert await _drafts(client, ame) == []
    (listed,) = await _transactions_on(client, ame, to_marco)
    assert (listed["mirror_role"], listed["mirror_state"]) == ("origin", "approved")
    assert len(await _transactions_on(client, ame, bank)) == 2  # opening + mine


async def test_approving_through_the_form_picks_my_wallet_and_cannot_change_the_rest(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "form")
    on_marco = await _wallet_id(client, ame, "Marco")
    to_ame = await _wallet_id(client, marco, "Ame")
    marcos_bank = await _wallet(client, marco, "Marco Bank", opening="100.00")
    await _expense(client, ame, on_marco, amount="3.50", date="2026-12-02")
    (draft,) = await _drafts(client, marco)
    body = {
        "type": "transfer",
        "amount": "3.50",
        "date": "2026-12-02",
        "source_wallet_id": marcos_bank,
        "destination_wallet_id": to_ame,
        "description": "Coffee for Ame",
    }

    for change in ({"amount": "3.00"}, {"date": "2026-12-01"}, {"destination_wallet_id": marcos_bank}):
        refused = await _approve(client, marco, draft["id"], {**body, **change})
        assert refused.status_code == 422, change
    assert len(await _drafts(client, marco)) == 1

    approved = await _approve(client, marco, draft["id"], body)

    assert approved.status_code == 201, approved.text
    assert approved.json()["description"] == "Coffee for Ame"
    assert approved.json()["mirror_role"] == "twin"
    assert (await _balances(client, marco)) == {
        "Ame": Decimal("3.50"),
        "Chiara": Decimal("0.00"),
        "Marco Bank": Decimal("96.50"),
    }
    assert (await _balances(client, ame))["Marco"] == Decimal("-3.50")


async def test_what_i_recorded_before_we_shared_a_group_stays_private(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "before-ame")
    marco = await _register(client, "before-marco")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet(client, ame, "Marco", type="contact")
    # Years of history with Marco, before any Group.
    old = await _transfer(client, ame, bank, to_marco, amount="100.00", date="2025-01-10")
    assert (old["mirror_role"], old["mirror_state"]) == (None, None)
    group = await _create_group(client, ame)
    added = await client.post(
        f"/groups/{group['id']}/members", json={"wallet_id": to_marco}, headers=ame
    )
    assert added.status_code == 201, added.text
    # Marco is a Member nobody claimed yet: still private.
    await _transfer(client, ame, bank, to_marco, amount="7.00")

    await _join(client, marco, added.json(), "Marco")

    assert await _drafts(client, marco) == []
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    (draft,) = await _drafts(client, marco)
    assert draft["amount"] == "20.00"
    rows = await _transactions_on(client, ame, to_marco)
    assert {row["amount"]: row["mirror_state"] for row in rows} == {
        "100.00": None,
        "7.00": None,
        "20.00": "pending",
    }


async def test_a_transaction_with_a_member_nobody_claimed_stays_in_my_ledger(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "unclaimed")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_chiara = await _wallet_id(client, ame, "Chiara")

    mine = await _transfer(client, ame, bank, to_chiara)
    coffee = await _expense(client, ame, to_chiara)

    assert (mine["mirror_role"], mine["mirror_state"]) == (None, None)
    assert (coffee["mirror_role"], coffee["mirror_state"]) == (None, None)
    assert await _drafts(client, marco) == []
    assert await _drafts(client, ame) == []


async def test_a_contact_wallet_that_stands_for_no_member_and_my_own_wallets_are_not_mirrored(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "nobody")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    savings = await _wallet(client, ame, "Savings")
    stranger = await _wallet(client, ame, "Stranger", type="contact")
    to_marco = await _wallet_id(client, ame, "Marco")

    await _transfer(client, ame, bank, stranger)
    await _transfer(client, ame, bank, savings)
    await _expense(client, ame, bank)
    # Between two people, neither of them me: nobody's mirror.
    between = await _transfer(client, ame, stranger, to_marco)

    assert between["mirror_role"] is None
    assert await _drafts(client, marco) == []


async def test_a_transaction_that_came_from_a_shared_expense_is_never_mirrored(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "shared")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")

    entered = await client.post(
        f"/groups/{group['id']}/shared-expenses",
        json={
            "date": "2026-12-01",
            "amount": "40.00",
            "description": "Dinner",
            "payer_member_id": _member(group, "Ame")["id"],
            "member_ids": [_member(group, "Ame")["id"], _member(group, "Marco")["id"]],
            "wallet_id": bank,
        },
        headers=ame,
    )
    assert entered.status_code == 201, entered.text

    # My Transfer to Marco's Contact Wallet came from the Shared Expense:
    # Marco has his own Draft for it, and no mirror of mine.
    (mine,) = await _transactions_on(client, ame, to_marco)
    assert mine["shared_expense_id"] is not None
    assert (mine["mirror_role"], mine["mirror_state"]) == (None, None)
    (draft,) = await _drafts(client, marco)
    assert draft["origin"] == "shared_expense"
    # And his Approved side — an Expense on my Contact Wallet — is not
    # proposed to me either.
    approved = await _approve(client, marco, draft["id"])
    assert approved.status_code == 201, approved.text
    assert approved.json()["mirror_role"] is None
    assert await _drafts(client, ame) == []


async def test_an_import_never_produces_a_mirror(client: AsyncClient) -> None:
    ame, marco, _group = await _trio(client, "import")
    await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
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


async def test_approving_what_my_own_assistant_drafted_is_my_own_hand_and_is_mirrored(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "assistant")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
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


async def test_only_the_account_behind_the_contact_wallet_is_proposed_the_mirror(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "third")
    chiara = await _register(client, "third-chiara")
    await _join(client, chiara, group, "Chiara")
    outsider = await _register(client, "third-outsider")
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    await _transfer(client, ame, bank, await _wallet_id(client, ame, "Marco"))

    assert len(await _drafts(client, marco)) == 1
    assert await _drafts(client, chiara) == []
    assert await _drafts(client, outsider) == []


async def test_a_mirrored_draft_waits_until_i_say_which_contact_wallet_that_person_is(
    client: AsyncClient,
) -> None:
    """Marco already had a Contact Wallet named Ame and has not said yet
    whether it is the same person: the mirror exists with no Contact
    Wallet, still names me, cannot be Approved, and takes the Wallet when
    he answers."""
    ame = await _register(client, "waits-ame")
    marco = await _register(client, "waits-marco")
    group = await _add_member(
        client, ame, (await _create_group(client, ame))["id"], "Marco"
    )
    old_ame = await _wallet(client, marco, "Ame", type="contact")
    marcos_bank = await _wallet(client, marco, "Marco Bank")
    marcos_group = await _join(client, marco, group, "Marco")
    assert _member(marcos_group, "Ame")["wallet_id"] is None
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    await _transfer(client, ame, bank, await _wallet_id(client, ame, "Marco"))

    (draft,) = await _drafts(client, marco)
    assert (draft["source_wallet_id"], draft["destination_wallet_id"]) == (None, None)
    assert draft["entered_by"] == "Ame"
    picked = await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": marcos_bank},
        headers=marco,
    )
    assert picked.status_code == 200, picked.text
    refused = await _approve(client, marco, draft["id"])
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "Open the Group and say which of your Contact Wallets Ame is, then Approve",
    )

    answered = await client.post(
        f"/groups/{group['id']}/members/{_member(group, 'Ame')['id']}/link",
        json={"wallet_id": old_ame},
        headers=marco,
    )

    assert answered.status_code == 200, answered.text
    (draft,) = await _drafts(client, marco)
    assert (draft["source_wallet_id"], draft["destination_wallet_id"]) == (old_ame, marcos_bank)
    approved = await _approve(client, marco, draft["id"])
    assert approved.status_code == 201, approved.text


async def test_my_pending_mirrored_draft_survives_my_restore_on_the_restored_contact_wallet(
    client: AsyncClient,
) -> None:
    """A Restore replaces my Wallets and none of what others proposed to me
    (issue #150): the mirrored Draft stays, its Wallets of mine gone with
    the old ones, and takes the restored Contact Wallet of that person."""
    ame, marco, _group = await _trio(client, "restore-draft")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    marcos_bank = await _wallet(client, marco, "Marco Bank")
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    (draft,) = await _drafts(client, marco)
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": marcos_bank},
        headers=marco,
    )
    old_ame = draft["source_wallet_id"]

    await _backup_and_restore(client, marco)

    (kept,) = await _drafts(client, marco)
    assert (kept["id"], kept["amount"], kept["date"], kept["origin"]) == (
        draft["id"],
        "20.00",
        "2026-12-02",
        "mirror",
    )
    new_ame = await _wallet_id(client, marco, "Ame")
    assert kept["source_wallet_id"] == new_ame != old_ame
    assert kept["destination_wallet_id"] is None
    assert kept["entered_by"] == "Ame"
    (mine,) = await _transactions_on(client, ame, to_marco)
    assert mine["mirror_state"] == "pending"
    approved = await _approve(
        client,
        marco,
        kept["id"],
        {
            "type": "transfer",
            "amount": "20.00",
            "date": "2026-12-02",
            "source_wallet_id": new_ame,
            "destination_wallet_id": await _wallet_id(client, marco, "Marco Bank"),
        },
    )
    assert approved.status_code == 201, approved.text
    (mine,) = await _transactions_on(client, ame, to_marco)
    assert mine["mirror_state"] == "approved"


async def test_restored_transactions_carry_no_tie_to_a_mirror(client: AsyncClient) -> None:
    """A Restore rebuilds my Transactions from a file that knows nothing of
    a pair (ADR-0030/0039): neither my hand-recorded half nor a twin of
    mine remembers the other side, whose own Transactions are untouched."""
    ame, marco, _group = await _trio(client, "restore-tie")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    marcos_bank = await _wallet(client, marco, "Marco Bank", opening="100.00")
    to_ame = await _wallet_id(client, marco, "Ame")
    # One pair where I am the origin, one where Marco is.
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    (draft,) = await _drafts(client, marco)
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": marcos_bank},
        headers=marco,
    )
    assert (await _approve(client, marco, draft["id"])).status_code == 201
    await _transfer(client, marco, marcos_bank, to_ame, amount="5.00")
    (draft,) = await _drafts(client, ame)
    await client.patch(
        f"/draft-transactions/{draft['id']}",
        json={"destination_wallet_id": bank},
        headers=ame,
    )
    assert (await _approve(client, ame, draft["id"])).status_code == 201
    backup = await client.get("/backup/export", headers=ame)
    # The Backup has no column for the pair.
    (transactions,) = [
        sheet for sheet in _sheet_cells(backup.content) if sheet[0] == "Transactions"
    ]
    assert transactions[1:14] == [
        "date", "type", "amount", "wallet", "source wallet", "destination wallet",
        "category", "description", "location", "recurring cost", "recurring income",
        "occurrence date", "id",
    ]
    assert transactions[14] == "2026-12-02"

    await _backup_and_restore(client, ame)

    rows = await _transactions_on(client, ame, await _wallet_id(client, ame, "Marco"))
    assert sorted(row["amount"] for row in rows) == ["20.00", "5.00"]
    assert {(row["mirror_role"], row["mirror_state"]) for row in rows} == {(None, None)}
    assert await _drafts(client, ame) == []
    # Marco's ledger is his own: nothing of it changed, and nothing new is
    # proposed to him.
    theirs = await _transactions_on(client, marco, to_ame)
    assert {row["amount"]: row["mirror_role"] for row in theirs} == {
        "20.00": "twin",
        "5.00": "origin",
    }
    assert await _drafts(client, marco) == []


async def test_a_mirror_still_pending_goes_with_the_transaction_a_restore_replaced(
    client: AsyncClient,
) -> None:
    """The Transaction a pending mirror was about no longer exists once its
    owner Restores, and nobody could ever correct or withdraw a proposal
    about it: it goes, as it does when the Transaction is deleted."""
    ame, marco, _group = await _trio(client, "restore-origin")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    await _transfer(client, ame, bank, await _wallet_id(client, ame, "Marco"))
    assert len(await _drafts(client, marco)) == 1

    await _backup_and_restore(client, ame)

    assert await _drafts(client, marco) == []


def _sheet_cells(content: bytes) -> list[list[object]]:
    from io import BytesIO

    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(content))
    return [
        [sheet.title, *[cell for row in sheet.iter_rows(values_only=True) for cell in row]]
        for sheet in workbook.worksheets
    ]


async def test_mirroring_ends_with_the_other_accounts_claim(client: AsyncClient) -> None:
    """Mirroring lasts for as long as an Account stands behind the Member:
    once Marco's Account is gone his Member is a name again, what I record
    with him stays in my ledger, and the mirror I was waiting on is no
    longer pending anywhere."""
    ame, marco, _group = await _trio(client, "gone")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    to_marco = await _wallet_id(client, ame, "Marco")
    await _transfer(client, ame, bank, to_marco, amount="20.00")
    assert len(await _drafts(client, marco)) == 1

    deleted = await client.delete("/auth/me", headers=marco)
    assert deleted.status_code == 204

    later = await _transfer(client, ame, bank, to_marco, amount="5.00")
    assert (later["mirror_role"], later["mirror_state"]) == (None, None)
    rows = await _transactions_on(client, ame, to_marco)
    assert {row["amount"]: row["mirror_state"] for row in rows} == {
        "20.00": None,
        "5.00": None,
    }


async def test_a_mirror_still_pending_goes_with_the_account_that_recorded_it(
    client: AsyncClient,
) -> None:
    ame, marco, _group = await _trio(client, "left")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    await _transfer(client, ame, bank, await _wallet_id(client, ame, "Marco"))
    assert len(await _drafts(client, marco)) == 1

    deleted = await client.delete("/auth/me", headers=ame)
    assert deleted.status_code == 204

    assert await _drafts(client, marco) == []
