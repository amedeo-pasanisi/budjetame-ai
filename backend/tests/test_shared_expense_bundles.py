"""A Shared Expense entered on someone's behalf, the payer's bundle and
typed Shares, through the HTTP seam (issue #142, ADR-0039).

Entered by a Member who did not pay it, a Shared Expense writes into
nobody's ledger: every claiming Account it concerns — the one who typed it
included — gets Draft Transactions. The paying Account's are a bundle (its
own Expense plus a Transfer per other Member) that is Approved whole, with
the paying Wallet and the Category chosen once.

Each test registers its own Accounts (emails `shared-bundle-…`): the
database is shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

from test_shared_expenses import (
    Auth,
    _add_member,
    _balances,
    _category,
    _create_group,
    _drafts,
    _join,
    _member,
    _net_worth,
    _read_group,
    _register,
    _shares,
    _transactions_on,
    _trio,
    _wallet,
)


async def _enter(
    client: AsyncClient,
    auth: Auth,
    group: dict,
    *,
    amount: str,
    payer: str,
    members: list[str] | None = None,
    shares: dict[str, str] | None = None,
    wallet_id: int | None = None,
    category_id: int | None = None,
    description: str = "Dinner",
):
    payload: dict = {
        "date": "2026-12-01",
        "amount": amount,
        "description": description,
        "payer_member_id": _member(group, payer)["id"],
        "wallet_id": wallet_id,
        "category_id": category_id,
    }
    if members is not None:
        payload["member_ids"] = [_member(group, name)["id"] for name in members]
    if shares is not None:
        payload["shares"] = [
            {"member_id": _member(group, name)["id"], "amount": share}
            for name, share in shares.items()
        ]
    return await client.post(
        f"/groups/{group['id']}/shared-expenses", json=payload, headers=auth
    )


def _lines(drafts: list[dict]) -> list[tuple]:
    """What a bundle says, line by line, in the order it is listed."""
    return [
        (
            draft["type"],
            draft["amount"],
            draft["wallet_id"],
            draft["source_wallet_id"],
            draft["destination_wallet_id"],
            draft["contact_name"],
        )
        for draft in drafts
    ]


async def _marco_paid(
    client: AsyncClient, topic: str, *, members: list[str] | None = None
) -> tuple[Auth, Auth, dict, dict]:
    """Ame enters a €60 dinner Marco paid, for the three of them unless
    told otherwise. Returns Ame, Marco, and the Group as each sees it."""
    ame, marco, group = await _trio(client, f"bundle-{topic}")
    response = await _enter(
        client,
        ame,
        group,
        amount="60.00",
        payer="Marco",
        members=members or ["Ame", "Marco", "Chiara"],
    )
    assert response.status_code == 201, response.text
    return ame, marco, response.json(), await _read_group(client, marco, group["id"])


# --- Entering on someone's behalf ---------------------------------------------


async def test_entered_on_behalf_it_reaches_everyone_as_drafts_and_writes_no_ledger(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "bundle-behalf")
    await _wallet(client, ame, "Bank", opening="500.00")
    await _wallet(client, marco, "Marco Bank", opening="300.00")
    before = (await _balances(client, ame), await _balances(client, marco))

    response = await _enter(
        client, ame, group, amount="60.00", payer="Marco", members=["Ame", "Marco", "Chiara"]
    )

    assert response.status_code == 201, response.text
    page = response.json()
    (entry,) = page["shared_expenses"]
    assert entry["payer_member_id"] == _member(group, "Marco")["id"]
    assert entry["entered_by_member_id"] == _member(group, "Ame")["id"]
    assert _shares(page, entry) == {"Ame": "20.00", "Marco": "20.00", "Chiara": "20.00"}
    # Nothing moved in anyone's ledger, the one who typed it included.
    assert (await _balances(client, ame), await _balances(client, marco)) == before
    # I typed it, and my own side still waits for my Approve.
    (mine,) = await _drafts(client, ame)
    assert _lines([mine]) == [
        ("expense", "20.00", _member(group, "Marco")["wallet_id"], None, None, "Marco")
    ]
    assert (mine["origin"], mine["purpose"], mine["entered_by"]) == (
        "shared_expense",
        "new",
        "Ame",
    )


async def test_the_payer_receives_one_bundle_an_expense_and_a_transfer_per_other_member(
    client: AsyncClient,
) -> None:
    _ame, marco, _group, marcos_group = await _marco_paid(client, "payer")

    drafts = await _drafts(client, marco)

    ames_wallet = _member(marcos_group, "Ame")["wallet_id"]
    chiaras_wallet = _member(marcos_group, "Chiara")["wallet_id"]
    # His own Share on a Wallet he has yet to choose; the others' Shares as
    # Transfers to their Contact Wallets, in Member order.
    assert _lines(drafts) == [
        ("expense", "20.00", None, None, None, None),
        ("transfer", "20.00", None, None, ames_wallet, "Ame"),
        ("transfer", "20.00", None, None, chiaras_wallet, "Chiara"),
    ]
    shared_expense_id = marcos_group["shared_expenses"][0]["id"]
    for draft in drafts:
        assert (
            draft["origin"],
            draft["bundle_key"],
            draft["purpose"],
            draft["group_name"],
            draft["entered_by"],
            draft["description"],
            draft["date"],
            draft["category_id"],
        ) == (
            "shared_expense",
            f"shared-expense:{shared_expense_id}",
            "new",
            "Sardinia",
            "Ame",
            "Dinner",
            "2026-12-01",
            None,
        )


async def test_a_payer_it_was_not_for_gets_transfers_only(client: AsyncClient) -> None:
    _ame, marco, _group, marcos_group = await _marco_paid(
        client, "transfers-only", members=["Ame", "Chiara"]
    )

    drafts = await _drafts(client, marco)

    assert _lines(drafts) == [
        ("transfer", "30.00", None, None, _member(marcos_group, "Ame")["wallet_id"], "Ame"),
        (
            "transfer",
            "30.00",
            None,
            None,
            _member(marcos_group, "Chiara")["wallet_id"],
            "Chiara",
        ),
    ]


async def test_paid_by_a_member_nobody_claimed_the_accounts_get_an_expense_on_their_wallet(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "bundle-unclaimed")

    response = await _enter(
        client, ame, group, amount="90.00", payer="Chiara", members=["Ame", "Marco", "Chiara"]
    )

    assert response.status_code == 201, response.text
    marcos_group = await _read_group(client, marco, group["id"])
    assert _lines(await _drafts(client, ame)) == [
        ("expense", "30.00", _member(group, "Chiara")["wallet_id"], None, None, "Chiara")
    ]
    assert _lines(await _drafts(client, marco)) == [
        ("expense", "30.00", _member(marcos_group, "Chiara")["wallet_id"], None, None, "Chiara")
    ]
    # Each one's own Approve, on their own Contact Wallet for Chiara.
    (mine,) = await _drafts(client, ame)
    approved = await client.post(f"/draft-transactions/{mine['id']}/approve", headers=ame)
    assert approved.status_code == 201, approved.text
    assert (await _balances(client, ame))["Chiara"] == Decimal("-30.00")
    assert (await _balances(client, marco))["Chiara"] == Decimal("0.00")


async def test_the_one_who_typed_it_gets_nothing_when_it_was_not_for_them(
    client: AsyncClient,
) -> None:
    ame, marco, _group, _marcos_group = await _marco_paid(
        client, "not-mine", members=["Marco", "Chiara"]
    )

    assert await _drafts(client, ame) == []
    assert [draft["type"] for draft in await _drafts(client, marco)] == ["expense", "transfer"]


# --- Approving a bundle ---------------------------------------------------------


async def _approve_bundle(client: AsyncClient, auth: Auth, drafts: list[dict], **choices):
    return await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": drafts[0]["bundle_key"], **choices},
        headers=auth,
    )


async def test_approving_the_bundle_takes_the_wallet_and_category_once_for_every_line(
    client: AsyncClient,
) -> None:
    _ame, marco, _group, marcos_group = await _marco_paid(client, "approve")
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")
    food = await _category(client, marco, "Food")
    net_worth_before = await _net_worth(client, marco)
    drafts = await _drafts(client, marco)

    response = await _approve_bundle(client, marco, drafts, wallet_id=bank, category_id=food)

    assert response.status_code == 201, response.text
    assert await _drafts(client, marco) == []
    shared_expense_id = drafts[0]["shared_expense_id"]
    ames_wallet = _member(marcos_group, "Ame")["wallet_id"]
    chiaras_wallet = _member(marcos_group, "Chiara")["wallet_id"]
    day, said = "2026-12-01", "Dinner"
    rows = [
        (
            t["type"],
            t["amount"],
            t["wallet_id"],
            t["source_wallet_id"],
            t["destination_wallet_id"],
            t["category_id"],
            t["date"],
            t["description"],
            t["shared_expense_id"],
        )
        for t in response.json()
    ]
    assert rows == [
        ("expense", "20.00", bank, None, None, food, day, said, shared_expense_id),
        ("transfer", "20.00", None, bank, ames_wallet, None, day, said, shared_expense_id),
        ("transfer", "20.00", None, bank, chiaras_wallet, None, day, said, shared_expense_id),
    ]
    # The whole €60 left his Wallet, but only his own Share is spent.
    assert await _balances(client, marco) == {
        "Marco Bank": Decimal("240.00"),
        "Ame": Decimal("20.00"),
        "Chiara": Decimal("20.00"),
    }
    assert await _net_worth(client, marco) == net_worth_before - Decimal("20.00")
    ledger = [
        t["id"]
        for t in await _transactions_on(client, marco, bank)
        if t["type"] != "opening_balance"
    ]
    assert sorted(ledger) == sorted(t["id"] for t in response.json())
    # Approved once: the bundle is gone.
    again = await _approve_bundle(client, marco, drafts, wallet_id=bank)
    assert again.status_code == 403
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("240.00")


async def test_a_bundle_with_a_refused_line_writes_nothing_and_stays(
    client: AsyncClient,
) -> None:
    ame, marco, _group, marcos_group = await _marco_paid(client, "refused")
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")
    frozen = await _wallet(client, marco, "Old")
    assert (await client.post(f"/wallets/{frozen}/freeze", headers=marco)).status_code == 200
    ames_bank = await _wallet(client, ame, "Bank")
    income = await client.post(
        "/categories",
        json={"name": "Salary", "type": "income", "color": "#22c55e"},
        headers=marco,
    )
    assert income.status_code == 201
    drafts = await _drafts(client, marco)

    async def refused(status: int, detail: str, **choices: object) -> None:
        response = await _approve_bundle(client, marco, drafts, **choices)
        assert (response.status_code, response.json()["detail"]) == (status, detail), choices

    await refused(422, "Choose the Wallet you paid with")
    await refused(422, "Frozen Wallets are read-only", wallet_id=frozen)
    await refused(
        422,
        "The paying Wallet must be one of your own, not a Contact Wallet",
        wallet_id=_member(marcos_group, "Ame")["wallet_id"],
    )
    await refused(403, "Bundle, Wallet or Category not found", wallet_id=ames_bank)
    await refused(
        422,
        "A Category attaches only to Transactions of its Type",
        wallet_id=bank,
        category_id=income.json()["id"],
    )
    # Chiara's Contact Wallet frozen: the last line of the bundle is the one
    # the ledger refuses, after the first two were judged fine.
    chiaras_wallet = _member(marcos_group, "Chiara")["wallet_id"]
    froze = await client.post(f"/wallets/{chiaras_wallet}/freeze", headers=marco)
    assert froze.status_code == 200, froze.text
    await refused(422, "Frozen Wallets are read-only", wallet_id=bank)

    assert [draft["id"] for draft in await _drafts(client, marco)] == [d["id"] for d in drafts]
    balances = await _balances(client, marco)
    assert (balances["Marco Bank"], balances["Ame"]) == (Decimal("300.00"), Decimal("0.00"))
    # A bundle is the Account's own: nobody outside it can Approve it.
    stranger = await _register(client, "bundle-refused-stranger")
    theirs = await _approve_bundle(
        client, stranger, drafts, wallet_id=await _wallet(client, stranger, "Bank")
    )
    assert theirs.status_code == 403
    assert len(await _drafts(client, marco)) == 3


async def test_a_line_of_a_payers_bundle_is_never_approved_or_completed_alone(
    client: AsyncClient,
) -> None:
    _ame, marco, _group, marcos_group = await _marco_paid(client, "alone")
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")
    expense, transfer, _other = await _drafts(client, marco)
    whole = (
        422,
        "A bundle is Approved whole: choose the Wallet you paid with and Approve it in one go",
    )

    for draft in (expense, transfer):
        response = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
        assert (response.status_code, response.json()["detail"]) == whole
    through_the_form = await client.post(
        f"/draft-transactions/{transfer['id']}/approve",
        json={
            "type": "transfer",
            "amount": "20.00",
            "date": "2026-12-01",
            "source_wallet_id": bank,
            "destination_wallet_id": _member(marcos_group, "Ame")["wallet_id"],
        },
        headers=marco,
    )
    assert (through_the_form.status_code, through_the_form.json()["detail"]) == whole
    # The paying Wallet is chosen at Approve, never stored on one line.
    patched = await client.patch(
        f"/draft-transactions/{expense['id']}", json={"wallet_id": bank}, headers=marco
    )
    assert patched.status_code == 422
    discarded = await client.delete(f"/draft-transactions/{transfer['id']}", headers=marco)
    assert discarded.status_code == 422

    assert len(await _drafts(client, marco)) == 3
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("300.00")


async def test_a_one_line_bundle_is_approved_with_its_category_and_no_wallet(
    client: AsyncClient,
) -> None:
    ame, _marco, group, _marcos_group = await _marco_paid(client, "one-line")
    food = await _category(client, ame, "Food")
    drafts = await _drafts(client, ame)

    response = await _approve_bundle(client, ame, drafts, category_id=food)

    assert response.status_code == 201, response.text
    (transaction,) = response.json()
    assert (transaction["wallet_id"], transaction["category_id"], transaction["amount"]) == (
        _member(group, "Marco")["wallet_id"],
        food,
        "20.00",
    )
    assert (await _balances(client, ame))["Marco"] == Decimal("-20.00")


async def test_a_bundle_keeps_the_category_set_on_its_expense_when_none_is_chosen(
    client: AsyncClient,
) -> None:
    _ame, marco, _group, _marcos_group = await _marco_paid(client, "kept-category")
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")
    food = await _category(client, marco, "Food")
    drafts = await _drafts(client, marco)
    set_before = await client.patch(
        f"/draft-transactions/{drafts[0]['id']}", json={"category_id": food}, headers=marco
    )
    assert set_before.status_code == 200, set_before.text

    response = await _approve_bundle(client, marco, drafts, wallet_id=bank)

    assert response.status_code == 201, response.text
    assert [t["category_id"] for t in response.json()] == [food, None, None]


async def test_a_transfer_of_the_bundle_waits_for_my_answer_about_who_the_member_is(
    client: AsyncClient,
) -> None:
    """Marco already had a Contact Wallet named like a Member his bundle
    pays for and has not said whether it is the same person: the Transfer
    has no destination, the bundle cannot be Approved, and the line takes
    the Wallet when he answers."""
    ame = await _register(client, "bundle-waits-ame")
    marco = await _register(client, "bundle-waits-marco")
    group = await _add_member(client, ame, (await _create_group(client, ame))["id"], "Marco")
    old_ame = await _wallet(client, marco, "Ame", type="contact")
    bank = await _wallet(client, marco, "Marco Bank", opening="300.00")
    await _join(client, marco, group, "Marco")
    group = await _read_group(client, ame, group["id"])
    entered = await _enter(
        client, ame, group, amount="50.00", payer="Marco", members=["Ame", "Marco"]
    )
    assert entered.status_code == 201, entered.text
    drafts = await _drafts(client, marco)
    assert _lines(drafts) == [
        ("expense", "25.00", None, None, None, None),
        ("transfer", "25.00", None, None, None, "Ame"),
    ]

    refused = await _approve_bundle(client, marco, drafts, wallet_id=bank)

    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "Open the Group and say which of your Contact Wallets Ame is, then Approve",
    )
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("300.00")

    answered = await client.post(
        f"/groups/{group['id']}/members/{_member(group, 'Ame')['id']}/link",
        json={"wallet_id": old_ame},
        headers=marco,
    )

    assert answered.status_code == 200, answered.text
    drafts = await _drafts(client, marco)
    # Only the Transfer took it: his own Expense still waits for the paying Wallet.
    assert _lines(drafts) == [
        ("expense", "25.00", None, None, None, None),
        ("transfer", "25.00", None, None, old_ame, "Ame"),
    ]
    approved = await _approve_bundle(client, marco, drafts, wallet_id=bank)
    assert approved.status_code == 201, approved.text
    assert await _balances(client, marco) == {
        "Marco Bank": Decimal("250.00"),
        "Ame": Decimal("25.00"),
    }


async def test_a_restore_keeps_the_pending_bundle_on_the_restored_contact_wallets(
    client: AsyncClient,
) -> None:
    _ame, marco, group, _marcos_group = await _marco_paid(client, "restore")
    await _wallet(client, marco, "Marco Bank", opening="300.00")
    before = await _drafts(client, marco)
    backup = await client.get("/backup/export", headers=marco)
    assert backup.status_code == 200

    restored = await client.post(
        "/backup/restore",
        files={
            "file": (
                "backup.xlsx",
                backup.content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=marco,
    )

    assert restored.status_code == 200, restored.text
    page = await _read_group(client, marco, group["id"])
    drafts = await _drafts(client, marco)
    ames_wallet = _member(page, "Ame")["wallet_id"]
    assert ames_wallet not in (None, before[1]["destination_wallet_id"])
    assert _lines(drafts) == [
        ("expense", "20.00", None, None, None, None),
        ("transfer", "20.00", None, None, ames_wallet, "Ame"),
        ("transfer", "20.00", None, None, _member(page, "Chiara")["wallet_id"], "Chiara"),
    ]
    wallets = (await client.get("/wallets", headers=marco)).json()
    bank = next(wallet["id"] for wallet in wallets if wallet["name"] == "Marco Bank")
    approved = await _approve_bundle(client, marco, drafts, wallet_id=bank)
    assert approved.status_code == 201, approved.text
    assert (await _balances(client, marco))["Marco Bank"] == Decimal("240.00")


# --- Typed Shares ---------------------------------------------------------------


async def test_shares_typed_by_hand_are_kept_as_typed(client: AsyncClient) -> None:
    ame, marco, group = await _trio(client, "bundle-typed")
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    response = await _enter(
        client,
        ame,
        group,
        amount="60.00",
        payer="Ame",
        # Typed in another order: the Member order decides how they are listed.
        shares={"Chiara": "10.00", "Ame": "45.50", "Marco": "4.50"},
        wallet_id=bank,
    )

    assert response.status_code == 201, response.text
    page = response.json()
    assert list(_shares(page, page["shared_expenses"][0]).items()) == [
        ("Ame", "45.50"),
        ("Marco", "4.50"),
        ("Chiara", "10.00"),
    ]
    assert await _balances(client, ame) == {
        "Bank": Decimal("440.00"),
        "Marco": Decimal("4.50"),
        "Chiara": Decimal("10.00"),
    }
    (draft,) = await _drafts(client, marco)
    assert (draft["type"], draft["amount"]) == ("expense", "4.50")


async def test_typed_shares_are_refused_until_they_sum_exactly_to_the_amount(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "bundle-sum")
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    for shares in (
        {"Ame": "30.00", "Marco": "29.99"},
        {"Ame": "30.00", "Marco": "30.01"},
        {"Ame": "59.99"},
    ):
        response = await _enter(
            client, ame, group, amount="60.00", payer="Ame", shares=shares, wallet_id=bank
        )
        assert (response.status_code, response.json()["detail"]) == (
            422,
            "The Shares must sum to the amount",
        ), shares

    assert (await _read_group(client, ame, group["id"]))["shared_expenses"] == []
    assert await _drafts(client, marco) == []
    assert (await _balances(client, ame))["Bank"] == Decimal("500.00")


async def test_a_malformed_split_is_a_validation_error(client: AsyncClient) -> None:
    ame, _marco, group = await _trio(client, "bundle-malformed")
    me, other = _member(group, "Ame")["id"], _member(group, "Marco")["id"]
    good = {
        "date": "2026-12-01",
        "amount": "30.00",
        "description": "Dinner",
        "payer_member_id": other,
    }

    def typed(*amounts: tuple[int, str]) -> dict:
        return {"shares": [{"member_id": m, "amount": a} for m, a in amounts]}

    for split in (
        {},
        {"member_ids": [me], **typed((me, "30.00"))},
        {"shares": []},
        typed((me, "0"), (other, "30.00")),
        typed((me, "-1.00"), (other, "31.00")),
        typed((me, "10.005"), (other, "19.995")),
        typed((me, "15.00"), (me, "15.00")),
    ):
        response = await client.post(
            f"/groups/{group['id']}/shared-expenses", json={**good, **split}, headers=ame
        )
        assert response.status_code == 422, split
    assert (await _read_group(client, ame, group["id"]))["shared_expenses"] == []


async def test_typed_shares_on_behalf_shape_the_payers_bundle(client: AsyncClient) -> None:
    ame, marco, group = await _trio(client, "bundle-typed-behalf")

    response = await _enter(
        client,
        ame,
        group,
        amount="60.00",
        payer="Marco",
        shares={"Ame": "45.00", "Chiara": "15.00"},
    )

    assert response.status_code == 201, response.text
    assert [
        (d["type"], d["amount"], d["contact_name"]) for d in await _drafts(client, marco)
    ] == [("transfer", "45.00", "Ame"), ("transfer", "15.00", "Chiara")]
    assert [(d["type"], d["amount"]) for d in await _drafts(client, ame)] == [
        ("expense", "45.00")
    ]
