"""The Shared Expense form when the user paid, split equally (issue #153,
ADR-0040), through the HTTP seam: Save writes ordinary Transactions — an
Expense for the user's own Share, a Transfer to each ticked Contact Wallet —
in one database transaction, and nothing else is stored.

Every test registers its own Account (emails prefixed `shared-`): the
database is shared for the whole session.
"""

from functools import partial
from io import BytesIO
from itertools import count

from httpx import AsyncClient
from openpyxl import load_workbook

import account_helpers
from account_helpers import Auth, register_person, transactions_on

_person = partial(register_person, prefix="shared")

_UNIQUE = count(1)


def unique(name: str) -> str:
    """`name` with a number of its own: a test may ask for two Wallets of
    the same kind, and names are unique per Account."""
    return f"{name} {next(_UNIQUE)}"


async def create_wallet(
    client: AsyncClient,
    auth: Auth,
    name: str,
    type: str = "checking",
    opening_balance: str = "0.00",
) -> int:
    """A Wallet, as its id. A Wallet of the user's own starts from an
    Opening Balance; a Contact Wallet takes none."""
    if type == "contact":
        return (await account_helpers.create_wallet(client, auth, name))["id"]
    response = await client.post(
        "/wallets",
        json={"name": name, "type": type, "opening_balance": opening_balance},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create_category(
    client: AsyncClient, auth: Auth, name: str, type: str = "expense"
) -> int:
    return (await account_helpers.create_category(client, auth, name, type=type))["id"]


async def wallet_balance(client: AsyncClient, auth: Auth, wallet_id: int) -> str:
    return (await account_helpers.wallet(client, auth, wallet_id))["balance"]


async def _dinner(client: AsyncClient, auth: Auth, **fields: object):
    """Save the form: 60.00 on 2026-12-01 for "Dinner", unless said
    otherwise."""
    payload = {
        "date": "2026-12-01",
        "amount": "60.00",
        "description": "Dinner",
        **fields,
    }
    return await client.post("/shared-expenses", json=payload, headers=auth)


async def _table(client: AsyncClient, auth: Auth, *names: str) -> tuple[int, list[int]]:
    """A Checking Wallet with 500.00 to pay from, and a Contact Wallet for
    each name."""
    paying = await create_wallet(client, auth, unique("Shared bank"), "checking", "500.00")
    contacts = [
        await create_wallet(client, auth, unique(f"Shared {name}"), "contact")
        for name in names
    ]
    return paying, contacts


def _rule(response) -> tuple:
    body = response.json()
    return response.status_code, body.get("code"), body.get("params")


async def test_save_writes_my_share_as_an_expense_and_a_transfer_to_each_contact(
    client: AsyncClient,
) -> None:
    ame = (await _person(client, "writes")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")
    food = await create_category(client, ame, unique("Shared food"))

    response = await _dinner(
        client,
        ame,
        wallet_id=paying,
        category_id=food,
        contact_wallet_ids=[chicca, marco],
    )

    assert response.status_code == 201, response.text
    written = response.json()["transactions"]
    assert [
        (
            t["type"],
            t["amount"],
            t["wallet_id"],
            t["source_wallet_id"],
            t["destination_wallet_id"],
            t["category_id"],
        )
        for t in written
    ] == [
        ("expense", "20.00", paying, None, None, food),
        ("transfer", "20.00", None, paying, chicca, None),
        ("transfer", "20.00", None, paying, marco, None),
    ]
    assert {(t["date"], t["description"]) for t in written} == {("2026-12-01", "Dinner")}
    # The ledger holds exactly those: the paying Wallet went down by the
    # full amount, each Contact Wallet shows what that person owes.
    assert {t["id"] for t in await transactions_on(client, ame, paying)} >= {
        t["id"] for t in written
    }
    assert await wallet_balance(client, ame, paying) == "440.00"
    assert await wallet_balance(client, ame, chicca) == "20.00"
    assert await wallet_balance(client, ame, marco) == "20.00"


async def test_not_included_writes_only_the_transfers(client: AsyncClient) -> None:
    ame = (await _person(client, "excluded")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")

    response = await _dinner(
        client, ame, wallet_id=paying, contact_wallet_ids=[chicca, marco], include_me=False
    )

    assert response.status_code == 201, response.text
    assert [(t["type"], t["amount"]) for t in response.json()["transactions"]] == [
        ("transfer", "30.00"),
        ("transfer", "30.00"),
    ]
    assert await wallet_balance(client, ame, paying) == "440.00"


async def test_leftover_cents_go_one_each_in_the_order_the_form_lists_the_people(
    client: AsyncClient,
) -> None:
    """100.00 among three is 33.33 each and one cent over: it goes to the
    first listed, the user. 0.05 among three is 0.01 each and two over.
    The form's preview is pinned to these same cases
    (`frontend/src/sharedExpenses.test.ts`): change one, change both."""
    ame = (await _person(client, "cents")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")

    hundred = await _dinner(
        client, ame, amount="100.00", wallet_id=paying, contact_wallet_ids=[marco, chicca]
    )
    assert [
        (t["amount"], t["destination_wallet_id"]) for t in hundred.json()["transactions"]
    ] == [("33.34", None), ("33.33", marco), ("33.33", chicca)]

    five_cents = await _dinner(
        client, ame, amount="0.05", wallet_id=paying, contact_wallet_ids=[marco, chicca]
    )
    assert [
        (t["amount"], t["destination_wallet_id"]) for t in five_cents.json()["transactions"]
    ] == [("0.02", None), ("0.02", marco), ("0.01", chicca)]

    without_me = await _dinner(
        client,
        ame,
        amount="0.05",
        wallet_id=paying,
        contact_wallet_ids=[marco, chicca],
        include_me=False,
    )
    assert [
        (t["amount"], t["destination_wallet_id"]) for t in without_me.json()["transactions"]
    ] == [("0.03", marco), ("0.02", chicca)]


async def test_a_split_that_cannot_be_made_is_refused_by_a_named_rule(
    client: AsyncClient,
) -> None:
    ame = (await _person(client, "refused")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")
    everyone = {"wallet_id": paying, "contact_wallet_ids": [chicca, marco]}

    too_small = await _dinner(client, ame, amount="0.02", **everyone)
    assert too_small.json()["detail"] == "The amount is too small to give everyone a cent"
    assert _rule(too_small) == (422, "shared_expense.amount_too_small", {})

    nobody = await _dinner(client, ame, wallet_id=paying, contact_wallet_ids=[])
    assert _rule(nobody) == (422, "shared_expense.no_contacts", {})

    no_wallet = await _dinner(client, ame, contact_wallet_ids=[chicca, marco])
    assert _rule(no_wallet) == (422, "paying_wallet.missing", {})

    from_a_contact = await _dinner(client, ame, wallet_id=chicca, contact_wallet_ids=[marco])
    assert _rule(from_a_contact) == (422, "paying_wallet.contact", {})

    other_bank = await create_wallet(client, ame, unique("Shared savings"))
    to_my_own = await _dinner(client, ame, wallet_id=paying, contact_wallet_ids=[other_bank])
    assert _rule(to_my_own) == (422, "shared_expense.not_a_contact", {})

    twice = await _dinner(client, ame, wallet_id=paying, contact_wallet_ids=[chicca, chicca])
    assert twice.status_code == 422

    # Nothing of a refused Save is in the ledger.
    assert await wallet_balance(client, ame, paying) == "500.00"
    assert await transactions_on(client, ame, chicca) == []


async def test_a_frozen_wallet_is_refused_and_nothing_is_written(client: AsyncClient) -> None:
    """All or nothing: Marco's Contact Wallet is frozen, so Chicca's
    Transfer and the user's Expense are not written either."""
    ame = (await _person(client, "frozen")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")
    frozen = await client.post(f"/wallets/{marco}/freeze", headers=ame)
    assert frozen.status_code == 200, frozen.text

    response = await _dinner(client, ame, wallet_id=paying, contact_wallet_ids=[chicca, marco])

    assert _rule(response) == (422, "wallet.frozen", {})
    assert await wallet_balance(client, ame, paying) == "500.00"
    assert await transactions_on(client, ame, chicca) == []


async def test_a_category_of_the_wrong_type_writes_nothing(client: AsyncClient) -> None:
    ame = (await _person(client, "income-category")).auth
    paying, (chicca,) = await _table(client, ame, "Chicca")
    salary = await create_category(client, ame, unique("Shared salary"), "income")

    response = await _dinner(
        client, ame, wallet_id=paying, category_id=salary, contact_wallet_ids=[chicca]
    )

    # The ledger's own rule names itself too, so the form says it in the
    # user's Language (issue #152).
    assert _rule(response) == (422, "transaction.category_type", {})
    assert await wallet_balance(client, ame, paying) == "500.00"


async def test_another_accounts_wallet_or_category_is_a_403(client: AsyncClient) -> None:
    ame = (await _person(client, "mine")).auth
    paying, (chicca,) = await _table(client, ame, "Chicca")
    other = (await _person(client, "theirs")).auth
    their_bank, (their_contact,) = await _table(client, other, "Ame")
    their_food = await create_category(client, other, unique("Shared their food"))

    for fields in (
        {"wallet_id": their_bank, "contact_wallet_ids": [chicca]},
        {"wallet_id": paying, "contact_wallet_ids": [chicca, their_contact]},
        {"wallet_id": paying, "contact_wallet_ids": [chicca], "category_id": their_food},
        {"wallet_id": paying, "contact_wallet_ids": [99_999_999]},
    ):
        response = await _dinner(client, ame, **fields)
        assert response.status_code == 403, (fields, response.text)

    assert await wallet_balance(client, ame, paying) == "500.00"
    assert (await _dinner(client, {}, wallet_id=paying, contact_wallet_ids=[chicca])).status_code == 401


async def test_a_cash_wallet_left_negative_carries_the_write_warning(
    client: AsyncClient,
) -> None:
    ame = (await _person(client, "cash")).auth
    cash = await create_wallet(client, ame, unique("Shared cash"), "cash", "10.00")
    chicca = await create_wallet(client, ame, unique("Shared Chicca"), "contact")

    response = await _dinner(client, ame, wallet_id=cash, contact_wallet_ids=[chicca])

    assert response.status_code == 201, response.text
    assert response.json()["warning"] is True

    bank, _ = await _table(client, ame)
    enough = await _dinner(client, ame, wallet_id=bank, contact_wallet_ids=[chicca])
    assert enough.json()["warning"] is False


async def test_the_transfers_remember_the_form_wrote_them_and_nothing_shows_it(
    client: AsyncClient,
) -> None:
    """The mark is internal (ADR-0040): a Transfer typed by hand does not
    carry it, the user's own Expense does not, and no column of an Export
    or a Backup says it."""
    ame = (await _person(client, "mark")).auth
    paying, (chicca,) = await _table(client, ame, "Chicca")

    written = (
        await _dinner(client, ame, wallet_id=paying, contact_wallet_ids=[chicca])
    ).json()["transactions"]
    by_hand = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "5.00",
            "date": "2026-12-01",
            "source_wallet_id": paying,
            "destination_wallet_id": chicca,
        },
        headers=ame,
    )

    assert [(t["type"], t["is_share"]) for t in written] == [
        ("expense", False),
        ("transfer", True),
    ]
    assert by_hand.json()["is_share"] is False
    ledger = {t["id"]: t["is_share"] for t in await transactions_on(client, ame, chicca)}
    assert ledger == {written[1]["id"]: True, by_hand.json()["id"]: False}

    for path in ("/transactions/export", "/backup/export"):
        download = await client.get(path, headers=ame)
        assert download.status_code == 200, download.text
        workbook = load_workbook(BytesIO(download.content))
        headers = [
            str(cell).lower()
            for sheet in workbook.worksheets
            for cell in next(sheet.iter_rows(values_only=True), ())
            if cell is not None
        ]
        assert headers and not [header for header in headers if "share" in header], path


async def test_the_written_transactions_are_edited_deleted_and_undone_like_any_other(
    client: AsyncClient,
) -> None:
    ame = (await _person(client, "ordinary")).auth
    paying, (chicca,) = await _table(client, ame, "Chicca")
    mine, theirs = (
        await _dinner(client, ame, wallet_id=paying, contact_wallet_ids=[chicca])
    ).json()["transactions"]

    edited = await client.patch(
        f"/transactions/{theirs['id']}", json={"amount": "25.00"}, headers=ame
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["is_share"] is True
    assert await wallet_balance(client, ame, chicca) == "25.00"

    assert (await client.delete(f"/transactions/{mine['id']}", headers=ame)).status_code == 200
    deleted = await client.delete(f"/transactions/{theirs['id']}", headers=ame)
    assert deleted.status_code == 200, deleted.text
    assert await wallet_balance(client, ame, paying) == "500.00"

    # Undo sends back the row the client kept: the Transfer comes back
    # still remembering the form wrote it. The read-only fields stay out,
    # as the web client's `undoTransaction` leaves them out (the mirror's
    # side state, issue #156, is the server's to say).
    kept = {
        key: value
        for key, value in edited.json().items()
        if key not in ("warning", "created_at", "mirror_role", "mirror_state")
    }
    undone = await client.post("/transactions/undo", json=kept, headers=ame)
    assert undone.status_code == 201, undone.text
    assert undone.json()["id"] == theirs["id"]
    assert undone.json()["is_share"] is True
    assert await wallet_balance(client, ame, chicca) == "25.00"

    # An older client sends no mark: the Transfer comes back as one typed
    # by hand. An Expense never carries it.
    await client.delete(f"/transactions/{theirs['id']}", headers=ame)
    unmarked = {key: value for key, value in kept.items() if key != "is_share"}
    assert (
        await client.post("/transactions/undo", json=unmarked, headers=ame)
    ).json()["is_share"] is False
    as_expense = {
        key: value for key, value in mine.items() if key not in ("warning", "created_at")
    }
    refused = await client.post(
        "/transactions/undo", json={**as_expense, "is_share": True}, headers=ame
    )
    assert refused.status_code == 422


# --- Typed Shares (issue #154) ---


async def test_typed_shares_are_written_as_typed(client: AsyncClient) -> None:
    ame = (await _person(client, "typed")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")
    food = await create_category(client, ame, unique("Shared typed food"))

    response = await _dinner(
        client,
        ame,
        wallet_id=paying,
        category_id=food,
        contact_wallet_ids=[chicca, marco],
        my_share="10.00",
        contact_shares=["35.50", "14.50"],
    )

    assert response.status_code == 201, response.text
    assert [
        (t["type"], t["amount"], t["destination_wallet_id"], t["category_id"], t["is_share"])
        for t in response.json()["transactions"]
    ] == [
        ("expense", "10.00", None, food, False),
        ("transfer", "35.50", chicca, None, True),
        ("transfer", "14.50", marco, None, True),
    ]
    assert await wallet_balance(client, ame, paying) == "440.00"
    assert await wallet_balance(client, ame, chicca) == "35.50"
    assert await wallet_balance(client, ame, marco) == "14.50"


async def test_typed_shares_without_mine_write_only_the_transfers(
    client: AsyncClient,
) -> None:
    """With Shares typed, the user is one of the people only when a Share
    of theirs is typed: `include_me` is the equal split's."""
    ame = (await _person(client, "typed-excluded")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")

    response = await _dinner(
        client,
        ame,
        wallet_id=paying,
        contact_wallet_ids=[chicca, marco],
        contact_shares=["40.00", "20.00"],
    )

    assert response.status_code == 201, response.text
    assert [(t["type"], t["amount"]) for t in response.json()["transactions"]] == [
        ("transfer", "40.00"),
        ("transfer", "20.00"),
    ]


async def test_typed_shares_that_do_not_sum_to_the_amount_are_refused(
    client: AsyncClient,
) -> None:
    ame = (await _person(client, "typed-sum")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")
    everyone = {"wallet_id": paying, "contact_wallet_ids": [chicca, marco]}

    short = await _dinner(
        client, ame, my_share="10.00", contact_shares=["35.50", "14.49"], **everyone
    )
    assert _rule(short) == (
        422,
        "shared_expense.shares_sum",
        {"sum": "59.99", "amount": "60.00"},
    )
    over = await _dinner(client, ame, contact_shares=["40.00", "20.01"], **everyone)
    assert _rule(over) == (
        422,
        "shared_expense.shares_sum",
        {"sum": "60.01", "amount": "60.00"},
    )

    # A Share per ticked Contact Wallet, each above zero; mine only beside
    # theirs.
    for malformed in (
        {"contact_shares": ["60.00"]},
        {"contact_shares": ["60.00", "0.00"]},
        {"contact_shares": ["30.005", "29.995"]},
        {"my_share": "60.00"},
    ):
        response = await _dinner(client, ame, **everyone, **malformed)
        assert response.status_code == 422, malformed

    assert await wallet_balance(client, ame, paying) == "500.00"
    assert await transactions_on(client, ame, chicca) == []


# --- A Contact Wallet paid (issue #154) ---


async def test_a_contact_wallet_that_paid_gets_one_expense_of_my_share(
    client: AsyncClient,
) -> None:
    """What other people owe the one who paid is not the user's to record:
    the one Transaction is an Expense of the user's Share on the Contact
    Wallet, whose Balance goes down by it."""
    ame = (await _person(client, "contact-paid")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")
    food = await create_category(client, ame, unique("Shared paid food"))

    response = await _dinner(
        client, ame, amount="20.00", paid_by_wallet_id=marco, category_id=food
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["warning"] is False
    assert [
        (
            t["type"],
            t["amount"],
            t["wallet_id"],
            t["category_id"],
            t["date"],
            t["description"],
            t["is_share"],
        )
        for t in body["transactions"]
    ] == [("expense", "20.00", marco, food, "2026-12-01", "Dinner", False)]
    assert [t["id"] for t in await transactions_on(client, ame, marco)] == [
        body["transactions"][0]["id"]
    ]
    assert await wallet_balance(client, ame, marco) == "-20.00"
    assert await wallet_balance(client, ame, paying) == "500.00"
    assert await transactions_on(client, ame, chicca) == []


async def test_a_payer_that_cannot_have_paid_is_refused(client: AsyncClient) -> None:
    ame = (await _person(client, "payer-refused")).auth
    other = (await _person(client, "payer-other")).auth
    paying, (chicca, marco) = await _table(client, ame, "Chicca", "Marco")
    _, (theirs,) = await _table(client, other, "Chicca")

    my_own = await _dinner(client, ame, amount="20.00", paid_by_wallet_id=paying)
    assert _rule(my_own) == (422, "shared_expense.payer_not_contact", {})

    foreign = await _dinner(client, ame, amount="20.00", paid_by_wallet_id=theirs)
    assert foreign.status_code == 403

    # Only my Share is asked: a paying Wallet, other people or typed Shares
    # beside a Contact Wallet that paid are a malformed request.
    for extra in (
        {"wallet_id": paying},
        {"contact_wallet_ids": [chicca]},
        {"my_share": "10.00"},
    ):
        response = await _dinner(client, ame, amount="20.00", paid_by_wallet_id=marco, **extra)
        assert response.status_code == 422, extra

    income = await create_category(client, ame, unique("Shared paid salary"), "income")
    wrong_category = await _dinner(
        client, ame, amount="20.00", paid_by_wallet_id=marco, category_id=income
    )
    assert wrong_category.status_code == 422

    frozen = await client.post(f"/wallets/{marco}/freeze", headers=ame)
    assert frozen.status_code == 200, frozen.text
    refused = await _dinner(client, ame, amount="20.00", paid_by_wallet_id=marco)
    assert _rule(refused) == (422, "wallet.frozen", {})
    assert await transactions_on(client, ame, marco) == []
