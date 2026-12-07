"""Undo of a deleted Transaction that paid several Occurrences — issue
#170, ADR-0031 and ADR-0041, through the HTTP seam.

The client keeps the row it deleted and sends it back: every Recurring
link returns on the Occurrence it paid, in the order it had, or the undo
fails as a whole — when one of those Occurrences was paid by another
Transaction in the meantime — and nothing comes back.

Each case runs in a fresh Account (the two kinds number their definitions
apart, and names need not be unique across the suite). Definitions are
monthly from 2030-03-01: the Occurrences are 2030-03-01, 2030-04-01, ...
"""

from httpx import AsyncClient

from account_helpers import Auth, create_wallet, register_person

_KEPT = (
    "id",
    "type",
    "amount",
    "date",
    "wallet_id",
    "source_wallet_id",
    "destination_wallet_id",
    "category_id",
    "links",
    "description",
    "latitude",
    "longitude",
    "place_name",
    "place_id",
)


async def _fresh(client: AsyncClient) -> Auth:
    return (await register_person(client, "undo", prefix="undo-links")).auth


async def _definition(client: AsyncClient, auth: Auth, name: str, *, side: str = "costs") -> int:
    response = await client.post(
        f"/recurring-{side}",
        json={
            "name": name,
            "amount": "50.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2030-03-01",
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _record(client: AsyncClient, auth: Auth, **fields: object) -> dict:
    response = await client.post(
        "/transactions",
        json={"amount": "200.00", "date": "2030-02-15", **fields},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _delete(client: AsyncClient, auth: Auth, transaction: dict) -> None:
    response = await client.delete(f"/transactions/{transaction['id']}", headers=auth)
    assert response.status_code == 200, response.text


async def _undo(client: AsyncClient, auth: Auth, kept: dict):
    """Send the deleted row back as the app does: the fields it kept, the
    links exactly as the server gave them."""
    return await client.post(
        "/transactions/undo",
        json={field: kept[field] for field in _KEPT},
        headers=auth,
    )


async def _in_ledger(client: AsyncClient, auth: Auth, wallet_id: int) -> list[dict]:
    response = await client.get(
        "/transactions", params={"wallet_id": wallet_id}, headers=auth
    )
    return response.json()["items"]


async def _next_unpaid(
    client: AsyncClient, auth: Auth, definition_id: int, *, side: str = "costs"
) -> str | None:
    response = await client.get(f"/recurring-{side}", headers=auth)
    return next(
        row["next_unpaid_occurrence_date"]
        for row in response.json()
        if row["id"] == definition_id
    )


def _paid(transaction: dict) -> list[tuple[str, int, str]]:
    return [
        (link["kind"], link["definition_id"], link["occurrence_date"])
        for link in transaction["links"]
    ]


def _new(*definition_ids: int) -> list[dict]:
    return [{"definition_id": definition_id} for definition_id in definition_ids]


async def test_undo_brings_back_every_link_on_the_occurrence_it_paid(
    client: AsyncClient,
) -> None:
    auth = await _fresh(client)
    wallet_id = (await create_wallet(client, auth, "Bank", type="checking"))["id"]
    internet = await _definition(client, auth, "Internet")
    gas = await _definition(client, auth, "Gas")
    deleted = await _record(
        client, auth, type="expense", wallet_id=wallet_id, links=_new(internet, gas, internet)
    )
    await _delete(client, auth, deleted)
    assert await _next_unpaid(client, auth, internet) == "2030-03-01"

    undo = await _undo(client, auth, deleted)

    assert undo.status_code == 201, undo.text
    assert undo.json()["id"] == deleted["id"]
    assert _paid(undo.json()) == [
        ("cost", internet, "2030-03-01"),
        ("cost", gas, "2030-03-01"),
        ("cost", internet, "2030-04-01"),
    ]
    [back] = await _in_ledger(client, auth, wallet_id)
    assert _paid(back) == _paid(undo.json())
    assert await _next_unpaid(client, auth, internet) == "2030-05-01"
    assert await _next_unpaid(client, auth, gas) == "2030-04-01"


async def test_undo_keeps_the_pins_even_when_an_older_occurrence_is_free(
    client: AsyncClient,
) -> None:
    """The pins are replayed, not resolved again: a Transaction that paid
    April and May returns on April and May though March is Unpaid by now."""
    auth = await _fresh(client)
    wallet_id = (await create_wallet(client, auth, "Bank", type="checking"))["id"]
    rent = await _definition(client, auth, "Rent")
    march = await _record(client, auth, type="expense", wallet_id=wallet_id, links=_new(rent))
    deleted = await _record(
        client, auth, type="expense", wallet_id=wallet_id, links=_new(rent, rent)
    )
    await _delete(client, auth, march)
    await _delete(client, auth, deleted)

    undo = await _undo(client, auth, deleted)

    assert undo.status_code == 201, undo.text
    assert _paid(undo.json()) == [("cost", rent, "2030-04-01"), ("cost", rent, "2030-05-01")]
    assert await _next_unpaid(client, auth, rent) == "2030-03-01"


async def test_undo_of_a_transfer_from_a_contact_brings_back_its_income_links(
    client: AsyncClient,
) -> None:
    auth = await _fresh(client)
    chiara = (await create_wallet(client, auth, "Chiara"))["id"]
    bank = (await create_wallet(client, auth, "Bank", type="checking"))["id"]
    internet = await _definition(client, auth, "Internet", side="incomes")
    gas = await _definition(client, auth, "Gas", side="incomes")
    deleted = await _record(
        client,
        auth,
        type="transfer",
        source_wallet_id=chiara,
        destination_wallet_id=bank,
        links=_new(internet, gas),
    )
    await _delete(client, auth, deleted)

    undo = await _undo(client, auth, deleted)

    assert undo.status_code == 201, undo.text
    assert _paid(undo.json()) == [
        ("income", internet, "2030-03-01"),
        ("income", gas, "2030-03-01"),
    ]
    assert await _next_unpaid(client, auth, gas, side="incomes") == "2030-04-01"


async def test_undo_fails_as_a_whole_when_one_occurrence_was_paid_meanwhile(
    client: AsyncClient,
) -> None:
    auth = await _fresh(client)
    wallet_id = (await create_wallet(client, auth, "Bank", type="checking"))["id"]
    internet = await _definition(client, auth, "Internet")
    gas = await _definition(client, auth, "Gas")
    deleted = await _record(
        client, auth, type="expense", wallet_id=wallet_id, links=_new(internet, gas, internet)
    )
    await _delete(client, auth, deleted)
    other = await _record(client, auth, type="expense", wallet_id=wallet_id, links=_new(gas))
    assert _paid(other) == [("cost", gas, "2030-03-01")]

    undo = await _undo(client, auth, deleted)

    assert undo.status_code == 422
    assert undo.json()["code"] == "transaction.occurrence_paid"
    # Which of the three links it is (story 24).
    assert undo.json()["params"] == {"name": "Gas", "date": "2030-03-01"}
    # Nothing of it is back: not the Transaction, not the links that were free.
    assert [row["id"] for row in await _in_ledger(client, auth, wallet_id)] == [other["id"]]
    assert await _next_unpaid(client, auth, internet) == "2030-03-01"
    assert await _next_unpaid(client, auth, gas) == "2030-04-01"

    # Once that Occurrence is free again, the same undo goes through.
    await _delete(client, auth, other)
    again = await _undo(client, auth, deleted)
    assert again.status_code == 201, again.text
    assert _paid(again.json()) == _paid(deleted)


async def test_undo_refuses_the_same_occurrence_twice_in_one_transaction(
    client: AsyncClient,
) -> None:
    """A row the app never kept: two links on one Occurrence. It is refused
    by name before anything is written, not left to the unique index."""
    auth = await _fresh(client)
    wallet_id = (await create_wallet(client, auth, "Bank", type="checking"))["id"]
    rent = await _definition(client, auth, "Rent")
    deleted = await _record(client, auth, type="expense", wallet_id=wallet_id, links=_new(rent))
    await _delete(client, auth, deleted)

    undo = await _undo(client, auth, {**deleted, "links": deleted["links"] * 2})

    assert undo.status_code == 422
    assert undo.json()["code"] == "transaction.link_occurrence_twice"
    assert undo.json()["params"] == {"name": "Rent", "date": "2030-03-01"}
    assert await _in_ledger(client, auth, wallet_id) == []
    assert await _next_unpaid(client, auth, rent) == "2030-03-01"


async def test_undo_says_which_definition_was_frozen_or_removed_meanwhile(
    client: AsyncClient,
) -> None:
    """The definition one of the links paid no longer takes a link: the
    refusal names it while it exists (story 24), and once it is gone it is
    the 403 of any missing row (ADR-0003), with the rule's code."""
    auth = await _fresh(client)
    wallet_id = (await create_wallet(client, auth, "Bank", type="checking"))["id"]
    internet = await _definition(client, auth, "Internet")
    gas = await _definition(client, auth, "Gas")
    deleted = await _record(
        client, auth, type="expense", wallet_id=wallet_id, links=_new(internet, gas)
    )
    await _delete(client, auth, deleted)
    frozen = await client.post(f"/recurring-costs/{gas}/freeze", headers=auth)
    assert frozen.status_code == 200, frozen.text

    undo = await _undo(client, auth, deleted)

    assert undo.status_code == 422
    assert undo.json()["code"] == "transaction.frozen_recurring_cost"
    assert undo.json()["params"] == {"name": "Gas"}
    assert await _in_ledger(client, auth, wallet_id) == []

    removed = await client.delete(f"/recurring-costs/{gas}", headers=auth)
    assert removed.status_code in (200, 204), removed.text
    undo = await _undo(client, auth, deleted)

    assert undo.status_code == 403
    assert undo.json()["code"] == "transaction.recurring_cost_not_found"
    assert await _in_ledger(client, auth, wallet_id) == []
    assert await _next_unpaid(client, auth, internet) == "2030-03-01"


async def test_undo_names_the_link_of_a_kind_the_transaction_cannot_carry(
    client: AsyncClient,
) -> None:
    auth = await _fresh(client)
    wallet_id = (await create_wallet(client, auth, "Bank", type="checking"))["id"]
    salary = await _definition(client, auth, "Salary", side="incomes")
    deleted = await _record(client, auth, type="expense", wallet_id=wallet_id)
    await _delete(client, auth, deleted)

    undo = await _undo(
        client,
        auth,
        {
            **deleted,
            "links": [
                {"kind": "income", "definition_id": salary, "occurrence_date": "2030-03-01"}
            ],
        },
    )

    assert undo.status_code == 422
    assert undo.json()["code"] == "transaction.income_link_income_only"
    assert undo.json()["params"] == {"name": "Salary"}
    assert await _in_ledger(client, auth, wallet_id) == []
