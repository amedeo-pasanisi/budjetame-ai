"""Linking an Expense — or a Transfer to a Contact Wallet — to a Recurring
Cost — issues #57, ADR-0027, through the HTTP seam.

An Expense may carry an optional Recurring Cost link that pins exactly one
Occurrence: the oldest Unpaid one at link time (future Occurrences included
when nothing earlier is Unpaid — paying ahead). The pin is stored, never
recomputed: later edits to the Transaction's date don't reassign it.
Unlinking or deleting the linked Expense frees the Occurrence; deleting the
Recurring Cost severs the link (the Expense survives as an ordinary one).
Income never carries the link; a Transfer carries it only when its
destination is a Contact Wallet and its source is not (ADR-0027: money out
to a tracked person). The recurring-costs list exposes the next Unpaid
Occurrence date per cost — what the form's picker shows.

Hand-worked expected dates use a far-future start date (2030-03-01, monthly),
so the Occurrence sequence is stable regardless of when the suite runs.
"""

from datetime import date

from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.db import create_db_engine
from app.models import RecurringCost, Wallet, WalletType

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
    person = await register_person(client, "kind", prefix="cost-links")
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


async def _create_cost(
    client: AsyncClient, token: str, **overrides: object
) -> int:
    """A monthly Recurring Cost starting 2030-03-01; tests override what they
    exercise. The Occurrences are 2030-03-01, 2030-04-01, 2030-05-01, ..."""
    payload: dict[str, object] = {
        "name": "Rent",
        "amount": "850.00",
        "interval_value": 1,
        "interval_unit": "months",
        "start_date": "2030-03-01",
    }
    payload.update(overrides)
    response = await client.post(
        "/recurring-costs", json=payload, headers=_auth(token)
    )
    assert response.status_code == 201
    return response.json()["id"]


async def _create_linked_expense(
    client: AsyncClient,
    token: str,
    wallet_id: int,
    cost_id: int,
    *,
    amount: str = "10.00",
    date: str = "2030-02-15",
) -> dict:
    """An Expense linked to `cost_id`, asserting the create succeeded."""
    response = await client.post(
        "/transactions",
        json={
            "type": "expense",
            "amount": amount,
            "date": date,
            "wallet_id": wallet_id,
            "links": [{"definition_id": cost_id}],
        },
        headers=_auth(token),
    )
    assert response.status_code == 201
    return response.json()


async def _linked_pay(
    client: AsyncClient,
    token: str,
    wallet_id: int,
    cost_id: int,
) -> str:
    """The Occurrence a new linked Expense pays right now."""
    body = await _create_linked_expense(client, token, wallet_id, cost_id)
    assert body["links"][0]["occurrence_date"] is not None
    return body["links"][0]["occurrence_date"]


async def test_linked_expense_pays_the_oldest_unpaid_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Link Wallet")
    cost_id = await _create_cost(client, token, name="Link Rent")

    # Each new link pays the oldest Unpaid Occurrence: the sequence is
    # consumed in order, 2030-03-01, 2030-04-01, 2030-05-01.
    first = await _create_linked_expense(client, token, wallet_id, cost_id)
    assert [link["definition_id"] for link in first["links"]] == [cost_id]
    assert first["links"][0]["occurrence_date"] == "2030-03-01"
    second = await _create_linked_expense(client, token, wallet_id, cost_id)
    assert second["links"][0]["occurrence_date"] == "2030-04-01"
    third = await _create_linked_expense(client, token, wallet_id, cost_id)
    assert third["links"][0]["occurrence_date"] == "2030-05-01"


async def test_link_pays_ahead_of_the_transaction_date(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Ahead Wallet")
    cost_id = await _create_cost(client, token, name="Ahead Rent")

    # The Expense is dated before the first Occurrence (paying ahead): the
    # link still pays the oldest Unpaid Occurrence, 2030-03-01.
    body = await _create_linked_expense(
        client, token, wallet_id, cost_id, date="2029-02-15"
    )
    assert body["links"][0]["occurrence_date"] == "2030-03-01"


async def test_transaction_reads_expose_the_link(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Read Link Wallet")
    cost_id = await _create_cost(client, token, name="Read Link Rent")
    created = await _create_linked_expense(client, token, wallet_id, cost_id)

    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == created["id"])
    assert [link["definition_id"] for link in body["links"]] == [cost_id]
    assert body["links"][0]["occurrence_date"] == "2030-03-01"


async def test_editing_the_date_does_not_reassign_the_pin(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Pin Wallet")
    cost_id = await _create_cost(client, token, name="Pin Rent")
    first = await _create_linked_expense(client, token, wallet_id, cost_id)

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
    assert await _linked_pay(client, token, wallet_id, cost_id) == "2030-04-01"


async def test_editing_other_fields_keeps_the_pin(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Pin Fields Wallet")
    cost_id = await _create_cost(client, token, name="Pin Fields Rent")
    first = await _create_linked_expense(client, token, wallet_id, cost_id)

    response = await client.patch(
        f"/transactions/{first['id']}",
        json={"amount": "42.00", "description": "late rent"},
        headers=_auth(token),
    )
    assert response.status_code == 200
    assert response.json()["links"][0]["occurrence_date"] == "2030-03-01"
    assert [link["definition_id"] for link in response.json()["links"]] == [cost_id]


async def test_unlinking_frees_the_occurrence(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Unlink Wallet")
    cost_id = await _create_cost(client, token, name="Unlink Rent")
    first = await _create_linked_expense(client, token, wallet_id, cost_id)
    await _create_linked_expense(client, token, wallet_id, cost_id)

    unlinked = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": []},
        headers=_auth(token),
    )
    assert unlinked.status_code == 200
    assert unlinked.json()["links"] == []

    # The freed Occurrence is the oldest Unpaid again: a new link pays it.
    assert await _linked_pay(client, token, wallet_id, cost_id) == "2030-03-01"


async def test_relinking_pays_the_freed_occurrence(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Relink Wallet")
    cost_id = await _create_cost(client, token, name="Relink Rent")
    first = await _create_linked_expense(client, token, wallet_id, cost_id)
    second = await _create_linked_expense(client, token, wallet_id, cost_id)
    assert second["links"][0]["occurrence_date"] == "2030-04-01"

    await client.patch(
        f"/transactions/{first['id']}",
        json={"links": []},
        headers=_auth(token),
    )
    relinked = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": [{"definition_id": cost_id}]},
        headers=_auth(token),
    )
    assert relinked.status_code == 200
    assert relinked.json()["links"][0]["occurrence_date"] == "2030-03-01"

    # Both pins are taken again: the next link pays the third Occurrence.
    assert await _linked_pay(client, token, wallet_id, cost_id) == "2030-05-01"


async def test_switching_cost_pays_the_new_costs_oldest_unpaid(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Switch Cost Wallet")
    first_cost = await _create_cost(client, token, name="First")
    second_cost = await _create_cost(client, token, name="Second")
    linked = await _create_linked_expense(client, token, wallet_id, first_cost)
    assert linked["links"][0]["occurrence_date"] == "2030-03-01"

    # Moving the Expense to the other cost pays the other cost's oldest
    # Unpaid Occurrence; the first cost's pin is freed.
    switched = await client.patch(
        f"/transactions/{linked['id']}",
        json={"links": [{"definition_id": second_cost}]},
        headers=_auth(token),
    )
    assert switched.status_code == 200
    assert [link["definition_id"] for link in switched.json()["links"]] == [second_cost]
    assert switched.json()["links"][0]["occurrence_date"] == "2030-03-01"
    assert await _linked_pay(client, token, wallet_id, first_cost) == "2030-03-01"
    assert await _linked_pay(client, token, wallet_id, second_cost) == "2030-04-01"


async def test_deleting_a_linked_expense_frees_the_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Delete Link Wallet")
    cost_id = await _create_cost(client, token, name="Delete Link Rent")
    first = await _create_linked_expense(client, token, wallet_id, cost_id)
    await _create_linked_expense(client, token, wallet_id, cost_id)

    response = await client.delete(
        f"/transactions/{first['id']}", headers=_auth(token)
    )
    assert response.status_code == 200

    assert await _linked_pay(client, token, wallet_id, cost_id) == "2030-03-01"


async def test_freezing_a_recurring_cost_keeps_links_intact(
    client: AsyncClient,
) -> None:
    """Freeze keeps all links to Transactions intact (ADR-0028): the
    linked Expense still carries recurring_cost_id and occurrence_date
    after freezing."""
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Sever Wallet")
    cost_id = await _create_cost(client, token, name="Freeze Keep Link Rent")
    linked = await _create_linked_expense(client, token, wallet_id, cost_id)

    response = await client.post(
        f"/recurring-costs/{cost_id}/freeze", headers=_auth(token)
    )
    assert response.status_code == 200
    assert response.json()["frozen"] is True

    # The Expense keeps its link: recurring_cost_id and occurrence_date
    # survive.
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == linked["id"])
    assert [link["definition_id"] for link in body["links"]] == [cost_id]
    assert body["links"][0]["occurrence_date"] is not None

    # The frozen cost still exists but cannot accept new links.
    response = await client.post(
        "/transactions",
        json={
            "type": "expense",
            "amount": "10.00",
            "date": "2030-02-15",
            "wallet_id": wallet_id,
            "links": [{"definition_id": cost_id}],
        },
        headers=_auth(token),
    )
    assert response.status_code == 422


async def test_income_rejects_a_link(client: AsyncClient) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Reject Link Wallet")
    cost_id = await _create_cost(client, token, name="Reject Link Rent")

    income = await client.post(
        "/transactions",
        json={
            "type": "income",
            "amount": "10.00",
            "date": "2030-02-15",
            "wallet_id": wallet_id,
            "links": [{"definition_id": cost_id}],
        },
        headers=_auth(token),
    )
    assert income.status_code == 422

    # A Transfer's link eligibility is the pair-and-direction rule
    # (ADR-0027), exercised in the Transfer-link tests below.


async def test_editing_rejects_a_link_on_income(client: AsyncClient) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Edit Reject Wallet")
    cost_id = await _create_cost(client, token, name="Edit Reject Rent")

    income = await client.post(
        "/transactions",
        json={"type": "income", "amount": "10.00", "date": "2030-02-15", "wallet_id": wallet_id},
        headers=_auth(token),
    )
    income_patch = await client.patch(
        f"/transactions/{income.json()['id']}",
        json={"links": [{"definition_id": cost_id}]},
        headers=_auth(token),
    )
    assert income_patch.status_code == 422


async def test_foreign_or_missing_cost_link_is_rejected(
    client: AsyncClient, database_url: str
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Foreign Link Wallet")
    account_id = insert_foreign_account(database_url, "interloper@budjetame.dev")
    try:
        engine = create_db_engine(database_url)
        with Session(engine) as session:
            foreign_wallet = Wallet(
                account_id=account_id,
                name="Foreign Cost Wallet",
                type=WalletType.CHECKING.value,
            )
            session.add(foreign_wallet)
            session.flush()
            cost = RecurringCost(
                account_id=account_id,
                name="Foreign Cost",
                amount="10.00",
                interval_value=1,
                interval_unit="months",
                start_date=date(2030, 1, 1),
            )
            session.add(cost)
            session.commit()
            foreign_cost_id = cost.id
        engine.dispose()

        for cost_id in (foreign_cost_id, 999999):
            response = await client.post(
                "/transactions",
                json={
                    "type": "expense",
                    "amount": "10.00",
                    "date": "2030-02-15",
                    "wallet_id": wallet_id,
                    "links": [{"definition_id": cost_id}],
                },
                headers=_auth(token),
            )
            assert response.status_code == 403, cost_id
            # Foreign and missing answer alike (ADR-0003), by the same rule.
            assert response.json()["code"] == "transaction.recurring_cost_not_found"
    finally:
        delete_account(database_url, account_id)


async def test_recurring_costs_list_exposes_the_next_unpaid_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Picker Wallet")
    cost_id = await _create_cost(client, token, name="Picker Rent")

    async def picker_date() -> str:
        costs = (await client.get("/recurring-costs", headers=_auth(token))).json()
        return next(cost["next_unpaid_occurrence_date"] for cost in costs if cost["id"] == cost_id)

    # What the form's picker shows: the oldest Unpaid Occurrence's date.
    assert await picker_date() == "2030-03-01"
    await _create_linked_expense(client, token, wallet_id, cost_id)
    assert await picker_date() == "2030-04-01"
    await _create_linked_expense(client, token, wallet_id, cost_id)
    assert await picker_date() == "2030-05-01"


async def test_the_pin_survives_cost_definition_edits(client: AsyncClient) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Definition Edit Wallet")
    cost_id = await _create_cost(client, token, name="Definition Edit Rent")
    linked = await _create_linked_expense(client, token, wallet_id, cost_id)

    response = await client.patch(
        f"/recurring-costs/{cost_id}",
        json={"start_date": "2030-06-01"},
        headers=_auth(token),
    )
    assert response.status_code == 200

    # The stored pin is untouched by the definition edit: the Transaction
    # still covers the Occurrence it paid at link time.
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == linked["id"])
    assert [link["definition_id"] for link in body["links"]] == [cost_id]
    assert body["links"][0]["occurrence_date"] == "2030-03-01"


# --- Transfer-to-a-Contact links (ADR-0027) --------------------------------

async def _create_linked_transfer_to_contact(
    client: AsyncClient,
    token: str,
    wallet_id: int,
    contact_id: int,
    cost_id: int,
    *,
    amount: str = "300.00",
    date: str = "2030-03-05",
) -> dict:
    """A Transfer own Wallet → Contact Wallet linked to `cost_id`
    (ADR-0027): money out to a tracked person pays the cost like a linked
    Expense does, asserting the create succeeded."""
    response = await client.post(
        "/transactions",
        json={
            "type": "transfer",
            "amount": amount,
            "date": date,
            "source_wallet_id": wallet_id,
            "destination_wallet_id": contact_id,
            "links": [{"definition_id": cost_id}],
        },
        headers=_auth(token),
    )
    assert response.status_code == 201
    return response.json()


async def test_transfer_to_a_contact_pays_the_oldest_unpaid_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Pay Contact Wallet")
    contact_id = await _create_wallet(client, token, "Cost Chiara", "contact")
    cost_id = await _create_cost(client, token, name="Chiara Monthly Cost")

    # Each new linked Transfer pays the oldest Unpaid Occurrence: the
    # sequence is consumed in order, 2030-03-01, 2030-04-01, 2030-05-01.
    first = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
    )
    assert first["type"] == "transfer"
    assert [link["definition_id"] for link in first["links"]] == [cost_id]
    assert first["links"][0]["occurrence_date"] == "2030-03-01"
    second = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id, date="2030-04-05"
    )
    assert second["links"][0]["occurrence_date"] == "2030-04-01"
    third = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id, date="2030-05-05"
    )
    assert third["links"][0]["occurrence_date"] == "2030-05-01"


async def test_transfer_link_reads_and_next_unpaid_flow_without_special_casing(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Read Transfer Wallet")
    contact_id = await _create_wallet(client, token, "Read Transfer Contact", "contact")
    cost_id = await _create_cost(client, token, name="Read Transfer Rent")
    created = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
    )

    async def picker_date() -> str:
        costs = (await client.get("/recurring-costs", headers=_auth(token))).json()
        return next(
            cost["next_unpaid_occurrence_date"]
            for cost in costs
            if cost["id"] == cost_id
        )

    # The ledger row carries the pin like any linked Transaction...
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == created["id"])
    assert body["type"] == "transfer"
    assert [link["definition_id"] for link in body["links"]] == [cost_id]
    assert body["links"][0]["occurrence_date"] == "2030-03-01"

    # ...the definition's ledger filter/jump finds it (issue #86)...
    filtered = await client.get(
        "/transactions", params={"recurring_cost_id": cost_id}, headers=_auth(token)
    )
    assert [row["id"] for row in filtered.json()["items"]] == [created["id"]]

    # ...and the paid set advances: the picker's next Unpaid moves on.
    assert await picker_date() == "2030-04-01"


async def test_editing_the_transfer_date_does_not_reassign_the_pin(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Transfer Pin Wallet")
    contact_id = await _create_wallet(client, token, "Transfer Pin Contact", "contact")
    cost_id = await _create_cost(client, token, name="Transfer Pin Rent")
    first = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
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
        await _create_linked_transfer_to_contact(
            client, token, wallet_id, contact_id, cost_id, date="2030-06-12"
        )
    )["links"][0]["occurrence_date"] == "2030-04-01"


async def test_unlinking_a_transfer_frees_the_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Transfer Unlink Wallet")
    contact_id = await _create_wallet(client, token, "Transfer Unlink Contact", "contact")
    cost_id = await _create_cost(client, token, name="Transfer Unlink Rent")
    first = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
    )
    await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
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
        await _create_linked_transfer_to_contact(
            client, token, wallet_id, contact_id, cost_id
        )
    )["links"][0]["occurrence_date"] == "2030-03-01"


async def test_relinking_a_transfer_pays_the_freed_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Transfer Relink Wallet")
    contact_id = await _create_wallet(client, token, "Transfer Relink Contact", "contact")
    first_cost = await _create_cost(client, token, name="Transfer First")
    second_cost = await _create_cost(client, token, name="Transfer Second")
    linked = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, first_cost
    )
    assert linked["links"][0]["occurrence_date"] == "2030-03-01"

    # Moving the Transfer to the other cost pays the other cost's oldest
    # Unpaid Occurrence; the first cost's pin is freed.
    switched = await client.patch(
        f"/transactions/{linked['id']}",
        json={"links": [{"definition_id": second_cost}]},
        headers=_auth(token),
    )
    assert switched.status_code == 200
    assert [link["definition_id"] for link in switched.json()["links"]] == [second_cost]
    assert switched.json()["links"][0]["occurrence_date"] == "2030-03-01"
    assert (
        await _create_linked_transfer_to_contact(
            client, token, wallet_id, contact_id, first_cost
        )
    )["links"][0]["occurrence_date"] == "2030-03-01"
    assert (
        await _create_linked_transfer_to_contact(
            client, token, wallet_id, contact_id, second_cost
        )
    )["links"][0]["occurrence_date"] == "2030-04-01"


async def test_deleting_a_linked_transfer_frees_the_occurrence(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Transfer Delete Wallet")
    contact_id = await _create_wallet(client, token, "Transfer Delete Contact", "contact")
    cost_id = await _create_cost(client, token, name="Transfer Delete Rent")
    first = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
    )
    await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
    )

    response = await client.delete(
        f"/transactions/{first['id']}", headers=_auth(token)
    )
    assert response.status_code == 200

    assert (
        await _create_linked_transfer_to_contact(
            client, token, wallet_id, contact_id, cost_id
        )
    )["links"][0]["occurrence_date"] == "2030-03-01"


async def test_deleting_a_recurring_cost_severs_a_transfer_link(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Sever Transfer Wallet")
    contact_id = await _create_wallet(client, token, "Sever Transfer Contact", "contact")
    cost_id = await _create_cost(client, token, name="Sever Transfer Rent")
    linked = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
    )

    response = await client.post(
        f"/recurring-costs/{cost_id}/freeze", headers=_auth(token)
    )
    assert response.status_code == 200

    # The Transfer keeps its link: recurring_cost_id and occurrence_date
    # survive (ADR-0028).
    items = (await client.get("/transactions", headers=_auth(token))).json()["items"]
    body = next(item for item in items if item["id"] == linked["id"])
    assert [link["definition_id"] for link in body["links"]] == [cost_id]
    assert body["links"][0]["occurrence_date"] is not None


async def test_a_skipped_occurrence_is_never_pinned_by_a_transfer_link(
    client: AsyncClient,
) -> None:
    token = await _login(client)
    wallet_id = await _create_wallet(client, token, "Transfer Skip Wallet")
    contact_id = await _create_wallet(client, token, "Transfer Skip Contact", "contact")
    cost_id = await _create_cost(client, token, name="Transfer Skip Rent")

    # The user excuses 2030-03-01 (ADR-0016): the link walk steps over it.
    skipped = await client.put(
        f"/recurring-costs/{cost_id}/occurrences/2030-03-01",
        json={"skipped": True},
        headers=_auth(token),
    )
    assert skipped.status_code == 200

    # The linked Transfer pays the next Unpaid Occurrence instead — a
    # Skipped one is never paid; un-skipping comes first.
    linked = await _create_linked_transfer_to_contact(
        client, token, wallet_id, contact_id, cost_id
    )
    assert linked["links"][0]["occurrence_date"] == "2030-04-01"


async def test_transfer_cost_link_rules_reject_non_qualifying_pairs(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Rule Wallet")
    other_id = await _create_wallet(client, token, "Rule Other")
    contact_id = await _create_wallet(client, token, "Rule Contact", "contact")
    other_contact_id = await _create_wallet(
        client, token, "Rule Other Contact", "contact"
    )
    cost_id = await _create_cost(client, token, name="Rule Rent")

    # Own↔own, Contact↔Contact, and the wrong direction (money in from a
    # Contact Wallet would be a Recurring Income) never qualify (ADR-0027).
    for source_id, destination_id, message in (
        (wallet_id, other_id, "one of your own Wallets and a Contact Wallet"),
        (contact_id, other_contact_id, "between two Contact Wallets"),
        (contact_id, wallet_id, "destination is a Contact Wallet"),
    ):
        response = await client.post(
            "/transactions",
            json={
                "type": "transfer",
                "amount": "300.00",
                "date": "2030-03-05",
                "source_wallet_id": source_id,
                "destination_wallet_id": destination_id,
                "links": [{"definition_id": cost_id}],
            },
            headers=_auth(token),
        )
        assert response.status_code == 422, (source_id, destination_id)
        assert message in response.json()["detail"], response.json()["detail"]
        # Only the wrong direction is about this definition: the other
        # two pairs carry no link at all, whatever it names.
        assert response.json()["params"] == (
            {"name": "Rule Rent"} if source_id == contact_id and destination_id == wallet_id else {}
        )


async def test_editing_a_cost_link_onto_a_transfer_follows_the_pair_rule(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Edit Rule Wallet")
    other_id = await _create_wallet(client, token, "Edit Rule Other")
    contact_id = await _create_wallet(client, token, "Edit Rule Contact", "contact")
    cost_id = await _create_cost(client, token, name="Edit Rule Rent")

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
        json={"links": [{"definition_id": cost_id}]},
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

    # The same rejection rides a money-in (Contact → own) Transfer: its
    # matching kind is a Recurring Income, not a Recurring Cost.
    incoming = await client.post(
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
    assert incoming.status_code == 201
    wrong_direction = await client.patch(
        f"/transactions/{incoming.json()['id']}",
        json={"links": [{"definition_id": cost_id}]},
        headers=_auth(token),
    )
    assert wrong_direction.status_code == 422

    # And the matching edit lands: a plain Transfer to a Contact Wallet can
    # take the cost link on a later edit, pinning the oldest Unpaid
    # Occurrence at that moment.
    qualifying = await client.post(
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
    assert qualifying.status_code == 201
    linked = await client.patch(
        f"/transactions/{qualifying.json()['id']}",
        json={"links": [{"definition_id": cost_id}]},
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
        "/recurring-costs",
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
    """An Expense carrying `links`, asserting the create succeeded."""
    response = await client.post(
        "/transactions",
        json={
            "type": "expense",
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
        "/recurring-costs", params={"include_frozen": "true"}, headers=_auth(token)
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
    assert [link["kind"] for link in recorded["links"]] == ["cost", "cost"]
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
        f"/recurring-costs/{internet}/occurrences/2030-04-01",
        json={"skipped": True},
        headers=_auth(token),
    )
    assert skipped.status_code == 200

    recorded = await _record(client, token, wallet_id, _new(internet, internet))

    assert _paid(recorded) == [(internet, "2030-03-01"), (internet, "2030-05-01")]


async def test_a_transfer_to_a_contact_wallet_carries_several_links(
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
            "source_wallet_id": wallet_id,
            "destination_wallet_id": contact_id,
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
    frozen = await client.post(f"/recurring-costs/{gym}/freeze", headers=_auth(token))
    assert frozen.status_code == 200
    recorded = await _record(client, token, wallet_id, _new(internet))
    other = await _record(client, token, wallet_id, _new(internet))
    kept = {"link_id": recorded["links"][0]["id"]}

    refusals = (
        # a frozen definition takes no new link (ADR-0028)
        # — and the refusal names it (story 24)
        ([{"definition_id": gas}, {"definition_id": gym}], 422,
         "transaction.frozen_recurring_cost", {"name": "Atomic Gym"}),
        # a link of another Transaction
        ([kept, {"definition_id": gas}, {"link_id": other["links"][0]["id"]}], 422,
         "transaction.link_not_on_transaction", {}),
        # the same link named twice: its own rule, naming what it pays
        ([kept, kept], 422, "transaction.link_listed_twice", {"name": "Atomic Internet"}),
        # a definition that does not exist (ADR-0003): still a 403, and
        # the rule names itself so the form can say it at the links
        ([kept, {"definition_id": gas}, {"definition_id": 999_999_999}], 403,
         "transaction.recurring_cost_not_found", {}),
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
    await client.post(f"/recurring-costs/{gym}/freeze", headers=_auth(token))
    existing = await _record(client, token, wallet_id, _new(internet))

    for links, status, code, params in (
        ([{"definition_id": internet}, {"definition_id": gym}], 422,
         "transaction.frozen_recurring_cost", {"name": "Atomic Create Gym"}),
        # a new Transaction has no link of its own to keep
        ([{"definition_id": internet}, {"link_id": existing["links"][0]["id"]}], 422,
         "transaction.link_not_on_transaction", {}),
        ([{"definition_id": internet}, {"definition_id": 999_999_999}], 403,
         "transaction.recurring_cost_not_found", {}),
    ):
        response = await client.post(
            "/transactions",
            json={
                "type": "expense",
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

    for entry in ({}, {"link_id": 1, "definition_id": internet}, {"kind": "cost", "definition_id": internet}):
        response = await client.post(
            "/transactions",
            json={
                "type": "expense",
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
        "/recurring-incomes",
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
            "type": "expense",
            "amount": "10.00",
            "date": "2030-02-15",
            "wallet_id": wallet_id,
            "links": _new(stray.json()["id"]),
        },
        headers=_auth(token),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "transaction.income_link_income_only"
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
    frozen = await client.post(f"/recurring-costs/{gym}/freeze", headers=_auth(token))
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
    assert again.json()["code"] == "transaction.frozen_recurring_cost"


# --- What the next links would pay (ADR-0041, issue #166) -------------------
#
# The form names the Occurrence each new link row will pay before the Save:
# the read answers the next N for one definition, under the write's rules.


async def _would_pay(
    client: AsyncClient,
    token: str,
    definition_id: int,
    count: int,
    freed: tuple[int, ...] = (),
) -> list[str]:
    response = await client.get(
        f"/recurring-costs/{definition_id}/next-unpaid-occurrences",
        params={"count": count, "freed_link_id": list(freed)},
        headers=_auth(token),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_next_unpaid_occurrences_are_what_a_save_then_pins(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Preview Wallet")
    internet = await _definition(client, token, "Preview Internet")
    skipped = await client.put(
        f"/recurring-costs/{internet}/occurrences/2030-04-01",
        json={"skipped": True},
        headers=_auth(token),
    )
    assert skipped.status_code == 200
    await _record(client, token, wallet_id, _new(internet))  # pays March

    # April is Skipped and March Paid: both are stepped over.
    preview = await _would_pay(client, token, internet, 3)

    assert preview == ["2030-05-01", "2030-06-01", "2030-07-01"]
    recorded = await _record(client, token, wallet_id, _new(internet, internet, internet))
    assert [date for _, date in _paid(recorded)] == preview


async def test_the_links_an_edit_drops_count_as_freed_in_the_preview(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    wallet_id = await _create_wallet(client, token, "Freed Wallet")
    internet = await _definition(client, token, "Freed Internet")
    first = await _record(client, token, wallet_id, _new(internet))  # pays March
    await _record(client, token, wallet_id, _new(internet))  # pays April
    march_link = first["links"][0]["id"]

    assert await _would_pay(client, token, internet, 2) == ["2030-05-01", "2030-06-01"]
    preview = await _would_pay(client, token, internet, 2, freed=(march_link,))

    assert preview == ["2030-03-01", "2030-05-01"]
    edited = await client.patch(
        f"/transactions/{first['id']}",
        json={"links": _new(internet, internet)},
        headers=_auth(token),
    )
    assert [date for _, date in _paid(edited.json())] == preview


async def test_the_preview_follows_the_rules_of_the_definition(
    client: AsyncClient,
) -> None:
    token = await _fresh(client)
    other = await _fresh(client)
    internet = await _definition(client, token, "Rules Internet")

    # Another Account's definition is not found (ADR-0003).
    foreign = await client.get(
        f"/recurring-costs/{internet}/next-unpaid-occurrences",
        params={"count": 1},
        headers=_auth(other),
    )
    assert foreign.status_code == 403
    # The count is at least one.
    none = await client.get(
        f"/recurring-costs/{internet}/next-unpaid-occurrences",
        params={"count": 0},
        headers=_auth(token),
    )
    assert none.status_code == 422
    # One Occurrence when no count is given.
    default = await client.get(
        f"/recurring-costs/{internet}/next-unpaid-occurrences", headers=_auth(token)
    )
    assert default.json() == ["2030-03-01"]
    # A frozen definition takes no link (ADR-0028): nothing would be paid.
    await client.post(f"/recurring-costs/{internet}/freeze", headers=_auth(token))
    assert await _would_pay(client, token, internet, 2) == []
