"""A late claim through the HTTP seam (issue #145, ADR-0039): an Account
that claims a Member after Shared Expenses already name it receives one
bundle of Draft Transactions per Shared Expense that concerns the Member,
exactly as if they had been entered with the Member already claimed.

Each test registers its own Accounts (emails `shared-late-…`): the database
is shared for the whole session.
"""

from decimal import Decimal

from httpx import AsyncClient

from test_group_tally import _sides
from test_shared_expense_bundles import _enter, _lines
from test_shared_expenses import (
    _balances,
    _drafts,
    _join,
    _member,
    _read_group,
    _register,
    _trio,
    _wallet,
)


def _by_description(drafts: list[dict]) -> dict[str, list[dict]]:
    """The Drafts of each bundle, keyed by the Shared Expense's Description."""
    bundles: dict[str, list[dict]] = {}
    for draft in drafts:
        bundles.setdefault(draft["description"], []).append(draft)
    return bundles


async def test_claiming_a_member_brings_a_bundle_for_each_shared_expense_that_names_it(
    client: AsyncClient,
) -> None:
    ame, _marco, group = await _trio(client, "late-each")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    # Ame paid for the three of them; Marco paid for himself and Chiara;
    # a third one is between Ame and Marco only.
    dinner = await _enter(
        client,
        ame,
        group,
        amount="60.00",
        payer="Ame",
        members=["Ame", "Marco", "Chiara"],
        wallet_id=bank,
        description="Dinner",
    )
    taxi = await _enter(
        client, ame, group, amount="30.00", payer="Marco", members=["Marco", "Chiara"],
        description="Taxi",
    )
    coffee = await _enter(
        client, ame, group, amount="4.00", payer="Ame", members=["Ame", "Marco"],
        wallet_id=bank, description="Coffee",
    )
    assert (dinner.status_code, taxi.status_code, coffee.status_code) == (201, 201, 201)
    ids = {
        entry["description"]: entry["id"] for entry in coffee.json()["shared_expenses"]
    }

    chiara = await _register(client, "late-each-chiara")
    assert await _drafts(client, chiara) == []
    chiaras_group = await _join(client, chiara, group, "Chiara")

    bundles = _by_description(await _drafts(client, chiara))
    # Nothing for the Shared Expense she neither paid nor was it for.
    assert set(bundles) == {"Dinner", "Taxi"}
    assert _lines(bundles["Dinner"]) == [
        ("expense", "20.00", _member(chiaras_group, "Ame")["wallet_id"], None, None, "Ame")
    ]
    assert _lines(bundles["Taxi"]) == [
        ("expense", "15.00", _member(chiaras_group, "Marco")["wallet_id"], None, None, "Marco")
    ]
    for description, (draft,) in bundles.items():
        assert (
            draft["origin"],
            draft["purpose"],
            draft["bundle_key"],
            draft["group_name"],
            draft["entered_by"],
            draft["date"],
        ) == (
            "shared_expense",
            "new",
            f"shared-expense:{ids[description]}",
            "Sardinia",
            "Ame",
            "2026-12-01",
        )
    # Still only a proposal: her ledger moves by her own Approve.
    assert set((await _balances(client, chiara)).values()) == {Decimal("0.00")}
    approved = await client.post(
        f"/draft-transactions/{bundles['Dinner'][0]['id']}/approve", headers=chiara
    )
    assert approved.status_code == 201, approved.text
    assert (await _balances(client, chiara))["Ame"] == Decimal("-20.00")
    # The Group shows her sides like anyone's who was there from the start.
    page = await _read_group(client, ame, group["id"])
    assert {
        entry["description"]: _sides(page, entry)["Chiara"]
        for entry in page["shared_expenses"]
    } == {"Dinner": "approved", "Taxi": "pending", "Coffee": "not_concerned"}


async def test_a_late_claimer_who_paid_gets_the_payers_bundle(client: AsyncClient) -> None:
    ame, _marco, group = await _trio(client, "late-payer")
    entered = await _enter(
        client, ame, group, amount="90.00", payer="Chiara", members=["Ame", "Marco", "Chiara"]
    )
    assert entered.status_code == 201, entered.text

    chiara = await _register(client, "late-payer-chiara")
    chiaras_group = await _join(client, chiara, group, "Chiara")

    drafts = await _drafts(client, chiara)
    assert _lines(drafts) == [
        ("expense", "30.00", None, None, None, None),
        ("transfer", "30.00", None, None, _member(chiaras_group, "Ame")["wallet_id"], "Ame"),
        ("transfer", "30.00", None, None, _member(chiaras_group, "Marco")["wallet_id"], "Marco"),
    ]
    assert {draft["purpose"] for draft in drafts} == {"new"}
    # Approved whole, like a bundle entered with her already there.
    card = await _wallet(client, chiara, "Card", opening="200.00")
    approved = await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": drafts[0]["bundle_key"], "wallet_id": card},
        headers=chiara,
    )
    assert approved.status_code == 201, approved.text
    assert await _balances(client, chiara) == {
        "Card": Decimal("110.00"),
        "Ame": Decimal("30.00"),
        "Marco": Decimal("30.00"),
    }
    assert await _drafts(client, chiara) == []


async def test_a_late_claim_never_reuses_a_namesake_wallet_silently(
    client: AsyncClient,
) -> None:
    """The claimer already has a Contact Wallet named like the payer: the
    Draft waits without a Wallet until she says who that is (ADR-0038)."""
    ame, _marco, group = await _trio(client, "late-namesake")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    entered = await _enter(
        client, ame, group, amount="60.00", payer="Ame",
        members=["Ame", "Marco", "Chiara"], wallet_id=bank,
    )
    assert entered.status_code == 201, entered.text
    chiara = await _register(client, "late-namesake-chiara")
    another_ame = await _wallet(client, chiara, "Ame", type="contact")

    chiaras_group = await _join(client, chiara, group, "Chiara")

    (draft,) = await _drafts(client, chiara)
    assert _lines([draft]) == [("expense", "20.00", None, None, None, "Ame")]
    answered = await client.post(
        f"/groups/{group['id']}/members/{_member(chiaras_group, 'Ame')['id']}/link",
        json={"wallet_id": another_ame},
        headers=chiara,
    )
    assert answered.status_code == 200, answered.text
    (draft,) = await _drafts(client, chiara)
    assert draft["wallet_id"] == another_ame


async def test_joining_under_a_new_name_brings_no_draft(client: AsyncClient) -> None:
    ame, _marco, group = await _trio(client, "late-new-name")
    bank = await _wallet(client, ame, "Bank", opening="500.00")
    entered = await _enter(
        client, ame, group, amount="60.00", payer="Ame",
        members=["Ame", "Marco", "Chiara"], wallet_id=bank,
    )
    assert entered.status_code == 201, entered.text
    dora = await _register(client, "late-new-name-dora")

    joined = await client.post(
        f"/invitations/{group['invitation_token']}/join",
        json={"name": "Dora"},
        headers=dora,
    )

    assert joined.status_code == 200, joined.text
    assert await _drafts(client, dora) == []
    # The others' sides are untouched by somebody else's claim.
    assert len((await _read_group(client, ame, group["id"]))["shared_expenses"]) == 1
