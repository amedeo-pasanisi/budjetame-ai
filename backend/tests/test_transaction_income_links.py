"""Linking an Income — or a Transfer from a Contact Wallet — to a Recurring
Income — issues #61, ADR-0027, through the HTTP seam.

The mirror of the Recurring Cost link (issue #57, ADR-0011): an Income may
carry an optional Recurring Income link that pins exactly one Occurrence —
the oldest Unpaid one at link time (future Occurrences included when nothing
earlier is Unpaid — receiving ahead). The pin is stored, never recomputed:
later edits to the Transaction's date don't reassign it. Unlinking or
deleting the linked Income frees the Occurrence; deleting the Recurring
Income severs the link (the Income survives as an ordinary one). Expense
never carries the link; a Transfer carries it only when its source is a
Contact Wallet and its destination is not (ADR-0027: money in from a tracked
person); a Transaction is one type, so at most one link per Transaction. The
recurring-incomes list exposes the next Unpaid Occurrence date per income —
what the form's picker shows.

Hand-worked expected dates use a far-future start date (2030-03-01, monthly),
so the Occurrence sequence is stable regardless of when the suite runs.
"""

from datetime import date

from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.db import create_db_engine
from app.models import RecurringIncome, Wallet, WalletType

from account_helpers import register_person
from conftest import (
    SEED_EMAIL,
    SEED_PASSWORD,
    delete_account,
    insert_foreign_account,
)


async def _login(client: AsyncClient) -> str:
    response = await client.post(
        "/auth/login", json={"email": SEED_EMAIL, "password": SEED_PASSWORD}
    )
    assert response.status_code == 200
    return response.json()["access_token"]


async def _fresh(client: AsyncClient) -> str:
    """The token of a fresh Account. A link entry names a definition by id
    alone and its kind follows from the Transaction (ADR-0041), and the two
    kinds number their definitions apart: only an Account with definitions
    of one kind is sure that an id of the wrong kind names nothing of the
    fitting one."""
    person = await register_person(client, "kind", prefix="income-links")
    return person.auth["Authorization"].removeprefix("Bearer ")


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_wallet(
    client: AsyncClient, token: str, name: str, type: str = "checking"
) -> int:
    response = await client.post(
        "/wallets", json={"name": name, "type": type}, headers=_auth(token)
    )
    assert response.status_code == 201
    return response.json()["id"]


async def _create_income(
    client: AsyncClient, token: str, **overrides: object
) -> int:
    """A monthly Recurring Income starting 2030-03-01; tests override what
    they exercise. The Occurrences are 2030-03-01, 2030-04-01, 2030-05-01,
    ..."""
    payload: dict[str, object] = {
        "name": "Salary",
        "amount": "2100.00",
        "interval_value": 1,
        "interval_unit": "months",
        "start_date": "2030-03-01",
    }
    payload.update(overrides)
    response = await client.post(
        "/recurring-incomes", json=payload, headers=_auth(token)
    )
    assert response.status_code == 201
    return response.json()["id"]


async def _create_linked_income(
    client: AsyncClient,
    token: str,
    wallet_id: int,
    income_id: int,
    *,
    amount: str = "10.00",
    date: str = "2030-02-15",
) -> dict:
    """An Income linked to `income_id`, asserting the create succeeded."""
    response = await client.post(
        "/transactions",
        json={
            "type": "income",
            "amount": amount,
            "date": date,
            "wallet_id": wallet_id,
            "links": [{"definition_id": income_id}],
        },
        headers=_auth(token),
    )
    assert response.status_code == 201
    return response.json()


async def _linked_pay(
    client: AsyncClient,
    token: str,
    wallet_id: int,
    income_id: int,
) -> str:
    """The Occurrence a new linked Income pays right now."""
    body = await _create_linked_income(client, token, wallet_id, income_id)
    assert body["links"][0]["occurrence_date"] is not None
    return body["links"][0]["occurrence_date"]


async def test_linked_income_pays_the_oldest_unpaid_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Link Wallet")
    income_id = await _create_income(client, token, name="Inc Link Salary")

    # Each new link pays the oldest Unpaid Occurrence: the sequence is
    # consumed in order, 2030-03-01, 2030-04-01, 2030-05-01.
    first = await _create_linked_income(client, token, wallet_id, income_id)
    assert [link["definition_id"] for link in first["links"]] == [income_id]
    assert first["links"][0]["occurrence_date"] == "2030-03-01"
    second = await _create_linked_income(client, token, wallet_id, income_id)
    assert second["links"][0]["occurrence_date"] == "2030-04-01"
    third = await _create_linked_income(client, token, wallet_id, income_id)
    assert third["links"][0]["occurrence_date"] == "2030-05-01"


async def test_link_receives_ahead_of_the_transaction_date(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Ahead Wallet")
    income_id = await _create_income(client, token, name="Inc Ahead Salary")

    # The Income is dated before the first Occurrence (receiving early): the
    # link still pays the oldest Unpaid Occurrence, 2030-03-01.
    body = await _create_linked_income(
        client, token, wallet_id, income_id, date="2029-02-15"
    )
    assert body["links"][0]["occurrence_date"] == "2030-03-01"


async def test_transaction_reads_expose_the_link(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Read Link Wallet")
    income_id = await _create_income(client, token, name="Inc Read Salary")
    created = await _create_linked_income(client, token, wallet_id, income_id)

    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == created["id"])
    assert [link["definition_id"] for link in body["links"]] == [income_id]
    assert body["links"][0]["occurrence_date"] == "2030-03-01"


async def test_editing_the_date_does_not_reassign_the_pin(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Pin Wallet")
    income_id = await _create_income(client, token, name="Inc Pin Salary")
    first = await _create_linked_income(client, token, wallet_id, income_id)

    # A later date edit keeps the pin: the Transaction still covers the
    # 2030-03-01 Occurrence, and a new link pays the next one — the pin was
    # never freed or moved.
    response = await client.patch(
        f"/transactions/{first['id']}",
        json={"date": "2030-06-10"},
        headers=_auth(token),
    )
    assert response.status_code == 200
    assert response.json()["links"][0]["occurrence_date"] == "2030-03-01"
    assert await _linked_pay(client, token, wallet_id, income_id) == "2030-04-01"


async def test_editing_other_fields_keeps_the_pin(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Pin Fields Wallet")
    income_id = await _create_income(client, token, name="Inc Pin Fields")
    first = await _create_linked_income(client, token, wallet_id, income_id)

    response = await client.patch(
        f"/transactions/{first['id']}",
        json={"amount": "42.00", "description": "late salary"},
        headers=_auth(token),
    )
    assert response.status_code == 200
    assert response.json()["links"][0]["occurrence_date"] == "2030-03-01"
    assert [link["definition_id"] for link in response.json()["links"]] == [income_id]


async def test_unlinking_frees_the_occurrence(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Unlink Wallet")
    income_id = await _create_income(client, token, name="Inc Unlink Salary")
    first = await _create_linked_income(client, token, wallet_id, income_id)
    await _create_linked_income(client, token, wallet_id, income_id)

    unlinked = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": []},
        headers=_auth(token),
    )
    assert unlinked.status_code == 200
    assert unlinked.json()["links"] == []

    # The freed Occurrence is the oldest Unpaid again: a new link pays it.
    assert await _linked_pay(client, token, wallet_id, income_id) == "2030-03-01"


async def test_relinking_pays_the_freed_occurrence(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Relink Wallet")
    income_id = await _create_income(client, token, name="Inc Relink Salary")
    first = await _create_linked_income(client, token, wallet_id, income_id)
    second = await _create_linked_income(client, token, wallet_id, income_id)
    assert second["links"][0]["occurrence_date"] == "2030-04-01"

    await client.patch(
        f"/transactions/{first['id']}",
        json={"links": []},
        headers=_auth(token),
    )
    relinked = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": [{"definition_id": income_id}]},
        headers=_auth(token),
    )
    assert relinked.status_code == 200
    assert relinked.json()["links"][0]["occurrence_date"] == "2030-03-01"

    # Both pins are taken again: the next link pays the third Occurrence.
    assert await _linked_pay(client, token, wallet_id, income_id) == "2030-05-01"


async def test_switching_income_pays_the_new_incomes_oldest_unpaid(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Switch Wallet")
    first_income = await _create_income(client, token, name="Inc First")
    second_income = await _create_income(client, token, name="Inc Second")
    linked = await _create_linked_income(client, token, wallet_id, first_income)
    assert linked["links"][0]["occurrence_date"] == "2030-03-01"

    # Moving the Income to the other definition pays the other one's oldest
    # Unpaid Occurrence; the first one's pin is freed.
    switched = await client.patch(
        f"/transactions/{linked['id']}",
        json={"links": [{"definition_id": second_income}]},
        headers=_auth(token),
    )
    assert switched.status_code == 200
    assert [link["definition_id"] for link in switched.json()["links"]] == [second_income]
    assert switched.json()["links"][0]["occurrence_date"] == "2030-03-01"
    assert await _linked_pay(client, token, wallet_id, first_income) == "2030-03-01"
    assert await _linked_pay(client, token, wallet_id, second_income) == "2030-04-01"


async def test_deleting_a_linked_income_frees_the_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Delete Link Wallet")
    income_id = await _create_income(client, token, name="Inc Delete Salary")
    first = await _create_linked_income(client, token, wallet_id, income_id)
    await _create_linked_income(client, token, wallet_id, income_id)

    response = await client.delete(
        f"/transactions/{first['id']}", headers=_auth(token)
    )
    assert response.status_code == 200

    assert await _linked_pay(client, token, wallet_id, income_id) == "2030-03-01"


async def test_freezing_a_recurring_income_keeps_links_intact(
    client: AsyncClient,
) -> None:
    """Freeze keeps all links to Transactions intact (ADR-0028): the
    linked Income still carries recurring_income_id and occurrence_date
    after freezing."""
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Sever Wallet")
    income_id = await _create_income(client, token, name="Inc Sever Salary")
    linked = await _create_linked_income(client, token, wallet_id, income_id)

    response = await client.post(
        f"/recurring-incomes/{income_id}/freeze", headers=_auth(token)
    )
    assert response.status_code == 200
    assert response.json()["frozen"] is True

    # The Income keeps its link: recurring_income_id and occurrence_date
    # survive.
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == linked["id"])
    assert [link["definition_id"] for link in body["links"]] == [income_id]
    assert body["links"][0]["occurrence_date"] is not None

    # The frozen income still exists but cannot accept new links.
    response = await client.post(
        "/transactions",
        json={
            "type": "income",
            "amount": "10.00",
            "date": "2030-02-15",
            "wallet_id": wallet_id,
            "links": [{"definition_id": income_id}],
        },
        headers=_auth(token),
    )
    assert response.status_code == 422


async def test_expense_and_wrong_direction_transfer_reject_a_link(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Inc Reject Link Wallet")
    contact_id = await _create_wallet(client, token, "Inc Reject Link Contact", "contact")
    income_id = await _create_income(client, token, name="Inc Reject Salary")

    expense = await client.post(
        "/transactions",
        json={
            "type": "expense",
            "amount": "10.00",
            "date": "2030-02-15",
            "wallet_id": wallet_id,
            "links": [{"definition_id": income_id}],
        },
        headers=_auth(token),
    )
    assert expense.status_code == 422

    # A Transfer to a Contact Wallet is the cost direction (ADR-0027): it
    # may carry a Recurring Cost, never a Recurring Income. Only a Transfer
    # FROM a Contact Wallet qualifies for the income link — exercised below.
    transfer = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "10.00",
            "date": "2030-02-15",
            "source_wallet_id": wallet_id,
            "destination_wallet_id": contact_id,
            "links": [{"definition_id": income_id}],
        },
        headers=_auth(token),
    )
    assert transfer.status_code == 422


async def test_editing_rejects_a_link_on_expense_and_wrong_direction_transfer(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Inc Edit Reject Wallet")
    contact_id = await _create_wallet(client, token, "Inc Edit Reject Contact", "contact")
    income_id = await _create_income(client, token, name="Inc Edit Reject")

    expense = await client.post(
        "/transactions",
        json={"type": "expense", "amount": "10.00", "date": "2030-02-15", "wallet_id": wallet_id},
        headers=_auth(token),
    )
    expense_patch = await client.patch(
        f"/transactions/{expense.json()['id']}",
        json={"links": [{"definition_id": income_id}]},
        headers=_auth(token),
    )
    assert expense_patch.status_code == 422

    # The Transfer to a Contact Wallet is the cost direction: the income
    # link is rejected on it, by edit as by create.
    transfer = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "10.00",
            "date": "2030-02-15",
            "source_wallet_id": wallet_id,
            "destination_wallet_id": contact_id,
        },
        headers=_auth(token),
    )
    transfer_patch = await client.patch(
        f"/transactions/{transfer.json()['id']}",
        json={"links": [{"definition_id": income_id}]},
        headers=_auth(token),
    )
    assert transfer_patch.status_code == 422


async def test_foreign_or_missing_income_link_is_rejected(
    client: AsyncClient, database_url: str
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Inc Foreign Link Wallet")
    account_id = insert_foreign_account(database_url, "interloper-income@budjetame.dev")
    try:
        engine = create_db_engine(database_url)
        with Session(engine) as session:
            foreign_wallet = Wallet(
                account_id=account_id,
                name="Foreign Income Wallet",
                type=WalletType.CHECKING.value,
            )
            session.add(foreign_wallet)
            session.flush()
            income = RecurringIncome(
                account_id=account_id,
                name="Foreign Income",
                amount="10.00",
                interval_value=1,
                interval_unit="months",
                start_date=date(2030, 1, 1),
            )
            session.add(income)
            session.commit()
            foreign_income_id = income.id
        engine.dispose()

        for income_id in (foreign_income_id, 999999):
            response = await client.post(
                "/transactions",
                json={
                    "type": "income",
                    "amount": "10.00",
                    "date": "2030-02-15",
                    "wallet_id": wallet_id,
                    "links": [{"definition_id": income_id}],
                },
                headers=_auth(token),
            )
            assert response.status_code == 403, income_id
            # Foreign and missing answer alike (ADR-0003), by the same rule.
            assert response.json()["code"] == "transaction.recurring_income_not_found"
    finally:
        delete_account(database_url, account_id)


async def test_recurring_incomes_list_exposes_the_next_unpaid_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Picker Wallet")
    income_id = await _create_income(client, token, name="Inc Picker Salary")

    async def picker_date() -> str:
        incomes = (await client.get("/recurring-incomes", headers=_auth(token))).json()
        return next(
            income["next_unpaid_occurrence_date"]
            for income in incomes
            if income["id"] == income_id
        )

    # What the form's picker shows: the oldest Unpaid Occurrence's date.
    assert await picker_date() == "2030-03-01"
    await _create_linked_income(client, token, wallet_id, income_id)
    assert await picker_date() == "2030-04-01"
    await _create_linked_income(client, token, wallet_id, income_id)
    assert await picker_date() == "2030-05-01"


async def test_the_pin_survives_income_definition_edits(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Definition Edit Wallet")
    income_id = await _create_income(
        client, token, name="Inc Definition Edit Salary"
    )
    linked = await _create_linked_income(client, token, wallet_id, income_id)

    response = await client.patch(
        f"/recurring-incomes/{income_id}",
        json={"start_date": "2030-06-01"},
        headers=_auth(token),
    )
    assert response.status_code == 200

    # The stored pin is untouched by the definition edit: the Transaction
    # still covers the Occurrence it paid at link time.
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == linked["id"])
    assert [link["definition_id"] for link in body["links"]] == [income_id]
    assert body["links"][0]["occurrence_date"] == "2030-03-01"


# --- Transfer-from-a-Contact links (ADR-0027) ------------------------------

async def _create_linked_transfer_from_contact(
    client: AsyncClient,
    token: str,
    contact_id: int,
    wallet_id: int,
    income_id: int,
    *,
    amount: str = "300.00",
    date: str = "2030-03-05",
) -> dict:
    """A Transfer Contact Wallet → own Wallet linked to `income_id`
    (ADR-0027): money in from a tracked person is received like a linked
    Income, asserting the create succeeded."""
    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": amount,
            "date": date,
            "source_wallet_id": contact_id,
            "destination_wallet_id": wallet_id,
            "links": [{"definition_id": income_id}],
        },
        headers=_auth(token),
    )
    assert response.status_code == 201
    return response.json()


async def test_transfer_from_a_contact_pays_the_oldest_unpaid_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Checking")
    contact_id = await _create_wallet(client, token, "Inc Chiara", "contact")
    income_id = await _create_income(client, token, name="Chiara's 300")

    # The reporter's live scenario: Chiara's monthly 300 € is recorded as a
    # Transfer Chiara → Checking with the link, so each Occurrence can be
    # marked Paid. Each new link pays the oldest Unpaid Occurrence: the
    # sequence is consumed in order, 2030-03-01, 2030-04-01, 2030-05-01.
    first = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )
    assert first["type"] == "transfer"
    assert [link["definition_id"] for link in first["links"]] == [income_id]
    assert first["links"][0]["occurrence_date"] == "2030-03-01"
    second = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id, date="2030-04-05"
    )
    assert second["links"][0]["occurrence_date"] == "2030-04-01"
    third = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id, date="2030-05-05"
    )
    assert third["links"][0]["occurrence_date"] == "2030-05-01"


async def test_transfer_link_reads_and_next_unpaid_flow_without_special_casing(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Read Transfer Wallet")
    contact_id = await _create_wallet(client, token, "Inc Read Transfer Contact", "contact")
    income_id = await _create_income(client, token, name="Read Transfer Salary")
    created = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )

    async def picker_date() -> str:
        incomes = (await client.get("/recurring-incomes", headers=_auth(token))).json()
        return next(
            income["next_unpaid_occurrence_date"]
            for income in incomes
            if income["id"] == income_id
        )

    # The ledger row carries the pin like any linked Transaction...
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == created["id"])
    assert body["type"] == "transfer"
    assert [link["definition_id"] for link in body["links"]] == [income_id]
    assert body["links"][0]["occurrence_date"] == "2030-03-01"

    # ...the definition's ledger filter/jump finds it (issue #86)...
    filtered = await client.get(
        "/transactions", params={"recurring_income_id": income_id}, headers=_auth(token)
    )
    assert [row["id"] for row in filtered.json()["items"]] == [created["id"]]

    # ...and the paid set advances: the picker's next Unpaid moves on.
    assert await picker_date() == "2030-04-01"


async def test_editing_the_transfer_date_does_not_reassign_the_pin(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Transfer Pin Wallet")
    contact_id = await _create_wallet(client, token, "Inc Transfer Pin Contact", "contact")
    income_id = await _create_income(client, token, name="Transfer Pin Salary")
    first = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )

    # A later date edit keeps the pin: the Transfer still covers the
    # 2030-03-01 Occurrence, and a new link pays the next one.
    response = await client.patch(
        f"/transactions/{first['id']}",
        json={"date": "2030-06-10"},
        headers=_auth(token),
    )
    assert response.status_code == 200
    assert response.json()["links"][0]["occurrence_date"] == "2030-03-01"
    assert (
        await _create_linked_transfer_from_contact(
            client, token, contact_id, wallet_id, income_id, date="2030-06-12"
        )
    )["links"][0]["occurrence_date"] == "2030-04-01"


async def test_unlinking_a_transfer_frees_the_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Transfer Unlink Wallet")
    contact_id = await _create_wallet(client, token, "Inc Transfer Unlink Contact", "contact")
    income_id = await _create_income(client, token, name="Transfer Unlink Salary")
    first = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )
    await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )

    unlinked = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": []},
        headers=_auth(token),
    )
    assert unlinked.status_code == 200
    assert unlinked.json()["links"] == []

    # The freed Occurrence is the oldest Unpaid again: a new link pays it.
    assert (
        await _create_linked_transfer_from_contact(
            client, token, contact_id, wallet_id, income_id
        )
    )["links"][0]["occurrence_date"] == "2030-03-01"


async def test_deleting_a_linked_transfer_frees_the_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Transfer Delete Wallet")
    contact_id = await _create_wallet(client, token, "Inc Transfer Delete Contact", "contact")
    income_id = await _create_income(client, token, name="Transfer Delete Salary")
    first = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )
    await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )

    response = await client.delete(
        f"/transactions/{first['id']}", headers=_auth(token)
    )
    assert response.status_code == 200

    assert (
        await _create_linked_transfer_from_contact(
            client, token, contact_id, wallet_id, income_id
        )
    )["links"][0]["occurrence_date"] == "2030-03-01"


async def test_freezing_a_recurring_income_keeps_a_transfer_link_intact(
    client: AsyncClient,
) -> None:
    """Freeze keeps a Transfer's link intact (ADR-0028): the linked
    Transfer still carries recurring_income_id and occurrence_date after
    freezing."""
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Sever Transfer Wallet")
    contact_id = await _create_wallet(client, token, "Inc Sever Transfer Contact", "contact")
    income_id = await _create_income(client, token, name="Sever Transfer Salary")
    linked = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )

    response = await client.post(
        f"/recurring-incomes/{income_id}/freeze", headers=_auth(token)
    )
    assert response.status_code == 200
    assert response.json()["frozen"] is True

    # The Transfer keeps its link: recurring_income_id and occurrence_date
    # survive.
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == linked["id"])
    assert [link["definition_id"] for link in body["links"]] == [income_id]
    assert body["links"][0]["occurrence_date"] is not None


async def test_a_skipped_occurrence_is_never_pinned_by_a_transfer_link(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Inc Transfer Skip Wallet")
    contact_id = await _create_wallet(client, token, "Inc Transfer Skip Contact", "contact")
    income_id = await _create_income(client, token, name="Transfer Skip Salary")

    # The user excuses 2030-03-01 (ADR-0016): the link walk steps over it.
    skipped = await client.put(
        f"/recurring-incomes/{income_id}/occurrences/2030-03-01",
        json={"skipped": True},
        headers=_auth(token),
    )
    assert skipped.status_code == 200

    # The linked Transfer pays the next Unpaid Occurrence instead — a
    # Skipped one is never paid; un-skipping comes first.
    linked = await _create_linked_transfer_from_contact(
        client, token, contact_id, wallet_id, income_id
    )
    assert linked["links"][0]["occurrence_date"] == "2030-04-01"


async def test_transfer_income_link_rules_reject_non_qualifying_pairs(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Inc Rule Wallet")
    other_id = await _create_wallet(client, token, "Inc Rule Other")
    contact_id = await _create_wallet(client, token, "Inc Rule Contact", "contact")
    other_contact_id = await _create_wallet(
        client, token, "Inc Rule Other Contact", "contact"
    )
    income_id = await _create_income(client, token, name="Rule Salary")

    # Own↔own, Contact↔Contact, and the wrong direction (money out to a
    # Contact Wallet would be a Recurring Cost) never qualify (ADR-0027).
    for source_id, destination_id, message in (
        (wallet_id, other_id, "one of your own Wallets and a Contact Wallet"),
        (contact_id, other_contact_id, "between two Contact Wallets"),
        (wallet_id, contact_id, "source is a Contact Wallet"),
    ):
        response = await client.post(
            "/transactions",
            json={
                "type": "transfer",
                "amount": "300.00",
                "date": "2030-03-05",
                "source_wallet_id": source_id,
                "destination_wallet_id": destination_id,
                "links": [{"definition_id": income_id}],
            },
            headers=_auth(token),
        )
        assert response.status_code == 422, (source_id, destination_id)
        assert message in response.json()["detail"], response.json()["detail"]


async def test_editing_an_income_link_onto_a_transfer_follows_the_pair_rule(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Inc Edit Rule Wallet")
    other_id = await _create_wallet(client, token, "Inc Edit Rule Other")
    contact_id = await _create_wallet(client, token, "Inc Edit Rule Contact", "contact")
    income_id = await _create_income(client, token, name="Edit Rule Salary")

    # A plain Own↔own Transfer: setting the link is rejected with a rule
    # error naming the problem — never silently severed.
    plain = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "300.00",
            "date": "2030-03-05",
            "source_wallet_id": wallet_id,
            "destination_wallet_id": other_id,
        },
        headers=_auth(token),
    )
    assert plain.status_code == 201
    rejected = await client.patch(
        f"/transactions/{plain.json()['id']}",
        json={"links": [{"definition_id": income_id}]},
        headers=_auth(token),
    )
    assert rejected.status_code == 422
    assert "one of your own Wallets and a Contact Wallet" in rejected.json()["detail"]

    # Unlinking in the same form succeeds: clearing an absent link is a
    # no-op, and the edit goes through.
    unlinked = await client.patch(
        f"/transactions/{plain.json()['id']}",
        json={"links": []},
        headers=_auth(token),
    )
    assert unlinked.status_code == 200

    # The same rejection rides a money-out (own → Contact) Transfer: its
    # matching kind is a Recurring Cost, not a Recurring Income.
    outgoing = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "300.00",
            "date": "2030-03-05",
            "source_wallet_id": wallet_id,
            "destination_wallet_id": contact_id,
        },
        headers=_auth(token),
    )
    assert outgoing.status_code == 201
    wrong_direction = await client.patch(
        f"/transactions/{outgoing.json()['id']}",
        json={"links": [{"definition_id": income_id}]},
        headers=_auth(token),
    )
    assert wrong_direction.status_code == 422

    # And the matching edit lands: a plain Transfer from a Contact Wallet
    # can take the income link on a later edit, pinning the oldest Unpaid
    # Occurrence at that moment.
    qualifying = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "300.00",
            "date": "2030-03-05",
            "source_wallet_id": contact_id,
            "destination_wallet_id": wallet_id,
        },
        headers=_auth(token),
    )
    assert qualifying.status_code == 201
    linked = await client.patch(
        f"/transactions/{qualifying.json()['id']}",
        json={"links": [{"definition_id": income_id}]},
        headers=_auth(token),
    )
    assert linked.status_code == 200
    assert linked.json()["links"][0]["occurrence_date"] == "2030-03-01"

# --- Several links on one Transaction (ADR-0041, issue #165) ----------------
#
# Each case runs in a fresh Account: its definitions are monthly from
# 2030-03-01, so their Occurrences are 2030-03-01, 2030-04-01, 2030-05-01, ...


async def _definition(client: AsyncClient, token: str, name: str) -> int:
    response = await client.post(
        "/recurring-incomes",
        json={
            "name": name,
            "amount": "30.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2030-03-01",
        },
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _record(
    client: AsyncClient, token: str, wallet_id: int, links: list[dict], **fields: object
) -> dict:
    """An Income carrying `links`, asserting the create succeeded."""
    response = await client.post(
        "/transactions",
        json={
            "type": "income",
            "amount": "200.00",
            "date": "2030-02-15",
            "wallet_id": wallet_id,
            "links": links,
            **fields,
        },
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _read(client: AsyncClient, token: str, wallet_id: int, transaction_id: int) -> dict:
    response = await client.get(
        "/transactions", params={"wallet_id": wallet_id}, headers=_auth(token)
    )
    return next(item for item in response.json()["items"] if item["id"] == transaction_id)


async def _next_unpaid(client: AsyncClient, token: str, definition_id: int) -> str | None:
    """The Occurrence the definition's next link would pay."""
    response = await client.get(
        "/recurring-incomes", params={"include_frozen": "true"}, headers=_auth(token)
    )
    return next(
        row["next_unpaid_occurrence_date"]
        for row in response.json()
        if row["id"] == definition_id
    )


def _paid(transaction: dict) -> list[tuple[int, str]]:
    """What a Transaction pays, in the order of its links."""
    return [(link["definition_id"], link["occurrence_date"]) for link in transaction["links"]]


def _new(*definition_ids: int) -> list[dict]:
    return [{"definition_id": definition_id} for definition_id in definition_ids]


async def test_one_transaction_pays_several_definitions(client: AsyncClient) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Several Wallet")
    internet = await _definition(client, token, "Several Internet")
    gas = await _definition(client, token, "Several Gas")

    recorded = await _record(client, token, wallet_id, _new(internet, gas))

    assert _paid(recorded) == [(internet, "2030-03-01"), (gas, "2030-03-01")]
    assert [link["kind"] for link in recorded["links"]] == ["income", "income"]
    assert len({link["id"] for link in recorded["links"]}) == 2
    assert await _read(client, token, wallet_id, recorded["id"]) == {
        **recorded,
        "warning": False,
    }
    assert await _next_unpaid(client, token, internet) == "2030-04-01"
    assert await _next_unpaid(client, token, gas) == "2030-04-01"


async def test_the_same_definition_twice_pays_consecutive_occurrences_in_list_order(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Twice Wallet")
    internet = await _definition(client, token, "Twice Internet")
    gas = await _definition(client, token, "Twice Gas")

    recorded = await _record(client, token, wallet_id, _new(internet, gas, internet))

    assert _paid(recorded) == [
        (internet, "2030-03-01"),
        (gas, "2030-03-01"),
        (internet, "2030-04-01"),
    ]
    assert await _next_unpaid(client, token, internet) == "2030-05-01"


async def test_several_links_step_over_a_skipped_occurrence(client: AsyncClient) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Step Wallet")
    internet = await _definition(client, token, "Step Internet")
    skipped = await client.put(
        f"/recurring-incomes/{internet}/occurrences/2030-04-01",
        json={"skipped": True},
        headers=_auth(token),
    )
    assert skipped.status_code == 200

    recorded = await _record(client, token, wallet_id, _new(internet, internet))

    assert _paid(recorded) == [(internet, "2030-03-01"), (internet, "2030-05-01")]


async def test_a_transfer_from_a_contact_wallet_carries_several_links(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Several Own")
    contact_id = await _create_wallet(client, token, "Several Chiara", "contact")
    internet = await _definition(client, token, "Transfer Internet")
    gas = await _definition(client, token, "Transfer Gas")

    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": "200.00",
            "date": "2030-03-05",
            "source_wallet_id": contact_id,
            "destination_wallet_id": wallet_id,
            "links": _new(internet, gas, internet),
        },
        headers=_auth(token),
    )

    assert response.status_code == 201, response.text
    assert _paid(response.json()) == [
        (internet, "2030-03-01"),
        (gas, "2030-03-01"),
        (internet, "2030-04-01"),
    ]


async def test_an_edit_keeps_pins_adds_links_and_frees_only_the_removed_one(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Edit Wallet")
    internet = await _definition(client, token, "Edit Internet")
    gas = await _definition(client, token, "Edit Gas")
    recorded = await _record(client, token, wallet_id, _new(internet, gas, internet))
    march, gas_link, april = recorded["links"]

    # The March link to Internet is left out; a second Gas link is added.
    edited = await client.patch(
        f"/transactions/{recorded['id']}",
        json={
            "links": [
                {"link_id": gas_link["id"]},
                {"link_id": april["id"]},
                {"definition_id": gas},
            ]
        },
        headers=_auth(token),
    )

    assert edited.status_code == 200, edited.text
    kept_gas, kept_april, added = edited.json()["links"]
    assert (kept_gas, kept_april) == (gas_link, april)
    assert (added["definition_id"], added["occurrence_date"]) == (gas, "2030-04-01")
    # Only Internet's March was freed: it is a hole before the Paid April,
    # and the next link to Internet fills it.
    assert await _next_unpaid(client, token, internet) == "2030-03-01"
    assert await _next_unpaid(client, token, gas) == "2030-05-01"
    filler = await _record(client, token, wallet_id, _new(internet, internet))
    assert _paid(filler) == [(internet, "2030-03-01"), (internet, "2030-05-01")]


async def test_removing_and_re_adding_a_definition_in_one_edit_lands_on_the_same_occurrence(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Readd Wallet")
    internet = await _definition(client, token, "Readd Internet")
    first = await _record(client, token, wallet_id, _new(internet))
    await _record(client, token, wallet_id, _new(internet))  # pays April

    edited = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": _new(internet)},
        headers=_auth(token),
    )

    assert edited.status_code == 200, edited.text
    assert _paid(edited.json()) == [(internet, "2030-03-01")]
    assert edited.json()["links"][0]["id"] != first["links"][0]["id"]
    assert await _next_unpaid(client, token, internet) == "2030-05-01"


async def test_a_date_edit_moves_no_pin_and_a_delete_frees_them_all(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Free Wallet")
    internet = await _definition(client, token, "Free Internet")
    gas = await _definition(client, token, "Free Gas")
    recorded = await _record(client, token, wallet_id, _new(internet, gas, internet))

    moved = await client.patch(
        f"/transactions/{recorded['id']}",
        json={"date": "2031-01-20", "amount": "210.00"},
        headers=_auth(token),
    )
    assert moved.status_code == 200
    assert moved.json()["links"] == recorded["links"]

    deleted = await client.delete(f"/transactions/{recorded['id']}", headers=_auth(token))
    assert deleted.status_code == 200
    assert await _next_unpaid(client, token, internet) == "2030-03-01"
    assert await _next_unpaid(client, token, gas) == "2030-03-01"


async def test_one_link_that_cannot_be_made_refuses_the_whole_edit(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Atomic Wallet")
    internet = await _definition(client, token, "Atomic Internet")
    gas = await _definition(client, token, "Atomic Gas")
    gym = await _definition(client, token, "Atomic Gym")
    frozen = await client.post(f"/recurring-incomes/{gym}/freeze", headers=_auth(token))
    assert frozen.status_code == 200
    recorded = await _record(client, token, wallet_id, _new(internet))
    other = await _record(client, token, wallet_id, _new(internet))
    kept = {"link_id": recorded["links"][0]["id"]}

    refusals = (
        # a frozen definition takes no new link (ADR-0028)
        # — and the refusal names it (story 24)
        ([{"definition_id": gas}, {"definition_id": gym}], 422,
         "transaction.frozen_recurring_income", {"name": "Atomic Gym"}),
        # a link of another Transaction
        ([kept, {"definition_id": gas}, {"link_id": other["links"][0]["id"]}], 422,
         "transaction.link_not_on_transaction", {}),
        # the same link named twice: its own rule, naming what it pays
        ([kept, kept], 422, "transaction.link_listed_twice", {"name": "Atomic Internet"}),
        # a definition that does not exist (ADR-0003): still a 403, and
        # the rule names itself so the form can say it at the links
        ([kept, {"definition_id": gas}, {"definition_id": 999_999_999}], 403,
         "transaction.recurring_income_not_found", {}),
    )
    for links, status, code, params in refusals:
        response = await client.patch(
            f"/transactions/{recorded['id']}",
            json={"links": links, "amount": "999.00"},
            headers=_auth(token),
        )
        assert response.status_code == status, (links, response.text)
        assert response.json().get("code") == code
        assert response.json().get("params") == params
        # Nothing was saved in part: the amount, the link and its pin are
        # as they were, the dropped link was not freed, Gas is not paid.
        after = await _read(client, token, wallet_id, recorded["id"])
        assert after["amount"] == "200.00"
        assert after["links"] == recorded["links"]
        assert await _next_unpaid(client, token, internet) == "2030-05-01"
        assert await _next_unpaid(client, token, gas) == "2030-03-01"


async def test_one_link_that_cannot_be_made_refuses_the_whole_create(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Atomic Create Wallet")
    internet = await _definition(client, token, "Atomic Create Internet")
    gym = await _definition(client, token, "Atomic Create Gym")
    await client.post(f"/recurring-incomes/{gym}/freeze", headers=_auth(token))
    existing = await _record(client, token, wallet_id, _new(internet))

    for links, status, code, params in (
        ([{"definition_id": internet}, {"definition_id": gym}], 422,
         "transaction.frozen_recurring_income", {"name": "Atomic Create Gym"}),
        # a new Transaction has no link of its own to keep
        ([{"definition_id": internet}, {"link_id": existing["links"][0]["id"]}], 422,
         "transaction.link_not_on_transaction", {}),
        ([{"definition_id": internet}, {"definition_id": 999_999_999}], 403,
         "transaction.recurring_income_not_found", {}),
    ):
        response = await client.post(
            "/transactions",
            json={
                "type": "income",
                "amount": "77.00",
                "date": "2030-02-15",
                "wallet_id": wallet_id,
                "links": links,
            },
            headers=_auth(token),
        )
        assert response.status_code == status, (links, response.text)
        assert response.json().get("code") == code
        assert response.json().get("params") == params
        ledger = await client.get(
            "/transactions", params={"wallet_id": wallet_id}, headers=_auth(token)
        )
        assert [item["id"] for item in ledger.json()["items"]] == [existing["id"]]
        assert await _next_unpaid(client, token, internet) == "2030-04-01"


async def test_a_link_entry_names_exactly_one_of_link_and_definition(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Entry Wallet")
    internet = await _definition(client, token, "Entry Internet")

    for entry in ({}, {"link_id": 1, "definition_id": internet}, {"kind": "income", "definition_id": internet}):
        response = await client.post(
            "/transactions",
            json={
                "type": "income",
                "amount": "10.00",
                "date": "2030-02-15",
                "wallet_id": wallet_id,
                "links": [entry],
            },
            headers=_auth(token),
        )
        assert response.status_code == 422, entry


async def test_a_definition_of_the_other_kind_is_refused_by_name(
    client: AsyncClient,
) -> None:
    """The Account has no definition of the fitting kind under that id, but
    has one of the other kind: the kind rule says so, in both Locales
    through its code, instead of answering "not found"."""
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Kind Wallet")
    stray = await client.post(
        "/recurring-costs",
        json={
            "name": "Kind Stray",
            "amount": "30.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2030-03-01",
        },
        headers=_auth(token),
    )
    assert stray.status_code == 201

    response = await client.post(
        "/transactions",
        json={
            "type": "income",
            "amount": "10.00",
            "date": "2030-02-15",
            "wallet_id": wallet_id,
            "links": _new(stray.json()["id"]),
        },
        headers=_auth(token),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "transaction.cost_link_expense_only"
    assert response.json()["params"] == {"name": "Kind Stray"}


async def test_a_transaction_linked_to_a_frozen_definition_still_gains_and_loses_links(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Frozen Wallet")
    gym = await _definition(client, token, "Frozen Gym")
    internet = await _definition(client, token, "Frozen Internet")
    recorded = await _record(client, token, wallet_id, _new(gym))
    gym_link = recorded["links"][0]
    frozen = await client.post(f"/recurring-incomes/{gym}/freeze", headers=_auth(token))
    assert frozen.status_code == 200

    gained = await client.patch(
        f"/transactions/{recorded['id']}",
        json={"links": [{"link_id": gym_link["id"]}, {"definition_id": internet}]},
        headers=_auth(token),
    )
    assert gained.status_code == 200, gained.text
    assert gained.json()["links"][0] == gym_link
    assert _paid(gained.json())[1] == (internet, "2030-03-01")

    lost = await client.patch(
        f"/transactions/{recorded['id']}",
        json={"links": [{"link_id": gym_link["id"]}]},
        headers=_auth(token),
    )
    assert lost.status_code == 200
    assert lost.json()["links"] == [gym_link]
    assert await _next_unpaid(client, token, internet) == "2030-03-01"

    # The frozen definition itself takes no new link.
    again = await client.patch(
        f"/transactions/{recorded['id']}",
        json={"links": [{"link_id": gym_link["id"]}, {"definition_id": gym}]},
        headers=_auth(token),
    )
    assert again.status_code == 422
    assert again.json()["code"] == "transaction.frozen_recurring_income"


# --- What the next links would pay (ADR-0041, issue #166) -------------------


async def test_the_next_unpaid_occurrences_of_an_income_are_what_a_save_then_pins(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Preview Income Wallet")
    salary = await _definition(client, token, "Preview Salary")
    first = await _record(client, token, wallet_id, _new(salary))  # pays March
    await _record(client, token, wallet_id, _new(salary))  # pays April

    response = await client.get(
        f"/recurring-incomes/{salary}/next-unpaid-occurrences",
        params={"count": 2, "freed_link_id": [first["links"][0]["id"]]},
        headers=_auth(token),
    )

    assert response.status_code == 200, response.text
    assert response.json() == ["2030-03-01", "2030-05-01"]
    edited = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": _new(salary, salary)},
        headers=_auth(token),
    )
    assert [date for _, date in _paid(edited.json())] == response.json()
