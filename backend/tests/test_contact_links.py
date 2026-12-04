"""A Contact link: the invitation created from a Contact Wallet, opening it
from another Account, and cutting the tie, over the HTTP seam (issue #155,
ADR-0040).

Every test registers its own Accounts and drives the rules with two or more
of them signed in on the same client, each with its own token. Emails are
prefixed `link-` and unique per test: the database is shared for the whole
session. Wallet names are unique per Account only.
"""

from functools import partial

from httpx import AsyncClient

from account_helpers import (
    accept,
    create_wallet,
    invite,
    link,
    register,
    wallet,
    wallets,
)

_register = partial(register, prefix="link")

NOT_LINKED = {"linked": False, "linked_name": None, "invitation": None}


def _rule(response) -> tuple:
    body = response.json()
    return response.status_code, body.get("code")


def _link_state(wallet: dict) -> dict:
    return {key: wallet[key] for key in ("linked", "linked_name", "invitation")}


async def test_an_invitation_ties_my_contact_wallet_to_the_one_the_opener_creates(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "tracer-ame")
    marco = await _register(client, "tracer-marco")
    mine = await create_wallet(client, ame, "Marco")
    assert _link_state(mine) == NOT_LINKED

    invited = await client.post(
        f"/wallets/{mine['id']}/invitation", json={"name": "Ame"}, headers=ame
    )

    assert invited.status_code == 201, invited.text
    token = invited.json()["invitation"]["token"]
    assert len(token) >= 20
    assert invited.json()["invitation"] == {"token": token, "inviter_name": "Ame"}
    assert (await wallet(client, ame, mine["id"]))["invitation"]["token"] == token

    preview = await client.get(f"/invitations/{token}", headers=marco)
    assert preview.status_code == 200
    assert preview.json() == {"inviter_name": "Ame"}

    opened = await client.post(
        f"/invitations/{token}/accept", json={"name": "Ame"}, headers=marco
    )

    assert opened.status_code == 200, opened.text
    theirs = opened.json()
    assert theirs["name"] == "Ame"
    assert theirs["type"] == "contact"
    assert theirs["balance"] == "0.00"
    # Each side reads its own Wallet as linked, under the other's name: the
    # name the inviter typed for the opener, the Wallet's own for the inviter.
    assert _link_state(theirs) == {
        "linked": True,
        "linked_name": "Ame",
        "invitation": None,
    }
    assert _link_state(await wallet(client, marco, theirs["id"])) == _link_state(theirs)
    assert _link_state(await wallet(client, ame, mine["id"])) == {
        "linked": True,
        "linked_name": "Marco",
        "invitation": None,
    }


async def test_the_opener_can_pick_one_of_its_contact_wallets_instead(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "pick-ame")
    marco = await _register(client, "pick-marco")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"], name="Ame")
    existing = await create_wallet(client, marco, "Amedeo P.")

    theirs = await accept(client, marco, token, wallet_id=existing["id"])

    assert theirs["id"] == existing["id"]
    assert theirs["name"] == "Amedeo P."
    assert theirs["linked"] is True
    assert theirs["linked_name"] == "Ame"
    # Nothing was created beside it.
    assert [w["name"] for w in await wallets(client, marco)] == ["Amedeo P."]


async def test_a_typed_name_an_existing_wallet_has_is_refused_never_matched(
    client: AsyncClient,
) -> None:
    """Marco already has a Contact Wallet "Ame": typing that name does not
    link it. Picking it is the only way (CONTEXT.md)."""
    ame = await _register(client, "nomatch-ame")
    marco = await _register(client, "nomatch-marco")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"], name="Ame")
    existing = await create_wallet(client, marco, "Ame")
    await create_wallet(client, marco, "Bank", type="checking")

    for name in ("ame", "Bank"):
        refused = await client.post(
            f"/invitations/{token}/accept", json={"name": name}, headers=marco
        )
        assert refused.status_code == 409
        assert refused.json()["detail"] == "A Wallet with this name already exists"

    assert (await wallet(client, marco, existing["id"]))["linked"] is False
    assert (await wallet(client, ame, mine["id"]))["linked"] is False
    # Refused, the invitation is still good.
    assert (await accept(client, marco, token, wallet_id=existing["id"]))["linked"]


async def test_the_answer_says_exactly_one_of_wallet_or_name(client: AsyncClient) -> None:
    ame = await _register(client, "shape-ame")
    marco = await _register(client, "shape-marco")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"])
    existing = await create_wallet(client, marco, "Old Ame")

    for body in ({}, {"wallet_id": existing["id"], "name": "Ame"}, {"name": "  "}):
        response = await client.post(
            f"/invitations/{token}/accept", json=body, headers=marco
        )
        assert response.status_code == 422
        assert "code" not in response.json()


async def test_an_invitation_works_once(client: AsyncClient) -> None:
    ame = await _register(client, "once-ame")
    marco = await _register(client, "once-marco")
    chiara = await _register(client, "once-chiara")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"])
    await accept(client, marco, token, name="Ame")

    for who in (chiara, marco):
        preview = await client.get(f"/invitations/{token}", headers=who)
        assert preview.status_code == 403
        assert preview.json()["detail"] == "Invitation not found"
        again = await client.post(
            f"/invitations/{token}/accept", json={"name": "Ame again"}, headers=who
        )
        assert again.status_code == 403
    assert [w["name"] for w in await wallets(client, chiara)] == []


async def test_a_revoked_or_unknown_invitation_is_refused(client: AsyncClient) -> None:
    ame = await _register(client, "revoke-ame")
    marco = await _register(client, "revoke-marco")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"])

    revoked = await client.delete(f"/wallets/{mine['id']}/invitation", headers=ame)

    assert revoked.status_code == 200
    assert _link_state(revoked.json()) == NOT_LINKED
    for dead in (token, "no-such-token"):
        assert (await client.get(f"/invitations/{dead}", headers=marco)).status_code == 403
        refused = await client.post(
            f"/invitations/{dead}/accept", json={"name": "Ame"}, headers=marco
        )
        assert refused.status_code == 403
        assert refused.json()["detail"] == "Invitation not found"
    assert await wallets(client, marco) == []
    # Revoking again changes nothing, and a new invitation is a new link.
    assert (
        await client.delete(f"/wallets/{mine['id']}/invitation", headers=ame)
    ).status_code == 200
    assert await invite(client, ame, mine["id"]) != token


async def test_inviting_again_replaces_the_pending_invitation(client: AsyncClient) -> None:
    ame = await _register(client, "replace-ame")
    marco = await _register(client, "replace-marco")
    mine = await create_wallet(client, ame, "Marco")
    first = await invite(client, ame, mine["id"], name="Ame")

    second = await invite(client, ame, mine["id"], name="Amedeo")

    assert second != first
    assert (await client.get(f"/invitations/{first}", headers=marco)).status_code == 403
    preview = await client.get(f"/invitations/{second}", headers=marco)
    assert preview.json() == {"inviter_name": "Amedeo"}


async def test_my_own_invitation_is_refused(client: AsyncClient) -> None:
    ame = await _register(client, "own-ame")
    mine = await create_wallet(client, ame, "Marco")
    other = await create_wallet(client, ame, "Myself")
    token = await invite(client, ame, mine["id"])

    preview = await client.get(f"/invitations/{token}", headers=ame)
    opened = await client.post(
        f"/invitations/{token}/accept", json={"wallet_id": other["id"]}, headers=ame
    )

    assert _rule(preview) == (422, "invitation.own")
    assert _rule(opened) == (422, "invitation.own")
    assert opened.json()["detail"] == "This is your own invitation"
    assert opened.json()["params"] == {}
    assert (await wallet(client, ame, other["id"]))["linked"] is False
    # Still pending for someone else.
    assert (await wallet(client, ame, mine["id"]))["invitation"]["token"] == token


async def test_only_an_active_unlinked_contact_wallet_can_be_invited_from(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "from-ame")
    marco = await _register(client, "from-marco")
    bank = await create_wallet(client, ame, "Bank", type="checking")
    frozen = await create_wallet(client, ame, "Gone")
    assert (
        await client.post(f"/wallets/{frozen['id']}/freeze", headers=ame)
    ).status_code == 200
    linked, _ = await link(client, ame, marco)

    async def _invite(wallet_id: int):
        return await client.post(
            f"/wallets/{wallet_id}/invitation", json={"name": "Ame"}, headers=ame
        )

    assert _rule(await _invite(bank["id"])) == (422, "contact_link.not_contact")
    assert _rule(await _invite(frozen["id"])) == (422, "contact_link.wallet_frozen")
    assert _rule(await _invite(linked["id"])) == (422, "contact_link.wallet_linked")
    # A name is needed, and the Wallet must be mine.
    nameless = await client.post(
        f"/wallets/{bank['id']}/invitation", json={"name": " "}, headers=ame
    )
    assert nameless.status_code == 422
    foreign = await client.post(
        f"/wallets/{bank['id']}/invitation", json={"name": "Marco"}, headers=marco
    )
    assert foreign.status_code == 403


async def test_only_an_active_unlinked_contact_wallet_can_be_picked(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "picked-ame")
    marco = await _register(client, "picked-marco")
    chiara = await _register(client, "picked-chiara")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"])
    bank = await create_wallet(client, marco, "Bank", type="checking")
    frozen = await create_wallet(client, marco, "Gone")
    assert (
        await client.post(f"/wallets/{frozen['id']}/freeze", headers=marco)
    ).status_code == 200
    linked, _ = await link(client, marco, chiara, inviter_name="Marco", invitee_name="Chiara")

    async def _pick(wallet_id: int):
        return await client.post(
            f"/invitations/{token}/accept", json={"wallet_id": wallet_id}, headers=marco
        )

    assert _rule(await _pick(bank["id"])) == (422, "contact_link.not_contact")
    assert _rule(await _pick(frozen["id"])) == (422, "contact_link.wallet_frozen")
    assert _rule(await _pick(linked["id"])) == (422, "contact_link.wallet_linked")
    # Somebody else's Wallet is as good as none (ADR-0003).
    assert (await _pick(mine["id"])).status_code == 403
    assert (await wallet(client, ame, mine["id"]))["linked"] is False


async def test_freezing_a_contact_wallet_revokes_its_pending_invitation(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "freeze-ame")
    marco = await _register(client, "freeze-marco")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"])

    frozen = await client.post(f"/wallets/{mine['id']}/freeze", headers=ame)

    assert frozen.status_code == 200
    assert frozen.json()["invitation"] is None
    assert (await client.get(f"/invitations/{token}", headers=marco)).status_code == 403
    unfrozen = await client.post(f"/wallets/{mine['id']}/unfreeze", headers=ame)
    assert unfrozen.json()["invitation"] is None
    assert (await client.get(f"/invitations/{token}", headers=marco)).status_code == 403


async def test_two_accounts_have_at_most_one_link_between_them(client: AsyncClient) -> None:
    ame = await _register(client, "pair-ame")
    marco = await _register(client, "pair-marco")
    await link(client, ame, marco)
    second = await create_wallet(client, ame, "Marco again")
    token = await invite(client, ame, second["id"])
    # The other way round is the same pair.
    back = await create_wallet(client, marco, "Ame again")
    back_token = await invite(client, marco, back["id"], name="Marco")

    preview = await client.get(f"/invitations/{token}", headers=marco)
    opened = await client.post(
        f"/invitations/{token}/accept", json={"name": "Ame the second"}, headers=marco
    )
    reverse = await client.post(
        f"/invitations/{back_token}/accept", json={"wallet_id": second["id"]}, headers=ame
    )

    assert _rule(preview) == (422, "invitation.already_linked")
    assert _rule(opened) == (422, "invitation.already_linked")
    assert _rule(reverse) == (422, "invitation.already_linked")
    assert sorted(w["name"] for w in await wallets(client, marco)) == ["Ame", "Ame again"]
    assert (await wallet(client, ame, second["id"]))["linked"] is False


async def test_a_wallet_linked_by_opening_an_invitation_loses_its_own_pending_one(
    client: AsyncClient,
) -> None:
    """A Contact Wallet carries at most one Contact link: once it is
    linked, the invitation it had out is dead."""
    ame = await _register(client, "single-ame")
    marco = await _register(client, "single-marco")
    chiara = await _register(client, "single-chiara")
    marcos = await create_wallet(client, marco, "Someone")
    stale = await invite(client, marco, marcos["id"], name="Marco")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"])

    theirs = await accept(client, marco, token, wallet_id=marcos["id"])

    assert theirs["invitation"] is None
    assert (await client.get(f"/invitations/{stale}", headers=chiara)).status_code == 403


async def test_either_side_can_cut_the_link_and_both_keep_wallets_and_transactions(
    client: AsyncClient,
) -> None:
    for cutter in ("inviter", "invitee"):
        ame = await _register(client, f"cut-ame-{cutter}")
        marco = await _register(client, f"cut-marco-{cutter}")
        mine, theirs = await link(client, ame, marco)
        bank = await create_wallet(client, ame, "Bank", type="checking")
        lent = await client.post(
            "/transactions",
            json={
                "type": "transfer",
                "date": "2026-12-01",
                "amount": "20.00",
                "source_wallet_id": bank["id"],
                "destination_wallet_id": mine["id"],
            },
            headers=ame,
        )
        assert lent.status_code == 201, lent.text

        who, target = (ame, mine) if cutter == "inviter" else (marco, theirs)
        cut = await client.delete(f"/wallets/{target['id']}/link", headers=who)

        assert cut.status_code == 200, cut.text
        assert _link_state(cut.json()) == NOT_LINKED
        after_mine = await wallet(client, ame, mine["id"])
        after_theirs = await wallet(client, marco, theirs["id"])
        assert _link_state(after_mine) == NOT_LINKED
        assert _link_state(after_theirs) == NOT_LINKED
        assert after_mine["balance"] == "20.00"
        assert after_theirs["name"] == "Ame"
        ledger = await client.get(f"/transactions?wallet_id={mine['id']}", headers=ame)
        assert [t["id"] for t in ledger.json()["items"]] == [lent.json()["id"]]
        # Cutting is not final: the same two Wallets can be tied again.
        token = await invite(client, ame, mine["id"])
        again = await accept(client, marco, token, wallet_id=theirs["id"])
        assert again["linked"] is True


async def test_an_account_on_neither_side_of_a_link_gets_403(client: AsyncClient) -> None:
    ame = await _register(client, "outside-ame")
    marco = await _register(client, "outside-marco")
    chiara = await _register(client, "outside-chiara")
    mine, theirs = await link(client, ame, marco)

    for wallet_id in (mine["id"], theirs["id"]):
        assert (
            await client.delete(f"/wallets/{wallet_id}/link", headers=chiara)
        ).status_code == 403
        assert (
            await client.delete(f"/wallets/{wallet_id}/invitation", headers=chiara)
        ).status_code == 403
    # Neither can one side cut through the other's Wallet.
    assert (
        await client.delete(f"/wallets/{theirs['id']}/link", headers=ame)
    ).status_code == 403
    assert (await wallet(client, ame, mine["id"]))["linked"] is True
    # Cutting a Wallet of mine that has no link changes nothing.
    spare = await create_wallet(client, chiara, "Spare")
    assert (
        await client.delete(f"/wallets/{spare['id']}/link", headers=chiara)
    ).status_code == 200


async def test_invitation_endpoints_need_a_signed_in_account(client: AsyncClient) -> None:
    ame = await _register(client, "anon-ame")
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"])

    assert (await client.get(f"/invitations/{token}")).status_code == 401
    assert (
        await client.post(f"/invitations/{token}/accept", json={"name": "Ame"})
    ).status_code == 401


async def test_no_response_exposes_the_other_accounts_email_or_id(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "private-ame")
    marco = await _register(client, "private-marco")
    ame_id = (await client.get("/auth/me", headers=ame)).json()["id"]
    marco_id = (await client.get("/auth/me", headers=marco)).json()["id"]
    mine = await create_wallet(client, ame, "Marco")
    token = await invite(client, ame, mine["id"], name="Ame")

    preview = await client.get(f"/invitations/{token}", headers=marco)
    opened = await client.post(
        f"/invitations/{token}/accept", json={"name": "Ame"}, headers=marco
    )
    listed_marco = await client.get("/wallets?include_frozen=true", headers=marco)
    listed_ame = await client.get("/wallets?include_frozen=true", headers=ame)

    wallet_keys = {
        "id", "name", "type", "balance", "frozen", "created_at",
        "linked", "linked_name", "invitation",
    }
    assert set(preview.json()) == {"inviter_name"}
    assert set(opened.json()) == wallet_keys
    for response in (listed_marco, listed_ame):
        assert all(set(row) == wallet_keys for row in response.json())
    for response in (preview, opened, listed_marco, listed_ame):
        assert "example.com" not in response.text
    # The only ids a side reads are its own Wallets'.
    assert opened.json()["id"] != mine["id"]
    assert [w["id"] for w in listed_marco.json()] == [opened.json()["id"]]
    assert ame_id != marco_id


async def test_deleting_a_linked_frozen_wallet_leaves_no_link_behind(
    client: AsyncClient,
) -> None:
    """Until deletion gets its own rule (issue #160), the link simply goes
    with the Wallet: the other side reads its own as not linked."""
    ame = await _register(client, "delete-ame")
    marco = await _register(client, "delete-marco")
    mine, theirs = await link(client, ame, marco)
    assert (await client.post(f"/wallets/{mine['id']}/freeze", headers=ame)).status_code == 200
    assert (await wallet(client, ame, mine["id"]))["linked"] is True

    deleted = await client.delete(f"/wallets/{mine['id']}", headers=ame)

    assert deleted.status_code == 200, deleted.text
    assert _link_state(await wallet(client, marco, theirs["id"])) == NOT_LINKED


async def test_deleting_an_account_leaves_the_other_its_wallet_not_linked(
    client: AsyncClient,
) -> None:
    ame = await _register(client, "gone-ame")
    marco = await _register(client, "gone-marco")
    chiara = await _register(client, "gone-chiara")
    _, theirs = await link(client, ame, marco)
    pending = await create_wallet(client, ame, "Chiara")
    token = await invite(client, ame, pending["id"])

    assert (await client.delete("/auth/me", headers=ame)).status_code == 204

    after = await wallet(client, marco, theirs["id"])
    assert after["name"] == "Ame"
    assert _link_state(after) == NOT_LINKED
    # The invitations of the deleted Account died with it.
    assert (await client.get(f"/invitations/{token}", headers=chiara)).status_code == 403
