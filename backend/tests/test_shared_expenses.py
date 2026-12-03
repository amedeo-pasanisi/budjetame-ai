"""Shared Expenses through the HTTP seam (issue #141, ADR-0039): one paid
by its author, split equally.

Every test registers its own Accounts and drives the rules with two or more
of them signed in on the same client: the author, whose own Transactions
exist on Save, and the others, who only ever receive a Draft Transaction.
Emails are prefixed `shared-` and unique per test: the database is shared
for the whole session.
"""

from datetime import datetime
from decimal import Decimal
from io import BytesIO

from httpx import AsyncClient
from openpyxl import load_workbook

from app.dates import ROME

Auth = dict[str, str]


async def _register(client: AsyncClient, name: str) -> Auth:
    """A fresh Account, as its Authorization header."""
    response = await client.post(
        "/auth/register",
        json={"email": f"shared-{name}@example.com", "password": "hunter2-hunter2"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_group(client: AsyncClient, auth: Auth, me: str = "Ame") -> dict:
    response = await client.post(
        "/groups", json={"name": "Sardinia", "member_name": me}, headers=auth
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


async def _category(client: AsyncClient, auth: Auth, name: str) -> int:
    response = await client.post(
        "/categories",
        json={"name": name, "type": "expense", "color": "#ef4444"},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _balances(client: AsyncClient, auth: Auth) -> dict[str, Decimal]:
    response = await client.get("/wallets", headers=auth)
    assert response.status_code == 200
    return {wallet["name"]: Decimal(wallet["balance"]) for wallet in response.json()}


async def _net_worth(client: AsyncClient, auth: Auth) -> Decimal:
    response = await client.get("/dashboard/summary", headers=auth)
    assert response.status_code == 200, response.text
    return Decimal(response.json()["net_worth"])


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
    (nobody's), in that Member order. Returns Ame, Marco and the Group as
    Ame sees it."""
    ame = await _register(client, f"{topic}-ame")
    marco = await _register(client, f"{topic}-marco")
    group = await _create_group(client, ame)
    await _add_member(client, ame, group["id"], "Marco")
    group = await _add_member(client, ame, group["id"], "Chiara")
    await _join(client, marco, group, "Marco")
    return ame, marco, await _read_group(client, ame, group["id"])


async def _enter(
    client: AsyncClient,
    auth: Auth,
    group: dict,
    *,
    amount: str,
    members: list[str],
    wallet_id: int | None,
    category_id: int | None = None,
    payer: str = "Ame",
    date: str = "2026-12-01",
    description: str = "Dinner",
):
    return await client.post(
        f"/groups/{group['id']}/shared-expenses",
        json={
            "date": date,
            "amount": amount,
            "description": description,
            "payer_member_id": _member(group, payer)["id"],
            "member_ids": [_member(group, name)["id"] for name in members],
            "wallet_id": wallet_id,
            "category_id": category_id,
        },
        headers=auth,
    )


def _shares(group: dict, shared_expense: dict) -> dict[str, str]:
    names = {member["id"]: member["name"] for member in group["members"]}
    return {names[share["member_id"]]: share["amount"] for share in shared_expense["shares"]}


async def test_the_group_page_lists_a_shared_expense_with_its_payer_shares_and_author(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "list")
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    response = await _enter(
        client, ame, group, amount="60.00", members=["Ame", "Marco", "Chiara"], wallet_id=bank
    )

    assert response.status_code == 201, response.text
    for auth in (ame, marco):
        page = await _read_group(client, auth, group["id"])
        (entry,) = page["shared_expenses"]
        assert (entry["date"], entry["amount"], entry["description"]) == (
            "2026-12-01",
            "60.00",
            "Dinner",
        )
        assert entry["payer_member_id"] == _member(group, "Ame")["id"]
        assert entry["entered_by_member_id"] == _member(group, "Ame")["id"]
        assert _shares(page, entry) == {"Ame": "20.00", "Marco": "20.00", "Chiara": "20.00"}
        # People are Members here, never Accounts (ADR-0037).
        assert set(entry) == {
            "id",
            "date",
            "amount",
            "description",
            "payer_member_id",
            "entered_by_member_id",
            "changed_by_member_id",
            "shares",
            "sides",
        }
        assert "account" not in str(page) and "@" not in str(page)


async def test_an_equal_split_gives_the_leftover_cents_one_each_in_member_order(
    client: AsyncClient,
) -> None:
    ame, _marco, group = await _trio(client, "split")
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    # Ticked in another order: the Member order decides, not the form.
    hundred = await _enter(
        client, ame, group, amount="100.00", members=["Chiara", "Marco", "Ame"], wallet_id=bank
    )
    five_cents = await _enter(
        client,
        ame,
        group,
        amount="0.05",
        members=["Chiara", "Marco"],
        wallet_id=bank,
        date="2026-12-02",
    )

    assert hundred.status_code == 201 and five_cents.status_code == 201
    page = five_cents.json()
    newest, oldest = page["shared_expenses"]
    assert _shares(page, oldest) == {"Ame": "33.34", "Marco": "33.33", "Chiara": "33.33"}
    assert _shares(page, newest) == {"Marco": "0.03", "Chiara": "0.02"}


async def test_on_save_my_own_transactions_exist_and_only_my_share_is_spent(
    client: AsyncClient,
) -> None:
    ame, _marco, group = await _trio(client, "own")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    food = await _category(client, ame, "Food")
    net_worth_before = await _net_worth(client, ame)
    budget_before = (await client.get("/dashboard/budget", headers=ame)).json()
    today = datetime.now(ROME).strftime("%Y-%m-%d")

    response = await _enter(
        client,
        ame,
        group,
        amount="100.00",
        members=["Ame", "Marco", "Chiara"],
        wallet_id=bank,
        category_id=food,
        date=today,
    )

    assert response.status_code == 201, response.text
    shared_expense_id = response.json()["shared_expenses"][0]["id"]
    assert await _balances(client, ame) == {
        "Bank": Decimal("400.00"),
        "Marco": Decimal("33.33"),
        "Chiara": Decimal("33.33"),
    }
    # Only my own Share left my Net Worth and my Budget: the rest is owed to me.
    assert await _net_worth(client, ame) == net_worth_before - Decimal("33.34")
    budget_after = (await client.get("/dashboard/budget", headers=ame)).json()
    assert Decimal(budget_after["spendable_today"]) == Decimal(
        budget_before["spendable_today"]
    ) - Decimal("33.34")
    rows = sorted(
        (
            t["type"],
            t["amount"],
            t["destination_wallet_id"] or 0,
            t["source_wallet_id"],
            t["wallet_id"],
            t["category_id"],
            t["date"],
            t["description"],
            t["shared_expense_id"],
        )
        for t in await _transactions_on(client, ame, bank)
        if t["type"] != "opening_balance"
    )
    marco_wallet = _member(group, "Marco")["wallet_id"]
    chiara_wallet = _member(group, "Chiara")["wallet_id"]
    assert marco_wallet < chiara_wallet
    assert rows == [
        ("expense", "33.34", 0, None, bank, food, today, "Dinner", shared_expense_id),
        ("transfer", "33.33", marco_wallet, bank, None, None, today, "Dinner", shared_expense_id),
        ("transfer", "33.33", chiara_wallet, bank, None, None, today, "Dinner", shared_expense_id),
    ]


async def test_paying_for_others_only_is_transfers_and_no_expense_of_mine(
    client: AsyncClient,
) -> None:
    ame, _marco, group = await _trio(client, "others")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    net_worth_before = await _net_worth(client, ame)

    response = await _enter(
        client, ame, group, amount="50.00", members=["Marco", "Chiara"], wallet_id=bank
    )

    assert response.status_code == 201, response.text
    assert await _net_worth(client, ame) == net_worth_before
    assert await _balances(client, ame) == {
        "Bank": Decimal("450.00"),
        "Marco": Decimal("25.00"),
        "Chiara": Decimal("25.00"),
    }
    types = [t["type"] for t in await _transactions_on(client, ame, bank)]
    assert sorted(types) == ["opening_balance", "transfer", "transfer"]


async def test_every_other_account_it_was_for_gets_one_draft_on_the_payers_contact_wallet(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "draft")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    food = await _category(client, ame, "Food")

    response = await _enter(
        client,
        ame,
        group,
        amount="100.00",
        members=["Ame", "Marco", "Chiara"],
        wallet_id=bank,
        category_id=food,
    )

    shared_expense_id = response.json()["shared_expenses"][0]["id"]
    marcos_group = await _read_group(client, marco, group["id"])
    (draft,) = await _drafts(client, marco)
    assert {key: draft[key] for key in draft if key not in ("id", "created_at")} == {
        "type": "expense",
        "amount": "33.33",
        "date": "2026-12-01",
        "description": "Dinner",
        "wallet_id": _member(marcos_group, "Ame")["wallet_id"],
        "source_wallet_id": None,
        "destination_wallet_id": None,
        # Category, Recurring link and the author's Wallet do not travel.
        "category_id": None,
        "recurring_cost_id": None,
        "recurring_income_id": None,
        "origin": "shared_expense",
        "shared_expense_id": shared_expense_id,
        "bundle_key": f"shared-expense:{shared_expense_id}",
        "purpose": "new",
        "group_id": group["id"],
        "group_name": "Sardinia",
        "entered_by": "Ame",
        "changed_by": "Ame",
        "contact_member_id": _member(group, "Ame")["id"],
        "contact_name": "Ame",
        # Only a mirrored Draft has a Wallet of mine to pick (issue #146).
        "own_wallet_field": None,
    }
    # The author's own side needs no Approve: nothing is pending for them.
    assert await _drafts(client, ame) == []


async def test_a_member_it_was_not_for_receives_nothing(client: AsyncClient) -> None:
    ame, marco, group = await _trio(client, "notfor")
    bank = await _wallet(client, ame, "Bank", opening="500.00")

    response = await _enter(
        client, ame, group, amount="40.00", members=["Ame", "Chiara"], wallet_id=bank
    )

    assert response.status_code == 201, response.text
    assert await _drafts(client, marco) == []
    assert await _balances(client, marco) == {
        "Ame": Decimal("0.00"),
        "Chiara": Decimal("0.00"),
    }


async def test_a_refused_shared_expense_writes_nothing_for_anyone(
    client: AsyncClient,
) -> None:
    ame, marco, group = await _trio(client, "refused")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    frozen = await _wallet(client, ame, "Old")
    assert (await client.post(f"/wallets/{frozen}/freeze", headers=ame)).status_code == 200
    everyone = ["Ame", "Marco", "Chiara"]
    marcos_bank = await _wallet(client, marco, "Marco Bank")
    other_group = await _add_member(
        client, marco, (await _create_group(client, marco, me="Marco"))["id"], "Zoe"
    )

    async def refused(status: int, detail: str, **overrides: object) -> None:
        fields: dict = {"amount": "30.00", "members": everyone, "wallet_id": bank}
        fields.update(overrides)
        response = await _enter(client, ame, group, **fields)
        assert (response.status_code, response.json()["detail"]) == (status, detail)

    await refused(422, "Choose the Wallet you paid with", wallet_id=None)
    await refused(422, "Frozen Wallets are read-only", wallet_id=frozen)
    await refused(
        422,
        "The paying Wallet must be one of your own, not a Contact Wallet",
        wallet_id=_member(group, "Marco")["wallet_id"],
    )
    await refused(403, "Wallet or Category not found", wallet_id=marcos_bank)
    await refused(
        422, "The amount is too small to give every Member a Share", amount="0.02"
    )
    # A Member of another Group is as absent as one that does not exist.
    response = await client.post(
        f"/groups/{group['id']}/shared-expenses",
        json={
            "date": "2026-12-01",
            "amount": "30.00",
            "description": "Dinner",
            "payer_member_id": _member(group, "Ame")["id"],
            "member_ids": [_member(other_group, "Zoe")["id"]],
            "wallet_id": bank,
        },
        headers=ame,
    )
    assert (response.status_code, response.json()["detail"]) == (403, "Member not found")

    assert (await _read_group(client, ame, group["id"]))["shared_expenses"] == []
    assert await _drafts(client, marco) == []
    assert (await _balances(client, ame))["Bank"] == Decimal("500.00")


async def test_a_malformed_shared_expense_is_a_validation_error(client: AsyncClient) -> None:
    ame, _marco, group = await _trio(client, "malformed")
    bank = await _wallet(client, ame, "Bank")
    me = _member(group, "Ame")["id"]
    good = {
        "date": "2026-12-01",
        "amount": "30.00",
        "description": "Dinner",
        "payer_member_id": me,
        "member_ids": [me],
        "wallet_id": bank,
    }

    for change in (
        {"amount": "0"},
        {"amount": "10.005"},
        {"date": "2026-13-01"},
        {"description": "  "},
        {"member_ids": []},
        {"member_ids": [me, me]},
    ):
        response = await client.post(
            f"/groups/{group['id']}/shared-expenses", json={**good, **change}, headers=ame
        )
        assert response.status_code == 422, change


async def test_an_account_outside_the_group_cannot_enter_a_shared_expense(
    client: AsyncClient,
) -> None:
    ame, _marco, group = await _trio(client, "outside")
    stranger = await _register(client, "outside-stranger")
    bank = await _wallet(client, stranger, "Bank")

    response = await _enter(
        client, stranger, group, amount="30.00", members=["Ame"], wallet_id=bank
    )

    assert (response.status_code, response.json()["detail"]) == (403, "Group not found")
    assert (await _read_group(client, ame, group["id"]))["shared_expenses"] == []


async def test_i_must_say_which_contact_wallet_a_member_is_before_splitting_with_them(
    client: AsyncClient,
) -> None:
    """Marco added a Member named like one of my Contact Wallets: until I
    answer "same person?", my Transfer for their Share has no Wallet."""
    ame, marco, group = await _trio(client, "unresolved")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    await _wallet(client, ame, "Luca", type="contact")
    await _add_member(client, marco, group["id"], "Luca")
    group = await _read_group(client, ame, group["id"])
    assert _member(group, "Luca")["wallet_id"] is None

    response = await _enter(
        client, ame, group, amount="30.00", members=["Ame", "Luca"], wallet_id=bank
    )

    assert (response.status_code, response.json()["detail"]) == (
        422,
        "Say which of your Contact Wallets Luca is before splitting with them",
    )
    assert (await _balances(client, ame))["Bank"] == Decimal("500.00")


# --- The Draft another Account receives ------------------------------------


async def _dinner(client: AsyncClient, topic: str) -> tuple[Auth, Auth, dict, dict]:
    """Ame paid €100 for the three of them; Marco holds the Draft for his
    €33.33. Returns Ame, Marco, the Group as Marco sees it and the Draft."""
    ame, marco, group = await _trio(client, topic)
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    response = await _enter(
        client, ame, group, amount="100.00", members=["Ame", "Marco", "Chiara"], wallet_id=bank
    )
    assert response.status_code == 201, response.text
    (draft,) = await _drafts(client, marco)
    return ame, marco, await _read_group(client, marco, group["id"]), draft


def _sheet_cells(content: bytes) -> dict[str, list[list[str]]]:
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    try:
        return {
            name: [
                ["" if cell is None else str(cell) for cell in row]
                for row in workbook[name].iter_rows(values_only=True)
            ]
            for name in workbook.sheetnames
            if name != "Metadata"  # exported_at differs
        }
    finally:
        workbook.close()


async def _derived_reads(client: AsyncClient, auth: Auth) -> dict:
    """Everything a Draft must not move: Balances, Net Worth and the
    month's figures, the Budget, the Export and the Backup."""
    return {
        "balances": await _balances(client, auth),
        "summary": (await client.get("/dashboard/summary", headers=auth)).json(),
        "budget": (await client.get("/dashboard/budget", headers=auth)).json(),
        "export": _sheet_cells(
            (await client.get("/transactions/export", headers=auth)).content
        ),
        "backup": _sheet_cells((await client.get("/backup/export", headers=auth)).content),
    }


async def test_a_draft_from_a_shared_expense_counts_for_nothing(client: AsyncClient) -> None:
    ame, marco, group = await _trio(client, "nothing")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    await _wallet(client, marco, "Marco Bank", opening="80.00")
    before = await _derived_reads(client, marco)
    today = datetime.now(ROME).strftime("%Y-%m-%d")

    response = await _enter(
        client,
        ame,
        group,
        amount="100.00",
        members=["Ame", "Marco", "Chiara"],
        wallet_id=bank,
        date=today,
        description="never counted",
    )

    assert response.status_code == 201, response.text
    assert len(await _drafts(client, marco)) == 1
    after = await _derived_reads(client, marco)
    assert after == before
    assert "never counted" not in str(after)


async def test_a_draft_from_a_shared_expense_cannot_be_discarded(client: AsyncClient) -> None:
    _ame, marco, _group, draft = await _dinner(client, "discard")

    response = await client.delete(f"/draft-transactions/{draft['id']}", headers=marco)

    assert (response.status_code, response.json()["detail"]) == (
        422,
        "A Draft that came from another person cannot be discarded: "
        "ask them to correct or delete what they entered",
    )
    assert [d["id"] for d in await _drafts(client, marco)] == [draft["id"]]


async def test_only_the_category_of_a_draft_from_a_shared_expense_can_be_set(
    client: AsyncClient,
) -> None:
    _ame, marco, group, draft = await _dinner(client, "edit")
    other_wallet = await _wallet(client, marco, "Marco Bank")
    food = await _category(client, marco, "Food")
    url = f"/draft-transactions/{draft['id']}"

    for change in (
        {"amount": "1.00"},
        {"date": "2026-11-30"},
        {"wallet_id": other_wallet},
        {"wallet_id": None},
        {"type": "transfer"},
        {"destination_wallet_id": other_wallet},
        {"description": "Lunch"},
    ):
        response = await client.patch(url, json=change, headers=marco)
        assert (response.status_code, response.json()["detail"]) == (
            422,
            "A Draft that came from a Shared Expense keeps its amount, date and "
            "Wallet: only its Category can be set",
        ), change

    # The form sends every field back: the unchanged ones are no edit.
    response = await client.patch(
        url,
        json={
            "type": "expense",
            "amount": "33.33",
            "date": "2026-12-01",
            "wallet_id": _member(group, "Ame")["wallet_id"],
            "description": "Dinner",
            "category_id": food,
        },
        headers=marco,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {**draft, "category_id": food}
    assert await _drafts(client, marco) == [{**draft, "category_id": food}]


async def test_approving_creates_the_transaction_on_the_payers_contact_wallet(
    client: AsyncClient,
) -> None:
    _ame, marco, group, draft = await _dinner(client, "approve")
    food = await _category(client, marco, "Food")
    ames_wallet = _member(group, "Ame")["wallet_id"]
    await client.patch(
        f"/draft-transactions/{draft['id']}", json={"category_id": food}, headers=marco
    )

    response = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)

    assert response.status_code == 201, response.text
    assert await _drafts(client, marco) == []
    (transaction,) = await _transactions_on(client, marco, ames_wallet)
    assert transaction["id"] == response.json()["id"]
    assert (
        transaction["type"],
        transaction["amount"],
        transaction["date"],
        transaction["description"],
        transaction["wallet_id"],
        transaction["category_id"],
        transaction["shared_expense_id"],
    ) == ("expense", "33.33", "2026-12-01", "Dinner", ames_wallet, food, draft["shared_expense_id"])
    # I owe Ame my Share: that is her Contact Wallet's Balance.
    assert (await _balances(client, marco))["Ame"] == Decimal("-33.33")
    # A second Approve finds no Draft and writes nothing.
    again = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
    assert again.status_code == 403
    assert len(await _transactions_on(client, marco, ames_wallet)) == 1


async def test_approving_through_the_form_cannot_change_what_the_shared_expense_fixed(
    client: AsyncClient,
) -> None:
    _ame, marco, group, draft = await _dinner(client, "approve-form")
    food = await _category(client, marco, "Food")
    other_wallet = await _wallet(client, marco, "Marco Bank")
    ames_wallet = _member(group, "Ame")["wallet_id"]
    url = f"/draft-transactions/{draft['id']}/approve"
    sent = {
        "type": "expense",
        "amount": "33.33",
        "date": "2026-12-01",
        "wallet_id": ames_wallet,
        "category_id": food,
        "description": "Dinner",
    }

    for change in ({"amount": "3.33"}, {"date": "2026-12-02"}, {"wallet_id": other_wallet}):
        response = await client.post(url, json={**sent, **change}, headers=marco)
        assert (response.status_code, response.json()["detail"]) == (
            422,
            "A Draft that came from a Shared Expense keeps its amount, date and "
            "Wallet: only its Category can be set",
        ), change
    assert len(await _drafts(client, marco)) == 1

    response = await client.post(url, json=sent, headers=marco)

    assert response.status_code == 201, response.text
    assert response.json()["category_id"] == food
    assert response.json()["shared_expense_id"] == draft["shared_expense_id"]
    assert (await _balances(client, marco))["Ame"] == Decimal("-33.33")


async def test_an_ordinary_draft_keeps_its_discard_and_says_it_is_the_assistants(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "assistant-draft")
    created = await client.post(
        "/draft-transactions", json={"type": "expense", "amount": "5.00"}, headers=ame
    )
    assert created.status_code == 201
    draft = created.json()
    assert (
        draft["origin"],
        draft["shared_expense_id"],
        draft["bundle_key"],
        draft["purpose"],
        draft["entered_by"],
    ) == ("assistant", None, None, None, None)

    response = await client.delete(f"/draft-transactions/{draft['id']}", headers=ame)

    assert response.status_code == 204


async def test_a_draft_waits_for_my_answer_about_who_the_payer_is(
    client: AsyncClient,
) -> None:
    """I already had a Contact Wallet named like the Member who paid and
    have not said yet whether it is the same person: the Draft exists with
    no Wallet, cannot be Approved, and takes the Wallet when I answer."""
    ame = await _register(client, "waits-ame")
    marco = await _register(client, "waits-marco")
    group = await _add_member(
        client, ame, (await _create_group(client, ame))["id"], "Marco"
    )
    old_ame = await _wallet(client, marco, "Ame", type="contact")
    marcos_group = await _join(client, marco, group, "Marco")
    assert _member(marcos_group, "Ame")["wallet_id"] is None
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    group = await _read_group(client, ame, group["id"])

    entered = await _enter(
        client, ame, group, amount="50.00", members=["Ame", "Marco"], wallet_id=bank
    )

    assert entered.status_code == 201, entered.text
    (draft,) = await _drafts(client, marco)
    assert (draft["amount"], draft["wallet_id"]) == ("25.00", None)
    refused = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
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
    assert draft["wallet_id"] == old_ame
    approved = await client.post(f"/draft-transactions/{draft['id']}/approve", headers=marco)
    assert approved.status_code == 201, approved.text
    assert (await _balances(client, marco))["Ame"] == Decimal("-25.00")


async def test_a_draft_takes_its_wallet_when_i_open_the_group_and_meet_the_payer(
    client: AsyncClient,
) -> None:
    """Zoe joined after I last opened the Group, so I have no Contact Wallet
    for her yet: another Account's write never creates one in my ledger.
    Her Shared Expense still reaches me, and the Draft gets its Wallet the
    moment I open the Group."""
    ame = await _register(client, "meet-ame")
    zoe = await _register(client, "meet-zoe")
    group = await _create_group(client, ame)
    joined = await client.post(
        f"/invitations/{group['invitation_token']}/join", json={"name": "Zoe"}, headers=zoe
    )
    assert joined.status_code == 200, joined.text
    zoes_group = joined.json()
    bank = await _wallet(client, zoe, "Zoe Bank", opening="500.00")

    entered = await _enter(
        client, zoe, zoes_group, amount="50.00", members=["Ame", "Zoe"], wallet_id=bank,
        payer="Zoe",
    )

    assert entered.status_code == 201, entered.text
    (draft,) = await _drafts(client, ame)
    assert draft["wallet_id"] is None
    assert await _balances(client, ame) == {}

    opened = await _read_group(client, ame, group["id"])

    (draft,) = await _drafts(client, ame)
    assert draft["wallet_id"] == _member(opened, "Zoe")["wallet_id"] is not None


async def test_a_member_with_a_share_or_a_payment_cannot_be_removed(
    client: AsyncClient,
) -> None:
    ame, _marco, group = await _trio(client, "remove")
    group = await _add_member(client, ame, group["id"], "Dario")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    entered = await _enter(
        client, ame, group, amount="30.00", members=["Ame", "Chiara"], wallet_id=bank
    )
    assert entered.status_code == 201, entered.text

    with_a_share = await client.delete(
        f"/groups/{group['id']}/members/{_member(group, 'Chiara')['id']}", headers=ame
    )
    without = await client.delete(
        f"/groups/{group['id']}/members/{_member(group, 'Dario')['id']}", headers=ame
    )

    assert (with_a_share.status_code, with_a_share.json()["detail"]) == (
        422,
        "A Member with a Share or a payment in a Shared Expense cannot be removed",
    )
    assert without.status_code == 204
    names = [m["name"] for m in (await _read_group(client, ame, group["id"]))["members"]]
    assert names == ["Ame", "Marco", "Chiara"]


# --- A Restore (issue #150) ---------------------------------------------------

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _backup_and_restore(client: AsyncClient, auth: Auth) -> None:
    backup = await client.get("/backup/export", headers=auth)
    assert backup.status_code == 200
    restored = await client.post(
        "/backup/restore", files={"file": ("backup.xlsx", backup.content, XLSX)}, headers=auth
    )
    assert restored.status_code == 200, restored.text


async def test_a_restore_leaves_the_shared_expense_and_my_pending_draft_in_place(
    client: AsyncClient,
) -> None:
    """A Restore replaces my own data and nothing shared: the Shared
    Expense stays, and the Draft it gave me stays pending — on the restored
    Contact Wallet of the payer, since my old Wallets are gone."""
    ame, marco, group, draft = await _dinner(client, "restore-draft")
    old_wallet = draft["wallet_id"]

    await _backup_and_restore(client, marco)

    page = await _read_group(client, marco, group["id"])
    assert [entry["description"] for entry in page["shared_expenses"]] == ["Dinner"]
    (kept,) = await _drafts(client, marco)
    assert (kept["id"], kept["amount"], kept["shared_expense_id"]) == (
        draft["id"],
        "33.33",
        draft["shared_expense_id"],
    )
    assert kept["wallet_id"] == _member(page, "Ame")["wallet_id"] != old_wallet
    approved = await client.post(f"/draft-transactions/{kept['id']}/approve", headers=marco)
    assert approved.status_code == 201, approved.text
    # The shared record is as it was; only my side moved, by my own Approve
    # (issue #144).
    (before,) = page["shared_expenses"]
    (after,) = (await _read_group(client, ame, group["id"]))["shared_expenses"]
    marco_id = _member(page, "Marco")["id"]
    assert {**after, "sides": None} == {**before, "sides": None}
    assert {side["member_id"]: side["state"] for side in before["sides"]}[marco_id] == "pending"
    assert {side["member_id"]: side["state"] for side in after["sides"]}[marco_id] == "approved"


async def test_restored_transactions_no_longer_remember_their_shared_expense(
    client: AsyncClient,
) -> None:
    ame, _marco, group = await _trio(client, "restore-own")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    entered = await _enter(
        client, ame, group, amount="60.00", members=["Ame", "Marco", "Chiara"], wallet_id=bank
    )
    assert entered.status_code == 201, entered.text
    backup = _sheet_cells((await client.get("/backup/export", headers=ame)).content)
    assert "shared" not in str(backup).lower()

    await _backup_and_restore(client, ame)

    balances = await _balances(client, ame)
    assert balances == {
        "Bank": Decimal("440.00"),
        "Marco": Decimal("20.00"),
        "Chiara": Decimal("20.00"),
    }
    wallets = (await client.get("/wallets", headers=ame)).json()
    new_bank = next(wallet["id"] for wallet in wallets if wallet["name"] == "Bank")
    rows = await _transactions_on(client, ame, new_bank)
    assert len(rows) == 4
    assert {row["shared_expense_id"] for row in rows} == {None}
    page = await _read_group(client, ame, group["id"])
    assert [entry["amount"] for entry in page["shared_expenses"]] == ["60.00"]
