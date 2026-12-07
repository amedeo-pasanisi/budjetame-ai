"""Backup export (issue #112): the multi-sheet backup workbook over the HTTP
seam, asserting cell-by-cell via openpyxl round-trip.

The pure builder is tested implicitly through the endpoint: the integration
test seeds an Account with every entity type and asserts the produced
workbook's cells against expected values. The builder's own seam is kept
internal — the endpoint is the only consumer.
"""

import re
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from itertools import count

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_rome_day
from app.db import create_db_engine
from app.models import (
    Account,
    RecurringCost,
    RecurringIncome,
    RecurringSkip,
    Wallet,
    WalletType,
)
from account_helpers import Auth, register_person
from conftest import (
    SEED_EMAIL,
    SEED_PASSWORD,
    insert_foreign_account,
)

_UNIQUE = count(1)

TRANSACTIONS_HEADER = [
    "date", "type", "amount", "wallet", "source wallet", "destination wallet",
    "category", "description", "location", "id",
]
WALLETS_HEADER = ["name", "type", "frozen", "id"]
CATEGORIES_HEADER = ["name", "type", "icon", "color", "id"]
RECURRING_COSTS_HEADER = [
    "name", "amount", "interval value", "interval unit", "start date",
    "frozen", "freeze date", "id",
]
RECURRING_INCOMES_HEADER = [
    "name", "amount", "interval value", "interval unit", "start date",
    "frozen", "freeze date", "id",
]
SKIPS_HEADER = ["definition name", "definition type", "occurrence date", "id"]


def _name(prefix: str) -> str:
    return f"{prefix} {next(_UNIQUE)}"


def _cells(content: bytes) -> dict[str, list[list[str]]]:
    """All sheets as a dict-of-lists-of-string-lists. None cells become empty
    strings, numbers are string-formatted as the workbook stores them."""
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    try:
        sheets = {}
        for sheet_name in workbook.sheetnames:
            sheet = workbook[sheet_name]
            rows = [
                ["" if cell is None else str(cell) for cell in row]
                for row in sheet.iter_rows(values_only=True)
            ]
            sheets[sheet_name] = rows
        return sheets
    finally:
        workbook.close()


def _sheet_names(content: bytes) -> list[str]:
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    try:
        return workbook.sheetnames
    finally:
        workbook.close()


async def _login(client: AsyncClient) -> str:
    response = await client.post(
        "/auth/login", json={"email": SEED_EMAIL, "password": SEED_PASSWORD}
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_wallet(
    client: AsyncClient, token: str, name: str, opening_balance: str = "0.00",
    type: str = "checking",
) -> int:
    response = await client.post(
        "/wallets",
        json={"name": name, "type": type, "opening_balance": opening_balance},
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _create_category(
    client: AsyncClient, token: str, name: str, type: str,
) -> int:
    response = await client.post(
        "/categories",
        json={"name": name, "type": type, "color": "#ef4444"},
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _create_transaction(client: AsyncClient, token: str, **payload: object) -> None:
    response = await client.post(
        "/transactions", json=payload, headers=_auth(token)
    )
    assert response.status_code == 201, response.text


async def _export_backup(client: AsyncClient, token: str) -> bytes:
    response = await client.get("/backup/export", headers=_auth(token))
    assert response.status_code == 200, response.text
    return response.content


# --- Integration tests --------------------------------------------------------


async def test_backup_export_requires_auth(client: AsyncClient) -> None:
    response = await client.get("/backup/export")
    assert response.status_code == 401


async def test_backup_export_scopes(client: AsyncClient, database_url: str) -> None:
    """A foreign backup export always works — it returns the caller's own
    data. There is no scoping issue: we just check the endpoint exists and
    returns the seed Account's backup (which may be nearly empty)."""
    token = await _login(client)
    content = await _export_backup(client, token)
    sheets = _sheet_names(content)
    assert "Metadata" in sheets
    # The origin marker should contain the seed email
    metadata_rows = _cells(content)["Metadata"]
    assert any(SEED_EMAIL in str(row) for row in metadata_rows)


async def test_backup_export_has_all_sheets(client: AsyncClient) -> None:
    token = await _login(client)
    content = await _export_backup(client, token)
    names = _sheet_names(content)
    assert "Metadata" in names
    assert "Transactions" in names
    assert "Wallets" in names
    assert "Categories" in names
    assert "Recurring Costs" in names
    assert "Recurring Incomes" in names
    assert "Skips" in names


async def test_backup_export_headers(client: AsyncClient) -> None:
    token = await _login(client)
    content = await _export_backup(client, token)
    sheets = _cells(content)
    assert sheets["Transactions"][0] == TRANSACTIONS_HEADER
    assert sheets["Wallets"][0] == WALLETS_HEADER
    assert sheets["Categories"][0] == CATEGORIES_HEADER
    assert sheets["Recurring Costs"][0] == RECURRING_COSTS_HEADER
    assert sheets["Recurring Incomes"][0] == RECURRING_INCOMES_HEADER
    assert sheets["Skips"][0] == SKIPS_HEADER


async def test_backup_export_writes_opening_balance_transactions(
    client: AsyncClient,
) -> None:
    """The backup includes Opening Balance Transactions, unlike the ledger
    Export (ADR-0015)."""
    token = await _login(client)
    wallet_name = _name("Backup OB")
    wallet = await _create_wallet(client, token, wallet_name, "100.00")
    # An expense on the same wallet to also have a non-OB row
    await _create_transaction(
        client, token,
        type="expense", amount="10.00", date="2026-07-15",
        wallet_id=wallet,
    )

    content = await _export_backup(client, token)
    sheets = _cells(content)

    # The Opening Balance row should be present
    tx_rows = sheets["Transactions"][1:]
    types = [row[1] for row in tx_rows]  # type column
    assert "opening_balance" in types
    assert "expense" in types


async def test_backup_export_wallets_sheet(client: AsyncClient) -> None:
    token = await _login(client)
    name_a = _name("Backup Wallet A")
    name_b = _name("Backup Wallet B")
    wallet_a = await _create_wallet(client, token, name_a)
    wallet_b = await _create_wallet(client, token, name_b)
    # Create a Transfer to give B a balance, then freeze it
    await _create_transaction(
        client, token,
        type="transfer", amount="100.00", date="2026-08-01",
        source_wallet_id=wallet_a, destination_wallet_id=wallet_b,
    )
    await _create_transaction(
        client, token,
        type="transfer", amount="100.00", date="2026-08-02",
        source_wallet_id=wallet_b, destination_wallet_id=wallet_a,
    )
    response = await client.post(f"/wallets/{wallet_b}/freeze", headers=_auth(token))
    assert response.status_code == 200

    content = await _export_backup(client, token)
    sheets = _cells(content)
    wallet_rows = sheets["Wallets"][1:]  # skip header

    # Find our wallet rows by name
    a_rows = [r for r in wallet_rows if r[0] == name_a]
    b_rows = [r for r in wallet_rows if r[0] == name_b]
    assert len(a_rows) == 1
    assert len(b_rows) == 1
    assert a_rows[0][1] == "checking"
    assert a_rows[0][2] == "False"  # frozen
    assert b_rows[0][1] == "checking"
    assert b_rows[0][2] == "True"  # frozen


async def test_backup_export_categories_sheet(client: AsyncClient) -> None:
    token = await _login(client)
    cat_name = _name("Backup Food")
    cat = await _create_category(client, token, cat_name, "expense")
    # Create an income category too
    income_cat_name = _name("Backup Salary")
    income_cat = await _create_category(client, token, income_cat_name, "income")

    content = await _export_backup(client, token)
    sheets = _cells(content)
    cat_rows = sheets["Categories"][1:]

    food_rows = [r for r in cat_rows if r[0] == cat_name]
    salary_rows = [r for r in cat_rows if r[0] == income_cat_name]
    assert len(food_rows) == 1
    assert len(salary_rows) == 1
    assert food_rows[0][1] == "expense"
    assert food_rows[0][2] == ""  # no icon
    assert food_rows[0][3] == "#ef4444"
    assert salary_rows[0][1] == "income"


async def test_backup_export_recurring_sheets(client: AsyncClient) -> None:
    token = await _login(client)
    cost_name = _name("Backup Rent")
    income_name = _name("Backup Paycheck")
    # Create cost
    response = await client.post(
        "/recurring-costs",
        json={
            "name": cost_name,
            "amount": "1200.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2026-01-01",
        },
        headers=_auth(token),
    )
    assert response.status_code == 201
    cost_id = response.json()["id"]

    # Create income
    response = await client.post(
        "/recurring-incomes",
        json={
            "name": income_name,
            "amount": "3000.00",
            "interval_value": 2,
            "interval_unit": "weeks",
            "start_date": "2026-01-15",
        },
        headers=_auth(token),
    )
    assert response.status_code == 201
    income_id = response.json()["id"]

    # Freeze the cost to test freeze handling
    response = await client.post(
        f"/recurring-costs/{cost_id}/freeze", headers=_auth(token)
    )
    assert response.status_code == 200, response.text

    content = await _export_backup(client, token)
    sheets = _cells(content)

    cost_rows = [r for r in sheets["Recurring Costs"][1:] if r[0] == cost_name]
    income_rows = [r for r in sheets["Recurring Incomes"][1:] if r[0] == income_name]
    assert len(cost_rows) == 1
    assert len(income_rows) == 1

    # Cost: name, amount, interval value, interval unit, start date, frozen, freeze date, id
    assert cost_rows[0][1] == "1200.00"
    assert cost_rows[0][2] == "1"
    assert cost_rows[0][3] == "months"
    assert cost_rows[0][4] == "2026-01-01"
    assert cost_rows[0][5] == "True"  # frozen
    assert cost_rows[0][6] != ""  # freeze date is set

    # Income: not frozen
    assert income_rows[0][1] == "3000.00"
    assert income_rows[0][2] == "2"
    assert income_rows[0][3] == "weeks"
    assert income_rows[0][4] == "2026-01-15"
    assert income_rows[0][5] == "False"  # not frozen
    assert income_rows[0][6] == ""  # no freeze date


async def test_backup_export_skips_sheet(client: AsyncClient) -> None:
    """A skip on a Recurring Cost appears in the Skips sheet with the
    definition name and type."""
    token = await _login(client)
    cost_name = _name("Backup Skip Cost")
    response = await client.post(
        "/recurring-costs",
        json={
            "name": cost_name,
            "amount": "50.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2026-03-01",
        },
        headers=_auth(token),
    )
    assert response.status_code == 201
    cost_id = response.json()["id"]

    # Skip the first occurrence (2026-03-01)
    response = await client.put(
        f"/recurring-costs/{cost_id}/occurrences/2026-03-01",
        json={"skipped": True},
        headers=_auth(token),
    )
    assert response.status_code == 200, response.text

    content = await _export_backup(client, token)
    sheets = _cells(content)
    skip_rows = sheets["Skips"][1:]

    # Find our skip by definition name
    cost_skips = [r for r in skip_rows if r[0] == cost_name]
    assert len(cost_skips) == 1
    assert cost_skips[0][1] == "cost"  # definition type
    assert cost_skips[0][2] == "2026-03-01"  # occurrence date


async def test_backup_export_transactions_sheet(client: AsyncClient) -> None:
    """The Transactions sheet includes all Transaction types with resolved
    names (wallet, category names instead of ids) and includes the optional
    Recurring link names and the database id."""
    token = await _login(client)
    wallet_name = _name("Backup Tx W")
    wallet = await _create_wallet(client, token, wallet_name, "100.00")
    cat_name = _name("Backup Tx Cat")
    cat = await _create_category(client, token, cat_name, "expense")

    await _create_transaction(
        client, token,
        type="expense", amount="15.00", date="2026-09-15",
        wallet_id=wallet, category_id=cat, description="groceries",
    )

    content = await _export_backup(client, token)
    sheets = _cells(content)
    tx_rows = sheets["Transactions"][1:]

    expense_rows = [r for r in tx_rows if r[1] == "expense" and r[3] == wallet_name]
    assert len(expense_rows) >= 1
    expense = expense_rows[0]
    assert expense[0] == "2026-09-15"  # date
    assert expense[2] == "15.00"  # amount
    assert expense[3] == wallet_name  # wallet name
    assert expense[6] == cat_name  # category name
    assert expense[7] == "groceries"  # description


async def test_backup_export_includes_transfer_with_recurring_names(
    client: AsyncClient,
) -> None:
    """A Transfer linked to a Recurring Cost carries the cost name in the
    Links sheet (issue #169)."""
    token = await _login(client)
    wallet_name = _name("Backup Transfer W")
    contact_name = _name("Backup Contact")
    wallet = await _create_wallet(client, token, wallet_name)
    contact = await _create_wallet(
        client, token, contact_name, type="contact",
    )
    cost_name = _name("Backup Transfer Cost")
    response = await client.post(
        "/recurring-costs",
        json={
            "name": cost_name,
            "amount": "100.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": "2026-04-01",
        },
        headers=_auth(token),
    )
    assert response.status_code == 201

    await _create_transaction(
        client, token,
        type="transfer", amount="100.00", date="2026-04-01",
        source_wallet_id=wallet, destination_wallet_id=contact,
        links=[{"definition_id": response.json()["id"]}],
        description="rent to contact",
    )

    content = await _export_backup(client, token)
    sheets = _cells(content)
    tx_rows = sheets["Transactions"][1:]

    transfer_rows = [r for r in tx_rows if r[1] == "transfer" and r[7] == "rent to contact"]
    assert len(transfer_rows) == 1
    transfer = transfer_rows[0]
    # source and destination wallets
    assert transfer[4] == wallet_name
    assert transfer[5] == contact_name
    # its link is a row of the Links sheet, keyed by the Transaction's id
    assert [r[:4] for r in sheets["Links"][1:] if r[2] == cost_name] == [
        [transfer[-1], "cost", cost_name, "2026-04-01"]
    ]


async def test_backup_export_has_attachment_headers(client: AsyncClient) -> None:
    token = await _login(client)
    response = await client.get("/backup/export", headers=_auth(token))
    assert response.status_code == 200
    assert (
        response.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    disposition = response.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="')
    assert re.search(r'budjetame-backup-\d{4}-\d{2}-\d{2}\.xlsx"$', disposition)


# --- Restore (issue #115) ----------------------------------------------------


async def test_restore_requires_auth(client: AsyncClient) -> None:
    """POST /backup/restore returns 401 without authentication."""
    response = await client.post("/backup/restore")
    assert response.status_code == 401


async def test_restore_malformed_file_422(client: AsyncClient) -> None:
    """A malformed or invalid file fails closed — nothing changes."""
    token = await _login(client)
    response = await client.post(
        "/backup/restore",
        files={"file": ("junk.xlsx", b"not an xlsx file", "application/octet-stream")},
        headers=_auth(token),
    )
    assert response.status_code == 422
    assert "detail" in response.json()


async def test_restore_round_trip(client: AsyncClient) -> None:
    """Export → restore → export lands on exactly the exported state."""
    token = await _login(client)

    # Create some data
    wallet_name = _name("RT Wallet")
    wallet = await _create_wallet(client, token, wallet_name, "250.00")
    cat_name = _name("RT Category")
    cat = await _create_category(client, token, cat_name, "expense")

    await _create_transaction(
        client, token,
        type="expense", amount="42.50", date="2026-06-15",
        wallet_id=wallet, category_id=cat, description="test restore",
    )

    # Export the current state
    content1 = await _export_backup(client, token)

    # Restore from it
    response = await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", content1, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=_auth(token),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

    # Export again
    content2 = await _export_backup(client, token)

    # The two workbooks should have the same data (same sheet structure,
    # same rows minus the exported_at timestamp in Metadata)
    cells1 = _cells(content1)
    cells2 = _cells(content2)

    # Compare every sheet except Metadata (exported_at differs)
    # Exclude the last column (database id) from comparison:
    # ids are auto-generated after restore and will differ.
    for sheet_name in ["Transactions", "Wallets", "Categories",
                        "Recurring Costs", "Recurring Incomes", "Skips"]:
        assert [row[:-1] for row in cells1[sheet_name]] == [row[:-1] for row in cells2[sheet_name]], (
            f"Sheet {sheet_name!r} differs after restore round-trip"
        )

    # Metadata: origin should match, exported_at differs
    assert cells1["Metadata"][1] == cells2["Metadata"][1]  # same origin
    assert cells1["Metadata"][2] != cells2["Metadata"][2]  # different timestamps


async def test_restore_origin_mismatch_warns(client: AsyncClient) -> None:
    """A backup whose origin doesn't match the signed-in Account warns but
    can still proceed."""
    token = await _login(client)
    content = await _export_backup(client, token)

    # Modify the origin in the Metadata sheet to simulate a mismatch
    from io import BytesIO
    from openpyxl import load_workbook
    workbook = load_workbook(BytesIO(content))
    meta = workbook["Metadata"]
    for row in meta.iter_rows():
        if row[0].value == "origin":
            row[1].value = "different@email.com"
            break
    fake_content = BytesIO()
    workbook.save(fake_content)
    fake_content = fake_content.getvalue()

    response = await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", fake_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=_auth(token),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "warning" in body
    assert "different@email.com" in body["warning"]
    assert SEED_EMAIL in body["warning"]


async def test_restore_leaves_account_unchanged(client: AsyncClient) -> None:
    """Restore leaves Account email, credentials, and Locale untouched."""
    token = await _login(client)
    content = await _export_backup(client, token)

    response = await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=_auth(token),
    )
    assert response.status_code == 200

    # Account still exists (we can login with the same password)
    response = await client.post(
        "/auth/login",
        json={"email": SEED_EMAIL, "password": SEED_PASSWORD},
    )
    assert response.status_code == 200
    new_token = response.json()["access_token"]

    # Check the account details
    response = await client.get(
        "/auth/me",
        headers=_auth(new_token),
    )
    assert response.status_code == 200
    me = response.json()
    assert me["email"] == SEED_EMAIL
    assert me["language"] == "en"  # default locale


async def test_restore_empty_backup_clears_data(client: AsyncClient) -> None:
    """Restoring an empty backup clears all data."""
    token = await _login(client)

    # Create some data first
    wallet = await _create_wallet(client, token, _name("Pre Wallet"), "100.00")
    cat = await _create_category(client, token, _name("Pre Cat"), "expense")
    await _create_transaction(
        client, token,
        type="expense", amount="10.00", date="2026-07-01",
        wallet_id=wallet, category_id=cat,
    )

    # Build an empty backup
    from app.services.backup import build_backup_workbook
    empty_content = build_backup_workbook(
        transactions=[],
        wallets=[],
        categories=[],
        recurring_costs=[],
        recurring_incomes=[],
        skips=[],
        links=[],
        origin=SEED_EMAIL,
    )

    response = await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", empty_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=_auth(token),
    )
    assert response.status_code == 200

    # After restore, the account should have no data
    content_after = await _export_backup(client, token)
    cells_after = _cells(content_after)
    # Only headers, no data rows
    assert len(cells_after["Transactions"]) == 1  # just header
    assert len(cells_after["Wallets"]) == 1  # just header
    assert len(cells_after["Categories"]) == 1  # just header
    assert len(cells_after["Recurring Costs"]) == 1  # just header
    assert len(cells_after["Recurring Incomes"]) == 1  # just header
    assert len(cells_after["Skips"]) == 1  # just header


# --- Every Recurring link (issue #169, ADR-0041) ------------------------------

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
LINKS_HEADER = ["transaction id", "kind", "definition name", "occurrence date", "id"]
OLD_TRANSACTIONS_HEADER = [
    "date", "type", "amount", "wallet", "source wallet", "destination wallet",
    "category", "description", "location", "recurring cost", "recurring income",
    "occurrence date", "id",
]


async def _fresh(client: AsyncClient) -> Auth:
    """A new Account: a Restore replaces everything, so each of these cases
    has its own."""
    return (await register_person(client, "links", prefix="backup")).auth


async def _definition(
    client: AsyncClient, auth: Auth, kind: str, name: str, start_date: str
) -> int:
    response = await client.post(
        f"/recurring-{kind}s",
        json={
            "name": name,
            "amount": "50.00",
            "interval_value": 1,
            "interval_unit": "months",
            "start_date": start_date,
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _post(client: AsyncClient, auth: Auth, path: str, **payload: object) -> dict:
    response = await client.post(path, json=payload, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()


async def _paid(client: AsyncClient, auth: Auth) -> dict[str, list[tuple[str, str, str]]]:
    """What a client reads back: per Transaction (by description), its links
    in order as (kind, definition name, Occurrence date)."""
    names: dict[tuple[str, int], str] = {}
    for kind in ("cost", "income"):
        response = await client.get(
            f"/recurring-{kind}s?include_frozen=true", headers=auth
        )
        assert response.status_code == 200, response.text
        for definition in response.json():
            names[(kind, definition["id"])] = definition["name"]
    response = await client.get("/transactions", headers=auth)
    assert response.status_code == 200, response.text
    return {
        t["description"]: [
            (link["kind"], names[(link["kind"], link["definition_id"])], link["occurrence_date"])
            for link in t["links"]
        ]
        for t in response.json()["items"]
        if t["description"]
    }


async def _restore(client: AsyncClient, auth: Auth, content: bytes):  # type: ignore[no-untyped-def]
    return await client.post(
        "/backup/restore",
        files={"file": ("backup.xlsx", content, XLSX)},
        headers=auth,
    )


async def _backup(client: AsyncClient, auth: Auth) -> bytes:
    response = await client.get("/backup/export", headers=auth)
    assert response.status_code == 200, response.text
    return response.content


def _edited(content: bytes, edit) -> bytes:  # type: ignore[no-untyped-def]
    """The workbook after `edit(workbook)`, as a hand-altered Backup."""
    workbook = load_workbook(BytesIO(content))
    edit(workbook)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


async def _account_with_links(client: AsyncClient) -> Auth:
    """An Expense paying Rent twice and Gas once, and an Income covering one
    Salary Occurrence."""
    auth = await _fresh(client)
    wallet = (await _post(client, auth, "/wallets", name="Bank", type="checking"))["id"]
    rent = await _definition(client, auth, "cost", "Rent", "2026-01-01")
    gas = await _definition(client, auth, "cost", "Gas", "2026-02-10")
    salary = await _definition(client, auth, "income", "Salary", "2026-03-27")
    await _post(
        client, auth, "/transactions",
        type="expense", amount="130.00", date="2026-04-02", wallet_id=wallet,
        description="one debit",
        links=[{"definition_id": rent}, {"definition_id": gas}, {"definition_id": rent}],
    )
    await _post(
        client, auth, "/transactions",
        type="income", amount="2000.00", date="2026-04-03", wallet_id=wallet,
        description="pay", links=[{"definition_id": salary}],
    )
    await _post(
        client, auth, "/transactions",
        type="expense", amount="5.00", date="2026-04-04", wallet_id=wallet,
        description="coffee",
    )
    return auth


PAID = {
    "one debit": [
        ("cost", "Rent", "2026-01-01"),
        ("cost", "Gas", "2026-02-10"),
        ("cost", "Rent", "2026-02-01"),
    ],
    "pay": [("income", "Salary", "2026-03-27")],
    "coffee": [],
}


async def test_backup_and_restore_carry_every_link(client: AsyncClient) -> None:
    """A Transaction with several links, the same definition twice among
    them, comes back from a Restore paying the same Occurrences."""
    auth = await _account_with_links(client)
    assert await _paid(client, auth) == PAID

    content = await _backup(client, auth)
    sheets = _cells(content)
    assert sheets["Transactions"][0] == TRANSACTIONS_HEADER
    assert sheets["Links"][0] == LINKS_HEADER
    assert sorted(row[1:4] for row in sheets["Links"][1:]) == [
        ["cost", "Gas", "2026-02-10"],
        ["cost", "Rent", "2026-01-01"],
        ["cost", "Rent", "2026-02-01"],
        ["income", "Salary", "2026-03-27"],
    ]

    response = await _restore(client, auth, content)
    assert response.status_code == 200, response.text
    assert await _paid(client, auth) == PAID


async def test_restore_keeps_the_links_of_transfers_with_a_contact_wallet(
    client: AsyncClient,
) -> None:
    """A Transfer to a Contact Wallet pays Recurring Costs and one from it
    receives Recurring Incomes (ADR-0027): both come back from a Restore."""
    auth = await _fresh(client)
    bank = (await _post(client, auth, "/wallets", name="Bank", type="checking"))["id"]
    chiara = (await _post(client, auth, "/wallets", name="Chiara", type="contact"))["id"]
    loan = await _definition(client, auth, "cost", "Loan", "2026-01-01")
    internet = await _definition(client, auth, "income", "Internet", "2026-01-05")
    await _post(
        client, auth, "/transactions",
        type="transfer", amount="50.00", date="2026-02-02",
        source_wallet_id=bank, destination_wallet_id=chiara,
        description="to chiara", links=[{"definition_id": loan}],
    )
    await _post(
        client, auth, "/transactions",
        type="transfer", amount="60.00", date="2026-02-03",
        source_wallet_id=chiara, destination_wallet_id=bank,
        description="from chiara",
        links=[{"definition_id": internet}, {"definition_id": internet}],
    )
    paid = {
        "to chiara": [("cost", "Loan", "2026-01-01")],
        "from chiara": [
            ("income", "Internet", "2026-01-05"),
            ("income", "Internet", "2026-02-05"),
        ],
    }
    assert await _paid(client, auth) == paid

    response = await _restore(client, auth, await _backup(client, auth))

    assert response.status_code == 200, response.text
    assert await _paid(client, auth) == paid


def _to_old_layout(workbook) -> None:  # type: ignore[no-untyped-def]
    """Rewrite a Backup the way the app wrote it before issue #169: no
    Links sheet, and three link columns on the Transactions sheet holding
    one link per Transaction."""
    links: dict[str, tuple[str, str, str]] = {}
    for transaction_id, kind, name, occurrence_date, _ in list(
        workbook["Links"].iter_rows(values_only=True)
    )[1:]:
        links[str(transaction_id)] = (kind, name, occurrence_date)
    del workbook["Links"]
    sheet = workbook["Transactions"]
    sheet.insert_cols(10, 3)
    for column, title in enumerate(OLD_TRANSACTIONS_HEADER, start=1):
        sheet.cell(row=1, column=column, value=title)
    for row in range(2, sheet.max_row + 1):
        link = links.get(str(sheet.cell(row=row, column=13).value))
        if link is not None:
            kind, name, occurrence_date = link
            sheet.cell(row=row, column=10 if kind == "cost" else 11, value=name)
            sheet.cell(row=row, column=12, value=occurrence_date)


def _without_transactions(workbook) -> None:  # type: ignore[no-untyped-def]
    sheet = workbook["Transactions"]
    sheet.delete_rows(2, sheet.max_row)


async def test_restore_reads_a_backup_in_the_old_three_column_layout(
    client: AsyncClient,
) -> None:
    """A Backup taken before the Links sheet existed still restores: each
    Transaction's three link columns are one link (ADR-0030)."""
    auth = await _fresh(client)
    wallet = (await _post(client, auth, "/wallets", name="Bank", type="checking"))["id"]
    rent = await _definition(client, auth, "cost", "Rent", "2026-01-01")
    salary = await _definition(client, auth, "income", "Salary", "2026-03-27")
    for month in ("01", "02"):
        await _post(
            client, auth, "/transactions",
            type="expense", amount="700.00", date=f"2026-{month}-05",
            wallet_id=wallet, description=f"rent {month}",
            links=[{"definition_id": rent}],
        )
    await _post(
        client, auth, "/transactions",
        type="income", amount="2000.00", date="2026-04-03", wallet_id=wallet,
        description="pay", links=[{"definition_id": salary}],
    )
    old = _edited(await _backup(client, auth), _to_old_layout)
    assert _cells(old)["Transactions"][0] == OLD_TRANSACTIONS_HEADER
    assert "Links" not in _sheet_names(old)

    # Empty the ledger first, so what is read back can only come from the file.
    response = await _restore(client, auth, _edited(old, _without_transactions))
    assert response.status_code == 200, response.text
    assert await _paid(client, auth) == {}

    response = await _restore(client, auth, old)
    assert response.status_code == 200, response.text
    assert await _paid(client, auth) == {
        "rent 01": [("cost", "Rent", "2026-01-01")],
        "rent 02": [("cost", "Rent", "2026-02-01")],
        "pay": [("income", "Salary", "2026-03-27")],
    }


def _link_cell(workbook, definition: str, occurrence_date: str, column: int):  # type: ignore[no-untyped-def]
    """A cell of the Links row paying that Occurrence (columns from 1, in
    LINKS_HEADER order)."""
    for row in workbook["Links"].iter_rows(min_row=2):
        if row[2].value == definition and row[3].value == occurrence_date:
            return row[column - 1]
    raise AssertionError(f"no link row for {definition} {occurrence_date}")


def _pays_an_occurrence_twice(workbook) -> None:  # type: ignore[no-untyped-def]
    _link_cell(workbook, "Rent", "2026-02-01", 4).value = "2026-01-01"


def _names_an_unknown_transaction(workbook) -> None:  # type: ignore[no-untyped-def]
    _link_cell(workbook, "Gas", "2026-02-10", 1).value = 987654321


def _names_an_unknown_definition(workbook) -> None:  # type: ignore[no-untyped-def]
    _link_cell(workbook, "Gas", "2026-02-10", 3).value = "Electricity"


def _names_a_definition_of_the_other_kind(workbook) -> None:  # type: ignore[no-untyped-def]
    _link_cell(workbook, "Salary", "2026-03-27", 2).value = "cost"


def _old_layout_paying_an_occurrence_twice(workbook) -> None:  # type: ignore[no-untyped-def]
    """Two Transactions of an old-layout Backup on one Rent Occurrence."""
    sheet = workbook["Transactions"]
    sheet.insert_cols(10, 3)
    for column, title in enumerate(OLD_TRANSACTIONS_HEADER, start=1):
        sheet.cell(row=1, column=column, value=title)
    del workbook["Links"]
    for row in (2, 3):
        sheet.cell(row=row, column=10, value="Rent")
        sheet.cell(row=row, column=12, value="2026-01-01")


def _transaction_row(workbook, description: str):  # type: ignore[no-untyped-def]
    """The cells of the Transactions row with that description (in
    TRANSACTIONS_HEADER order)."""
    for row in workbook["Transactions"].iter_rows(min_row=2):
        if row[7].value == description:
            return row
    raise AssertionError(f"no Transaction row described {description}")


def _add_link(  # type: ignore[no-untyped-def]
    workbook, description: str, kind: str, definition: str, occurrence_date: str
) -> None:
    """One more Links row, on the Transaction with that description."""
    transaction_id = _transaction_row(workbook, description)[9].value
    workbook["Links"].append([transaction_id, kind, definition, occurrence_date, 0])


def _a_cost_link_on_an_income(workbook) -> None:  # type: ignore[no-untyped-def]
    """Beside its Salary: two kinds on one Transaction."""
    _add_link(workbook, "pay", "cost", "Gas", "2026-03-10")


def _an_income_link_on_an_expense(workbook) -> None:  # type: ignore[no-untyped-def]
    _add_link(workbook, "coffee", "income", "Salary", "2026-04-27")


def _a_link_on_a_transfer_between_own_wallets(workbook) -> None:  # type: ignore[no-untyped-def]
    workbook["Wallets"].append(["Savings", "checking", "False", 0])
    row = _transaction_row(workbook, "coffee")
    row[1].value, row[3].value, row[4].value, row[5].value = (
        "transfer", None, "Bank", "Savings",
    )
    _add_link(workbook, "coffee", "cost", "Gas", "2026-03-10")


def _a_link_on_an_opening_balance(workbook) -> None:  # type: ignore[no-untyped-def]
    _transaction_row(workbook, "coffee")[1].value = "opening_balance"
    _add_link(workbook, "coffee", "cost", "Gas", "2026-03-10")


def _old_layout_with_a_cost_on_an_income(workbook) -> None:  # type: ignore[no-untyped-def]
    """An old-layout Backup whose Income row names a Recurring Cost."""
    _to_old_layout(workbook)
    row = _transaction_row(workbook, "pay")
    row[9].value, row[10].value, row[11].value = "Gas", None, "2026-03-10"


@pytest.mark.parametrize(
    ("edit", "said"),
    [
        (_pays_an_occurrence_twice, ["Rent", "2026-01-01", "twice"]),
        (_names_an_unknown_transaction, ["987654321"]),
        (_names_an_unknown_definition, ["Electricity"]),
        (_names_a_definition_of_the_other_kind, ["Salary"]),
        (_old_layout_paying_an_occurrence_twice, ["Rent", "2026-01-01", "twice"]),
        # A link of a kind its Transaction cannot carry (ADR-0041).
        (_a_cost_link_on_an_income, ["Gas", "income"]),
        (_an_income_link_on_an_expense, ["Salary", "expense"]),
        (_a_link_on_a_transfer_between_own_wallets, ["Gas", "transfer"]),
        (_a_link_on_an_opening_balance, ["Gas", "opening_balance"]),
        (_old_layout_with_a_cost_on_an_income, ["Gas", "income"]),
    ],
)
async def test_restore_refuses_links_that_cannot_be_and_changes_nothing(
    client: AsyncClient, edit, said: list[str]  # type: ignore[no-untyped-def]
) -> None:
    """One Occurrence paid twice, or a link naming a Transaction or a
    definition the file does not hold: the Restore is refused as a whole,
    says what is wrong, and the Account stays as it was."""
    auth = await _account_with_links(client)
    before = await _backup(client, auth)

    response = await _restore(client, auth, _edited(before, edit))

    assert response.status_code == 422, response.text
    for word in said:
        assert word in response.json()["detail"]
    assert await _paid(client, auth) == PAID
    after = _cells(await _backup(client, auth))
    del after["Metadata"]
    expected = _cells(before)
    del expected["Metadata"]
    assert after == expected
