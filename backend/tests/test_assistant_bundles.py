"""A Shared Expense through the Assistant (issue #161, ADR-0040): the tool
writes the Draft Transactions the Shared Expense form would write — an
Expense for the user's Share and a Transfer per Contact Wallet, or one
Expense on the Contact Wallet that paid — as one bundle sharing a key,
Approved or Discarded whole. Driven over the HTTP seam with the scripted
model in place of the provider and a recording notifier in place of the
live signal; nothing here touches the network.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient, ASGITransport

from account_helpers import (
    Person,
    create_category,
    create_wallet,
    link,
    register_person,
    transactions_on,
)
from app.assistant_seam import AssistantReply, ScriptedAssistantModel, TextBlock, ToolCallBlock
from app.main import create_app
from conftest import SEED_EMAIL, SEED_PASSWORD, RecordingNotifier

PREFIX = "assistant-bundle"
KEY = "sk-assistant-bundle-test-key-7a2b"
WRITE = "write_shared_expense_drafts"
DISCARD = "discard_shared_expense_drafts"


@pytest.fixture
async def app_client(
    database_url: str,
) -> AsyncIterator[tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier]]:
    """The app with the scripted model and the recording notifier."""
    fake = ScriptedAssistantModel()
    notifier = RecordingNotifier()
    app = create_app(
        database_url,
        seed_email=SEED_EMAIL,
        seed_password=SEED_PASSWORD,
        assistant_model_factory=lambda *, provider, model, key: fake,
        change_notifier=notifier,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, fake, notifier
    app.state.engine.dispose()


async def _person(client: AsyncClient, name: str) -> Person:
    person = await register_person(client, name, prefix=PREFIX)
    response = await client.put(
        "/assistant/settings", json={"provider": "anthropic", "key": KEY}, headers=person.auth
    )
    assert response.status_code == 200, response.text
    return person


def _call(name: str, input: dict[str, Any], call_id: str = "call-1") -> AssistantReply:
    return AssistantReply(
        content=[ToolCallBlock(id=call_id, name=name, input=input)], stop_reason="tool_use"
    )


def _say(text: str) -> AssistantReply:
    return AssistantReply(content=[TextBlock(text=text)], stop_reason="end_turn")


def _bundle_input(**fields: Any) -> dict[str, Any]:
    """A complete tool input, every field present and null unless given —
    the shape a strict model sends."""
    base: dict[str, Any] = {
        "bundle": None,
        "amount": None,
        "date": None,
        "description": None,
        "paid_by_wallet_id": None,
        "wallet_id": None,
        "category_id": None,
        "contact_wallet_ids": [],
        "include_me": True,
        "my_share": None,
        "contact_shares": None,
    }
    return {**base, **fields}


async def _turn(
    client: AsyncClient, who: Person, text: str, transcript: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    response = await client.post(
        "/assistant/turns", json={"transcript": transcript or [], "text": text}, headers=who.auth
    )
    assert response.status_code == 200, response.text
    return response.json()


def _results(turn: dict[str, Any]) -> list[dict[str, Any]]:
    """The tool results of a turn's tail, as the model read them."""
    return [
        block
        for message in turn["transcript_tail"]
        if message["role"] == "user"
        for block in message["content"]
        if block["type"] == "tool_result"
    ]


async def _drafts(client: AsyncClient, who: Person) -> list[dict[str, Any]]:
    response = await client.get("/draft-transactions", headers=who.auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _dinner(
    client: AsyncClient, fake: ScriptedAssistantModel, who: Person, **fields: Any
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """One turn writing one bundle; the turn and the bundle's Drafts."""
    fake.script(_call(WRITE, _bundle_input(**fields)), _say("ok"))
    turn = await _turn(client, who, "ho pagato la cena")
    result = _results(turn)[0]
    assert result["is_error"] is False, result["content"]
    key = json.loads(result["content"])["bundle"]
    return turn, [d for d in await _drafts(client, who) if d["bundle_key"] == key]


# --- The tool writes the bundle ------------------------------------------------


async def test_the_user_paid_gives_my_expense_and_a_transfer_per_contact_split_equally(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, notifier = app_client
    ame = await _person(client, "ame")
    bea = await register_person(client, "bea", prefix=PREFIX)
    marco, _ = await link(client, ame, bea, invitee_name="Marco")
    chicca = await create_wallet(client, ame, "Chicca")
    card = await create_wallet(client, ame, "Carta", type="checking")
    food = await create_category(client, ame, "Cena")
    notifier.take()

    _, lines = await _dinner(
        client,
        fake,
        ame,
        amount=60.01,
        date="2026-11-20",
        description="Cena da Gino",
        wallet_id=card["id"],
        category_id=food["id"],
        contact_wallet_ids=[chicca["id"], marco["id"]],
    )

    assert [
        (d["type"], d["amount"], d["wallet_id"], d["source_wallet_id"], d["destination_wallet_id"])
        for d in lines
    ] == [
        ("expense", "20.01", card["id"], None, None),
        ("transfer", "20.00", None, card["id"], chicca["id"]),
        ("transfer", "20.00", None, card["id"], marco["id"]),
    ]
    assert {d["origin"] for d in lines} == {"assistant"}
    # The server says what the bundle is; a client never reads the key.
    assert {d["bundle_kind"] for d in lines} == {"shared_expense"}
    assert {d["date"] for d in lines} == {"2026-11-20"}
    assert {d["description"] for d in lines} == {"Cena da Gino"}
    assert lines[0]["category_id"] == food["id"]
    # Nothing reaches the linked person before the Approve.
    assert await _drafts(client, bea) == []
    assert notifier.take() == []


async def test_a_contact_paid_gives_one_expense_of_my_share_on_their_contact_wallet(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    chicca = await create_wallet(client, ame, "Chicca")

    _, lines = await _dinner(
        client,
        fake,
        ame,
        amount=60,
        date="2026-11-20",
        paid_by_wallet_id=marco["id"],
        contact_wallet_ids=[marco["id"], chicca["id"]],
    )

    assert [(d["type"], d["amount"], d["wallet_id"]) for d in lines] == [
        ("expense", "20.00", marco["id"])
    ]


async def test_spoken_amounts_give_typed_shares(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    chicca = await create_wallet(client, ame, "Chicca")

    _, lines = await _dinner(
        client,
        fake,
        ame,
        amount=None,
        contact_wallet_ids=[marco["id"], chicca["id"]],
        my_share=10,
        contact_shares=[30, "20,50"],
    )

    assert [(d["type"], d["amount"]) for d in lines] == [
        ("expense", "10.00"),
        ("transfer", "30.00"),
        ("transfer", "20.50"),
    ]


async def test_typed_shares_that_do_not_sum_to_the_amount_are_refused_naming_the_fix(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    fake.script(
        _call(
            WRITE,
            _bundle_input(amount=50, contact_wallet_ids=[marco["id"]], my_share=10, contact_shares=[30]),
        ),
        _say("ok"),
    )

    result = _results(await _turn(client, ame, "50, io 10 e Marco 30"))[0]

    assert result["is_error"] is True
    assert "sum" in result["content"]
    assert await _drafts(client, ame) == []


async def test_a_name_on_more_than_one_contact_wallet_leaves_its_person_open_and_the_answer_fills_it(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    rossi = await create_wallet(client, ame, "Marco Rossi")
    await create_wallet(client, ame, "Marco Bianchi")
    card = await create_wallet(client, ame, "Carta", type="checking")

    turn, lines = await _dinner(
        client, fake, ame, amount=40, wallet_id=card["id"], contact_wallet_ids=[None]
    )
    assert [(d["type"], d["amount"], d["destination_wallet_id"]) for d in lines] == [
        ("expense", "20.00", None),
        ("transfer", "20.00", None),
    ]
    key = lines[0]["bundle_key"]

    fake.script(
        _call(
            WRITE,
            _bundle_input(
                bundle=key, amount=40, wallet_id=card["id"], contact_wallet_ids=[rossi["id"]]
            ),
        ),
        _say("ok"),
    )
    answer = await _turn(client, ame, "Rossi", transcript=turn["transcript_tail"])

    assert _results(answer)[0]["is_error"] is False
    after = [d for d in await _drafts(client, ame) if d["bundle_key"] == key]
    assert [(d["type"], d["destination_wallet_id"]) for d in after] == [
        ("expense", None),
        ("transfer", rossi["id"]),
    ]
    assert {d["id"] for d in after}.isdisjoint({d["id"] for d in lines})


async def test_discard_removes_the_whole_bundle_of_the_conversation_only(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    turn, lines = await _dinner(client, fake, ame, amount=40, contact_wallet_ids=[marco["id"]])
    key = lines[0]["bundle_key"]
    _, other = await _dinner(client, fake, ame, amount=10, contact_wallet_ids=[marco["id"]])

    # A bundle of another conversation is out of reach.
    fake.script(_call(DISCARD, {"bundle": other[0]["bundle_key"]}), _say("no"))
    refused = _results(await _turn(client, ame, "lascia stare", transcript=turn["transcript_tail"]))
    assert refused[0]["is_error"] is True

    fake.script(_call(DISCARD, {"bundle": key}), _say("ok"))
    done = _results(await _turn(client, ame, "lascia stare", transcript=turn["transcript_tail"]))

    assert done[0]["is_error"] is False
    assert {d["bundle_key"] for d in await _drafts(client, ame)} == {other[0]["bundle_key"]}


async def test_the_bundle_lines_are_not_drafts_the_single_draft_tools_can_change(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    turn, lines = await _dinner(client, fake, ame, amount=40, contact_wallet_ids=[marco["id"]])

    fake.script(_call("discard_draft_transaction", {"id": lines[0]["id"]}), _say("no"))
    refused = _results(await _turn(client, ame, "togli", transcript=turn["transcript_tail"]))

    assert refused[0]["is_error"] is True
    assert len(await _drafts(client, ame)) == 2


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        ({"contact_wallet_ids": []}, "at least one contact wallet"),
        ({"contact_wallet_ids": ["own"]}, "not a contact wallet"),
        ({"contact_wallet_ids": ["contact"], "wallet_id": "contact"}, "is a contact wallet"),
        ({"contact_wallet_ids": ["contact", "contact"]}, "twice"),
        ({"paid_by_wallet_id": "contact", "wallet_id": "own"}, "leave wallet_id null"),
        ({"contact_wallet_ids": ["contact"], "amount": 0.01}, "too small"),
    ],
)
async def test_contradictions_are_refused_naming_what_to_change(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
    fields: dict[str, Any],
    says: str,
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    ids = {
        "own": (await create_wallet(client, ame, "Carta", type="checking"))["id"],
        "contact": (await create_wallet(client, ame, "Marco"))["id"],
    }

    def resolve(value: Any) -> Any:
        if isinstance(value, list):
            return [resolve(v) for v in value]
        return ids.get(value, value) if isinstance(value, str) else value

    fake.script(
        _call(WRITE, _bundle_input(**{k: resolve(v) for k, v in fields.items()})), _say("ok")
    )
    result = _results(await _turn(client, ame, "cena"))[0]

    assert result["is_error"] is True
    assert says in result["content"]
    assert await _drafts(client, ame) == []


async def test_the_prompt_names_only_the_accounts_own_wallets(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    bea = await register_person(client, "bea", prefix=PREFIX)
    await create_wallet(client, bea, "Bea-Only-Checking", type="checking")
    await link(client, ame, bea, inviter_name="Ame-Typed-Name", invitee_name="Bea")
    fake.script(_say("nulla"))

    await _turn(client, ame, "ciao")

    system = fake.calls[-1].system
    assert "name=Bea type=contact" in system
    assert "Bea-Only-Checking" not in system
    assert "Ame-Typed-Name" not in system
    assert "@example.com" not in system


# --- Approve and Discard over HTTP -----------------------------------------------


def _bundle_url(key: str) -> str:
    return f"/draft-transactions/bundles/{key}"


async def test_approve_writes_what_the_form_would_with_the_wallet_and_category_chosen_once_and_mirrors(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, notifier = app_client
    ame = await _person(client, "ame")
    bea = await register_person(client, "bea", prefix=PREFIX)
    marco, bea_side = await link(client, ame, bea, invitee_name="Marco")
    chicca = await create_wallet(client, ame, "Chicca")
    card = await create_wallet(client, ame, "Carta", type="checking")
    food = await create_category(client, ame, "Cena")
    _, lines = await _dinner(
        client,
        fake,
        ame,
        amount=60,
        date="2026-11-20",
        description="Cena da Gino",
        contact_wallet_ids=[chicca["id"], marco["id"]],
    )
    key = lines[0]["bundle_key"]
    notifier.take()

    response = await client.post(
        f"{_bundle_url(key)}/approve",
        json={"wallet_id": card["id"], "category_id": food["id"]},
        headers=ame.auth,
    )

    assert response.status_code == 201, response.text
    written = response.json()["transactions"]
    assert [
        (t["type"], t["amount"], t["wallet_id"], t["source_wallet_id"], t["destination_wallet_id"])
        for t in written
    ] == [
        ("expense", "20.00", card["id"], None, None),
        ("transfer", "20.00", None, card["id"], chicca["id"]),
        ("transfer", "20.00", None, card["id"], marco["id"]),
    ]
    assert written[0]["category_id"] == food["id"]
    assert await _drafts(client, ame) == []
    # Mirrored exactly as from the form: Marco's Share reaches Bea as an
    # Expense on her Contact Wallet for Ame, with the Description.
    [mirrored] = await _drafts(client, bea)
    assert (mirrored["type"], mirrored["amount"], mirrored["wallet_id"], mirrored["description"]) == (
        "expense",
        "20.00",
        bea_side["id"],
        "Cena da Gino",
    )
    assert notifier.take() == [{bea.id}]


async def test_a_contact_paid_bundle_approves_into_the_expense_on_their_contact_wallet(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    food = await create_category(client, ame, "Pizza")
    _, lines = await _dinner(
        client, fake, ame, amount=30, date="2026-11-21", paid_by_wallet_id=marco["id"],
        contact_wallet_ids=[marco["id"], None],
    )

    response = await client.post(
        f"{_bundle_url(lines[0]['bundle_key'])}/approve",
        json={"category_id": food["id"]},
        headers=ame.auth,
    )

    assert response.status_code == 201, response.text
    [expense] = await transactions_on(client, ame, marco["id"])
    assert (expense["type"], expense["amount"], expense["category_id"]) == (
        "expense",
        "10.00",
        food["id"],
    )


async def test_a_refused_approve_writes_nothing_and_keeps_the_bundle(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, notifier = app_client
    ame = await _person(client, "ame")
    bea = await register_person(client, "bea", prefix=PREFIX)
    marco, _ = await link(client, ame, bea)
    chicca = await create_wallet(client, ame, "Chicca")
    card = await create_wallet(client, ame, "Carta", type="checking")
    _, lines = await _dinner(
        client, fake, ame, amount=60, date="2026-11-20",
        contact_wallet_ids=[marco["id"], chicca["id"]],
    )
    key = lines[0]["bundle_key"]
    frozen = await client.post(f"/wallets/{chicca['id']}/freeze", headers=ame.auth)
    assert frozen.status_code == 200, frozen.text
    notifier.take()

    response = await client.post(
        f"{_bundle_url(key)}/approve", json={"wallet_id": card["id"]}, headers=ame.auth
    )

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "wallet.frozen"
    assert len(await _drafts(client, ame)) == 3
    assert await transactions_on(client, ame, card["id"]) == []
    assert await _drafts(client, bea) == []
    assert notifier.take() == []


async def test_a_line_the_ledger_refuses_answers_the_ledgers_rule_code(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    """The card's Category is of the wrong Type: the line's own rule says
    so by its code (issue #152), and the bundle stays."""
    client, fake, _notifier = app_client
    ame = await _person(client, "ame-line-rule")
    chicca = await create_wallet(client, ame, "Chicca")
    card = await create_wallet(client, ame, "Carta", type="checking")
    salary = await create_category(client, ame, "Bundle line salary", type="income")
    _, lines = await _dinner(
        client, fake, ame, amount=60, date="2026-11-20", contact_wallet_ids=[chicca["id"]]
    )
    key = lines[0]["bundle_key"]

    response = await client.post(
        f"{_bundle_url(key)}/approve",
        json={"wallet_id": card["id"], "category_id": salary["id"]},
        headers=ame.auth,
    )

    assert response.status_code == 422, response.text
    assert (response.json()["code"], response.json()["params"]) == (
        "transaction.category_type",
        {},
    )
    assert len(await _drafts(client, ame)) == 2


async def test_a_bundle_missing_a_person_is_incomplete_and_the_form_payload_approves_it(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    card = await create_wallet(client, ame, "Carta", type="checking")
    _, lines = await _dinner(
        client, fake, ame, amount=40, date="2026-11-20", contact_wallet_ids=[None]
    )
    key = lines[0]["bundle_key"]

    refused = await client.post(
        f"{_bundle_url(key)}/approve", json={"wallet_id": card["id"]}, headers=ame.auth
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "draft.bundle_incomplete"
    assert len(await _drafts(client, ame)) == 2

    # The Shared Expense form, opened pre-filled, sends its own payload.
    response = await client.post(
        f"{_bundle_url(key)}/approve",
        json={
            "shared_expense": {
                "date": "2026-11-20",
                "amount": "40.00",
                "description": None,
                "wallet_id": card["id"],
                "category_id": None,
                "contact_wallet_ids": [marco["id"]],
                "include_me": True,
            }
        },
        headers=ame.auth,
    )

    assert response.status_code == 201, response.text
    assert [t["amount"] for t in response.json()["transactions"]] == ["20.00", "20.00"]
    assert await _drafts(client, ame) == []


async def test_a_bundle_approves_once_and_never_line_by_line(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, _ = app_client
    ame = await _person(client, "ame")
    marco = await create_wallet(client, ame, "Marco")
    card = await create_wallet(client, ame, "Carta", type="checking")
    _, lines = await _dinner(
        client, fake, ame, amount=40, date="2026-11-20", wallet_id=card["id"],
        contact_wallet_ids=[marco["id"]],
    )
    key = lines[0]["bundle_key"]

    one = await client.post(f"/draft-transactions/{lines[0]['id']}/approve", headers=ame.auth)
    assert one.status_code == 422, one.text
    assert one.json()["code"] == "draft.in_bundle"
    gone = await client.delete(f"/draft-transactions/{lines[1]['id']}", headers=ame.auth)
    assert gone.status_code == 422, gone.text
    assert gone.json()["code"] == "draft.in_bundle"

    first = await client.post(f"{_bundle_url(key)}/approve", json={}, headers=ame.auth)
    second = await client.post(f"{_bundle_url(key)}/approve", json={}, headers=ame.auth)

    assert first.status_code == 201, first.text
    assert second.status_code == 403, second.text
    assert len(await transactions_on(client, ame, card["id"])) == 2


async def test_discard_removes_every_line_and_another_account_gets_a_403(
    app_client: tuple[AsyncClient, ScriptedAssistantModel, RecordingNotifier],
) -> None:
    client, fake, notifier = app_client
    ame = await _person(client, "ame")
    bea = await register_person(client, "bea", prefix=PREFIX)
    marco = await create_wallet(client, ame, "Marco")
    _, lines = await _dinner(client, fake, ame, amount=40, contact_wallet_ids=[marco["id"]])
    key = lines[0]["bundle_key"]
    notifier.take()

    foreign_discard = await client.delete(_bundle_url(key), headers=bea.auth)
    foreign_approve = await client.post(f"{_bundle_url(key)}/approve", json={}, headers=bea.auth)
    assert (foreign_discard.status_code, foreign_approve.status_code) == (403, 403)

    response = await client.delete(_bundle_url(key), headers=ame.auth)

    assert response.status_code == 204, response.text
    assert await _drafts(client, ame) == []
    assert notifier.take() == []
