"""Side state and the Group Tally through the HTTP seam (issue #144,
ADR-0038): what the Group page says about each Member's side of a Shared
Expense, the net of every pair's Shares, and the caller's own Contact
Wallet Balance beside each other Member.

Every test registers its own Accounts, signed in on the same client. Emails
are prefixed `tally-` and unique per test: the database is shared for the
whole session.
"""

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import create_db_engine

Auth = dict[str, str]


async def _register(client: AsyncClient, name: str) -> Auth:
    response = await client.post(
        "/auth/register",
        json={"email": f"tally-{name}@example.com", "password": "hunter2-hunter2"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _read_group(client: AsyncClient, auth: Auth, group_id: int) -> dict:
    response = await client.get(f"/groups/{group_id}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def _member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def _wallet(client: AsyncClient, auth: Auth, name: str) -> int:
    response = await client.post(
        "/wallets",
        json={"name": name, "type": "checking", "opening_balance": "500.00"},
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _quartet(client: AsyncClient, topic: str) -> tuple[Auth, Auth, Auth, dict]:
    """Ame's Group with Marco and Dario (each claimed by an Account of
    their own) and Chiara (nobody's) — Member order Ame, Marco, Chiara,
    Dario. Returns the three Accounts and the Group as Ame sees it."""
    ame = await _register(client, f"{topic}-ame")
    marco = await _register(client, f"{topic}-marco")
    dario = await _register(client, f"{topic}-dario")
    created = await client.post(
        "/groups", json={"name": "Sardinia", "member_name": "Ame"}, headers=ame
    )
    assert created.status_code == 201
    group = created.json()
    for name in ("Marco", "Chiara", "Dario"):
        added = await client.post(
            f"/groups/{group['id']}/members", json={"name": name}, headers=ame
        )
        assert added.status_code == 201, added.text
        group = added.json()
    for auth, name in ((marco, "Marco"), (dario, "Dario")):
        joined = await client.post(
            f"/invitations/{group['invitation_token']}/join",
            json={"member_id": _member(group, name)["id"]},
            headers=auth,
        )
        assert joined.status_code == 200, joined.text
    return ame, marco, dario, await _read_group(client, ame, group["id"])


async def _enter(
    client: AsyncClient,
    auth: Auth,
    group: dict,
    *,
    payer: str,
    amount: str,
    members: list[str],
    wallet_id: int,
    description: str = "Dinner",
) -> dict:
    """Enter a Shared Expense `payer` paid, split equally; the Group after
    it."""
    response = await client.post(
        f"/groups/{group['id']}/shared-expenses",
        json={
            "date": "2026-12-01",
            "amount": amount,
            "description": description,
            "payer_member_id": _member(group, payer)["id"],
            "member_ids": [_member(group, name)["id"] for name in members],
            "wallet_id": wallet_id,
            "category_id": None,
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _approve_all(client: AsyncClient, auth: Auth) -> None:
    drafts = (await client.get("/draft-transactions", headers=auth)).json()
    assert drafts
    for draft in drafts:
        approved = await client.post(
            f"/draft-transactions/{draft['id']}/approve", headers=auth
        )
        assert approved.status_code == 201, approved.text


def _sides(group: dict, shared_expense: dict) -> dict[str, str]:
    names = {member["id"]: member["name"] for member in group["members"]}
    return {names[side["member_id"]]: side["state"] for side in shared_expense["sides"]}


def _tally(group: dict) -> dict[tuple[str, str], str]:
    names = {member["id"]: member["name"] for member in group["members"]}
    return {
        (names[row["member_id"]], names[row["other_member_id"]]): row["amount"]
        for row in group["tally"]
    }


def _soft_delete(database_url: str, shared_expense_id: int) -> None:
    """Mark a Shared Expense deleted. Deleting one has no endpoint until
    issue #143, so this one fixture step reaches under the HTTP seam; the
    assertion still goes through it."""
    engine = create_db_engine(database_url)
    try:
        with Session(engine) as session:
            session.execute(
                text("UPDATE shared_expenses SET deleted_at = now() WHERE id = :id"),
                {"id": shared_expense_id},
            )
            session.commit()
    finally:
        engine.dispose()


async def test_each_shared_expense_says_every_members_side_in_one_word(
    client: AsyncClient,
) -> None:
    ame, marco, dario, group = await _quartet(client, "sides")
    bank = await _wallet(client, ame, "Bank")

    await _enter(
        client, ame, group, payer="Ame", amount="60.00",
        members=["Ame", "Marco", "Chiara"], wallet_id=bank,
    )

    # The same for every Account in the Group: the author wrote her own
    # Transactions on Save, Marco has a Draft, Chiara has no Account, and
    # Dario neither paid nor has a Share.
    for auth in (ame, marco, dario):
        page = await _read_group(client, auth, group["id"])
        (entry,) = page["shared_expenses"]
        assert _sides(page, entry) == {
            "Ame": "approved",
            "Marco": "pending",
            "Chiara": "unclaimed",
            "Dario": "not_concerned",
        }
        # In the Group's Member order.
        assert [side["member_id"] for side in entry["sides"]] == [
            member["id"] for member in page["members"]
        ]


async def test_a_side_turns_approved_when_its_account_approves(client: AsyncClient) -> None:
    ame, marco, _dario, group = await _quartet(client, "approved")
    bank = await _wallet(client, ame, "Bank")
    await _enter(
        client, ame, group, payer="Ame", amount="60.00",
        members=["Ame", "Marco"], wallet_id=bank,
    )

    await _approve_all(client, marco)

    page = await _read_group(client, ame, group["id"])
    assert _sides(page, page["shared_expenses"][0])["Marco"] == "approved"


async def _enter_typed(
    client: AsyncClient,
    auth: Auth,
    group: dict,
    *,
    payer: str,
    amount: str,
    shares: dict[str, str],
) -> dict:
    """Enter a Shared Expense `payer` paid with typed Shares (issue #142);
    the Group after it."""
    response = await client.post(
        f"/groups/{group['id']}/shared-expenses",
        json={
            "date": "2026-12-01",
            "amount": amount,
            "description": "Dinner",
            "payer_member_id": _member(group, payer)["id"],
            "shares": [
                {"member_id": _member(group, name)["id"], "amount": share}
                for name, share in shares.items()
            ],
        },
        headers=auth,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_sides_and_tally_hold_for_a_shared_expense_entered_on_behalf_with_typed_shares(
    client: AsyncClient,
) -> None:
    ame, marco, dario, group = await _quartet(client, "on-behalf")
    marco_bank = await _wallet(client, marco, "Bank")

    # Ame enters what Marco paid (issue #142): nobody's own hand, so the
    # author's side waits like everyone else's.
    await _enter_typed(
        client, ame, group, payer="Marco", amount="60.00",
        shares={"Chiara": "30.00", "Ame": "10.00", "Marco": "20.00"},
    )

    async def _everyone_reads(expected_sides: dict[str, str]) -> None:
        for auth in (ame, marco, dario):
            page = await _read_group(client, auth, group["id"])
            (entry,) = page["shared_expenses"]
            assert _sides(page, entry) == expected_sides
            # The typed Shares, not an equal split, and the payer's own
            # Share counts for nothing.
            assert _tally(page) == {
                ("Ame", "Marco"): "-10.00",
                ("Ame", "Chiara"): "0.00",
                ("Ame", "Dario"): "0.00",
                ("Marco", "Chiara"): "30.00",
                ("Marco", "Dario"): "0.00",
                ("Chiara", "Dario"): "0.00",
            }

    await _everyone_reads(
        {"Ame": "pending", "Marco": "pending", "Chiara": "unclaimed", "Dario": "not_concerned"}
    )

    # The payer's bundle is several lines (his Expense and a Transfer per
    # other Share), Approved whole: his side is one word all the same.
    drafts = (await client.get("/draft-transactions", headers=marco)).json()
    assert len(drafts) == 3
    approved = await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": drafts[0]["bundle_key"], "wallet_id": marco_bank},
        headers=marco,
    )
    assert approved.status_code == 201, approved.text
    await _everyone_reads(
        {"Ame": "pending", "Marco": "approved", "Chiara": "unclaimed", "Dario": "not_concerned"}
    )

    await _approve_all(client, ame)
    await _everyone_reads(
        {"Ame": "approved", "Marco": "approved", "Chiara": "unclaimed", "Dario": "not_concerned"}
    )


async def test_sides_and_tally_hold_when_a_member_nobody_claimed_paid(
    client: AsyncClient,
) -> None:
    ame, _marco, dario, group = await _quartet(client, "unclaimed-payer")

    # Ame enters what Chiara paid for Dario: it concerns neither Ame's
    # ledger nor any ledger of Chiara's.
    await _enter_typed(
        client, ame, group, payer="Chiara", amount="30.00", shares={"Dario": "30.00"}
    )

    page = await _read_group(client, dario, group["id"])
    (entry,) = page["shared_expenses"]
    assert _sides(page, entry) == {
        "Ame": "not_concerned",
        "Marco": "not_concerned",
        "Chiara": "unclaimed",
        "Dario": "pending",
    }
    assert _tally(page)[("Chiara", "Dario")] == "30.00"
    assert (await client.get("/draft-transactions", headers=ame)).json() == []


async def test_the_one_word_is_all_that_is_said_about_another_accounts_ledger(
    client: AsyncClient,
) -> None:
    ame, marco, _dario, group = await _quartet(client, "one-word")
    bank = await _wallet(client, ame, "Bank")
    # Marco's own Wallet and what he Approves on stay his.
    await _wallet(client, marco, "Marco's secret bank")
    await _enter(
        client, ame, group, payer="Ame", amount="60.00",
        members=["Ame", "Marco"], wallet_id=bank,
    )
    await _approve_all(client, marco)

    page = await _read_group(client, ame, group["id"])

    (entry,) = page["shared_expenses"]
    assert all(set(side) == {"member_id", "state"} for side in entry["sides"])
    assert "secret" not in str(page) and "@" not in str(page) and "account" not in str(page)
    # The Balance beside a Member is the reader's own Contact Wallet's:
    # Ame is told nothing of the Wallet Marco holds for her.
    assert _member(page, "Ame")["wallet_balance"] is None


async def test_the_group_tally_is_the_net_of_every_pairs_shares(client: AsyncClient) -> None:
    ame, marco, dario, group = await _quartet(client, "net")
    ame_bank = await _wallet(client, ame, "Bank")
    marco_bank = await _wallet(client, marco, "Bank")
    dario_bank = await _wallet(client, dario, "Bank")

    # Ame paid 20 each for Marco and Chiara; Marco paid 10 each for Ame and
    # Dario; Dario paid 40 for Ame and 9 for Marco.
    await _enter(
        client, ame, group, payer="Ame", amount="60.00",
        members=["Ame", "Marco", "Chiara"], wallet_id=ame_bank,
    )
    await _enter(
        client, marco, group, payer="Marco", amount="30.00",
        members=["Ame", "Marco", "Dario"], wallet_id=marco_bank,
    )
    await _enter(
        client, dario, group, payer="Dario", amount="40.00",
        members=["Ame"], wallet_id=dario_bank,
    )
    await _enter(
        client, dario, group, payer="Dario", amount="9.00",
        members=["Marco"], wallet_id=dario_bank,
    )

    # Every pair once, the earlier in Member order first; above zero when
    # the first paid more for the second. The same for every Account, a
    # Member nobody claimed included.
    for auth in (ame, marco, dario):
        page = await _read_group(client, auth, group["id"])
        assert _tally(page) == {
            ("Ame", "Marco"): "10.00",
            ("Ame", "Chiara"): "20.00",
            ("Ame", "Dario"): "-40.00",
            ("Marco", "Chiara"): "0.00",
            ("Marco", "Dario"): "1.00",
            ("Chiara", "Dario"): "0.00",
        }
        assert all(
            set(row) == {"member_id", "other_member_id", "amount"} for row in page["tally"]
        )


async def test_a_group_with_no_shared_expense_tallies_zero_for_every_pair(
    client: AsyncClient,
) -> None:
    _ame, _marco, _dario, group = await _quartet(client, "empty")

    assert set(_tally(group).values()) == {"0.00"}
    assert len(group["tally"]) == 6


async def test_a_repayment_moves_my_contact_wallet_balance_and_never_the_group_tally(
    client: AsyncClient,
) -> None:
    ame, marco, _dario, group = await _quartet(client, "repay")
    ame_bank = await _wallet(client, ame, "Bank")
    marco_bank = await _wallet(client, marco, "Bank")
    await _enter(
        client, ame, group, payer="Ame", amount="40.00",
        members=["Ame", "Marco"], wallet_id=ame_bank,
    )
    await _approve_all(client, marco)

    # Beside each other Member, the Balance of my own Contact Wallet for
    # them: Marco's 20 is outstanding in both ledgers, each from its side.
    as_ame = await _read_group(client, ame, group["id"])
    as_marco = await _read_group(client, marco, group["id"])
    assert _member(as_ame, "Marco")["wallet_balance"] == "20.00"
    assert _member(as_ame, "Chiara")["wallet_balance"] == "0.00"
    assert _member(as_ame, "Ame")["wallet_balance"] is None
    assert _member(as_marco, "Ame")["wallet_balance"] == "-20.00"
    assert _tally(as_marco)[("Ame", "Marco")] == "20.00"

    # Marco pays Ame back: an ordinary Transfer in his own ledger.
    repaid = await client.post(
        "/transactions",
        json={
            "type": "transfer", "amount": "20.00", "date": "2026-12-02",
            "source_wallet_id": marco_bank,
            "destination_wallet_id": _member(as_marco, "Ame")["wallet_id"],
        },
        headers=marco,
    )
    assert repaid.status_code == 201, repaid.text

    after = await _read_group(client, marco, group["id"])
    assert _member(after, "Ame")["wallet_balance"] == "0.00"
    assert _tally(after)[("Ame", "Marco")] == "20.00"
    assert after["tally"] == as_marco["tally"]


async def test_a_member_i_have_no_contact_wallet_for_shows_no_balance(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "unresolved-ame")
    marco = await _register(client, "unresolved-marco")
    # Marco already has a Contact Wallet named Ame: joining asks, links nothing.
    held = await client.post(
        "/wallets", json={"name": "Ame", "type": "contact"}, headers=marco
    )
    assert held.status_code == 201, held.text
    group = (
        await client.post(
            "/groups", json={"name": "Flat", "member_name": "Ame"}, headers=ame
        )
    ).json()

    joined = await client.post(
        f"/invitations/{group['invitation_token']}/join", json={"name": "Marco"}, headers=marco
    )

    assert joined.status_code == 200, joined.text
    assert _member(joined.json(), "Ame")["wallet_id"] is None
    assert _member(joined.json(), "Ame")["wallet_balance"] is None


async def test_a_deleted_shared_expense_does_not_count_in_the_group_tally(
    client: AsyncClient, database_url: str
) -> None:
    ame, _marco, _dario, group = await _quartet(client, "deleted")
    bank = await _wallet(client, ame, "Bank")
    await _enter(
        client, ame, group, payer="Ame", amount="40.00",
        members=["Ame", "Marco"], wallet_id=bank, description="Kept",
    )
    page = await _enter(
        client, ame, group, payer="Ame", amount="100.00",
        members=["Marco"], wallet_id=bank, description="Withdrawn",
    )
    withdrawn = next(
        entry for entry in page["shared_expenses"] if entry["description"] == "Withdrawn"
    )
    assert _tally(page)[("Ame", "Marco")] == "120.00"

    _soft_delete(database_url, withdrawn["id"])

    after = await _read_group(client, ame, group["id"])
    assert [entry["description"] for entry in after["shared_expenses"]] == ["Kept"]
    assert _tally(after)[("Ame", "Marco")] == "20.00"


async def test_an_account_outside_the_group_reads_no_tally(client: AsyncClient) -> None:
    _ame, _marco, _dario, group = await _quartet(client, "outside")
    stranger = await _register(client, "outside-stranger")

    response = await client.get(f"/groups/{group['id']}", headers=stranger)

    assert response.status_code == 403
    assert "tally" not in response.text
