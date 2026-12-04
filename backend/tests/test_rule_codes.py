"""A refused Groups write names its rule (issue #138): beside the English
`detail`, a 422 carries a stable `code` — and the names the sentence needs,
as `params` — so that an app can say the rule in the user's Language. The
screens of Groups and Shared Expenses show nothing else of a refusal.

Every test registers its own Accounts (emails prefixed `rulecode-`): the
database is shared for the whole session.
"""

from functools import partial

from httpx import AsyncClient

from group_helpers import (
    add_member as _add_member,
    create_group as _create_group,
    join as _join,
    member as _member,
    read_group as _read_group,
    register,
)

_register = partial(register, prefix="rulecode")


def _rule(response) -> tuple:
    body = response.json()
    return response.status_code, body.get("code"), body.get("params")


async def _enter(client: AsyncClient, auth: dict, group: dict, **fields):
    payload = {
        "date": "2026-12-01",
        "amount": "60.00",
        "description": "Dinner",
        "payer_member_id": _member(group, "Ame")["id"],
        "member_ids": [member["id"] for member in group["members"]],
        **fields,
    }
    return await client.post(
        f"/groups/{group['id']}/shared-expenses", json=payload, headers=auth
    )


async def test_a_refused_shared_expense_names_its_rule_and_keeps_the_english_detail(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "expense")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Marco")

    no_wallet = await _enter(client, ame, group)
    assert no_wallet.json()["detail"] == "Choose the Wallet you paid with"
    assert _rule(no_wallet) == (422, "paying_wallet.missing", {})

    contact = _member(group, "Marco")["wallet_id"]
    assert _rule(await _enter(client, ame, group, wallet_id=contact)) == (
        422,
        "paying_wallet.contact",
        {},
    )
    uneven = await _enter(
        client,
        ame,
        group,
        member_ids=None,
        shares=[{"member_id": _member(group, "Marco")["id"], "amount": "10.00"}],
    )
    assert _rule(uneven) == (422, "shared_expense.shares_sum", {})


async def test_a_rule_about_a_member_carries_the_name_to_say(client: AsyncClient) -> None:
    """Marco is a name Ame already uses for a Wallet of another type, so he
    stays unresolved for her: she cannot split with him yet, and the
    bundle of what he paid cannot be Approved."""
    ame = await _register(client, "member-ame")
    marco = await _register(client, "member-marco")
    taken = await client.post(
        "/wallets",
        json={"name": "Marco", "type": "checking", "opening_balance": "100.00"},
        headers=ame,
    )
    assert taken.status_code == 201, taken.text
    bank = taken.json()["id"]
    theirs = await _create_group(client, marco, me="Marco")
    theirs = await _add_member(client, marco, theirs["id"], "Ame")
    group = await _join(client, ame, theirs, "Ame")
    assert _member(group, "Marco")["wallet_id"] is None

    refused = await _enter(client, ame, group, wallet_id=bank)
    assert _rule(refused) == (422, "shared_expense.member_unresolved", {"name": "Marco"})
    assert "Marco" in refused.json()["detail"]

    paid_by_marco = await _enter(
        client, marco, theirs, payer_member_id=_member(theirs, "Marco")["id"],
        wallet_id=(
            await client.post(
                "/wallets",
                json={"name": "Rulecode bank", "type": "checking", "opening_balance": "0.00"},
                headers=marco,
            )
        ).json()["id"],
    )
    assert paid_by_marco.status_code == 201, paid_by_marco.text
    (draft,) = (await client.get("/draft-transactions", headers=ame)).json()
    approve = await client.post(
        "/draft-transactions/approve-bundle",
        json={"bundle_key": draft["bundle_key"]},
        headers=ame,
    )
    assert _rule(approve) == (422, "draft.contact_unresolved", {"name": "Marco"})
    discard = await client.delete(f"/draft-transactions/{draft['id']}", headers=ame)
    assert _rule(discard) == (422, "draft.no_discard", {})


async def test_group_and_wallet_refusals_name_their_rule(client: AsyncClient) -> None:
    ame = await _register(client, "group")
    group = await _create_group(client, ame)
    group = await _add_member(client, ame, group["id"], "Chiara")
    members = f"/groups/{group['id']}/members"
    chiara = _member(group, "Chiara")

    twice = await client.post(members, json={"wallet_id": chiara["wallet_id"]}, headers=ame)
    assert _rule(twice) == (422, "member.wallet_taken", {})
    mine = await client.delete(f"{members}/{_member(group, 'Ame')['id']}", headers=ame)
    assert _rule(mine) == (422, "member.claimed", {})

    # Frozen and untouched, Chiara's Wallet still stands for her.
    wallet = f"/wallets/{chiara['wallet_id']}"
    assert (await client.post(f"{wallet}/freeze", headers=ame)).status_code == 200
    kept = await client.delete(wallet, headers=ame)
    assert _rule(kept) == (422, "wallet.stands_for_member", {})
    assert kept.json()["detail"] == "This wallet stands for a Member of a Group"

    # A body the schema refuses is no rule: it has no code to say.
    malformed = await client.post(members, json={}, headers=ame)
    assert malformed.status_code == 422
    assert "code" not in malformed.json()
    assert (await _read_group(client, ame, group["id"]))["name"] == "Sardinia"
