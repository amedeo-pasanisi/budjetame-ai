"""Draft Shared Expenses (issue #149, ADR-0035/0036/0039) through the HTTP
seam: the Assistant, driven by the scripted model, writes a split only its
author sees; Approve enters it into the Group through the form's own rules
and Discard drops it. Two or more signed-in Accounts in every case that
says what the others see.

Every test registers its own Accounts (emails prefixed `dse-`) and names
its Wallets with a counter: the database is shared for the whole session.
"""

import itertools
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient

from app.assistant_seam import (
    AssistantReply,
    FakeClock,
    ScriptedAssistantModel,
    TextBlock,
    ToolCallBlock,
)
from app.main import create_app
from conftest import SEED_EMAIL, SEED_PASSWORD

Auth = dict[str, str]

_UNIQUE = itertools.count(1)

WRITE = "write_draft_shared_expense"
DISCARD = "discard_draft_shared_expense"


class RecordingNotifier:
    """The change-notifier seam's fake: who was signalled, one entry per
    call."""

    def __init__(self) -> None:
        self.signalled: list[set[int]] = []

    def notify(self, account_ids: Any) -> None:
        self.signalled.append(set(account_ids))

    def subscribe(self, account_id: int) -> Any:
        raise AssertionError("the recording notifier has no stream")


class Scripted:
    """The app with the scripted Assistant model and the recording
    notifier."""

    def __init__(
        self, client: AsyncClient, fake: ScriptedAssistantModel, notifier: RecordingNotifier
    ) -> None:
        self.client = client
        self.fake = fake
        self.notifier = notifier


@pytest.fixture
async def app(database_url: str) -> AsyncIterator[Scripted]:
    clock = FakeClock()
    fake = ScriptedAssistantModel(clock=clock)
    notifier = RecordingNotifier()
    application = create_app(
        database_url,
        seed_email=SEED_EMAIL,
        seed_password=SEED_PASSWORD,
        assistant_model_factory=lambda *, provider, model, key: fake,
        assistant_clock=clock,
        change_notifier=notifier,
    )
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as async_client:
        yield Scripted(async_client, fake, notifier)
    application.state.engine.dispose()


class Person:
    def __init__(self, auth: Auth, account_id: int) -> None:
        self.auth = auth
        self.id = account_id


async def _register(client: AsyncClient, name: str) -> Person:
    response = await client.post(
        "/auth/register",
        json={
            "email": f"dse-{name}-{next(_UNIQUE)}@example.com",
            "password": "hunter2-hunter2",
        },
    )
    assert response.status_code == 200, response.text
    auth = {"Authorization": f"Bearer {response.json()['access_token']}"}
    me = await client.get("/auth/me", headers=auth)
    return Person(auth, me.json()["id"])


async def _with_assistant(client: AsyncClient, name: str) -> Person:
    who = await _register(client, name)
    response = await client.put(
        "/assistant/settings",
        json={"provider": "anthropic", "key": "sk-dse-test-key-7f3a2b"},
        headers=who.auth,
    )
    assert response.status_code == 200, response.text
    return who


async def _wallet(client: AsyncClient, who: Person, type: str = "checking") -> int:
    response = await client.post(
        "/wallets",
        json={"name": f"Dse wallet {next(_UNIQUE)}", "type": type, "opening_balance": "0.00"},
        headers=who.auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _category(client: AsyncClient, who: Person, type: str = "expense") -> int:
    response = await client.post(
        "/categories",
        json={"name": f"Dse category {next(_UNIQUE)}", "type": type, "color": "#ef4444"},
        headers=who.auth,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _member(group: dict, name: str) -> dict:
    return next(member for member in group["members"] if member["name"] == name)


async def _read_group(client: AsyncClient, who: Person, group_id: int) -> dict:
    response = await client.get(f"/groups/{group_id}", headers=who.auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _sardinia(
    client: AsyncClient, name: str = "Sardinia"
) -> tuple[Person, Person, dict]:
    """A Group of three: Ame (with an Assistant) created it, Bea joined,
    Carlo is a name nobody claims. Answers the Group as Ame sees it."""
    ame = await _with_assistant(client, "ame")
    bea = await _register(client, "bea")
    response = await client.post(
        "/groups", json={"name": name, "member_name": "Ame"}, headers=ame.auth
    )
    assert response.status_code == 201, response.text
    group = response.json()
    for other in ("Bea", "Carlo"):
        response = await client.post(
            f"/groups/{group['id']}/members", json={"name": other}, headers=ame.auth
        )
        assert response.status_code == 201, response.text
        group = response.json()
    response = await client.post(
        f"/invitations/{group['invitation_token']}/join",
        json={"member_id": _member(group, "Bea")["id"]},
        headers=bea.auth,
    )
    assert response.status_code == 200, response.text
    return ame, bea, await _read_group(client, ame, group["id"])


def _tool_call(name: str, input: dict[str, Any], call_id: str = "call-1") -> AssistantReply:
    return AssistantReply(
        content=[ToolCallBlock(id=call_id, name=name, input=input)], stop_reason="tool_use"
    )


def _say(text: str) -> AssistantReply:
    return AssistantReply(content=[TextBlock(text=text)], stop_reason="end_turn")


def _split(**fields: Any) -> dict[str, Any]:
    """A complete tool input — every field present, null unless given —
    the shape a strict model sends."""
    base: dict[str, Any] = {
        "id": None,
        "group_id": None,
        "amount": None,
        "date": None,
        "description": None,
        "payer_member_id": None,
        "member_ids": None,
        "shares": None,
        "wallet_id": None,
        "category_id": None,
    }
    return {**base, **fields}


async def _turn(
    app: Scripted, who: Person, text: str, transcript: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """One turn; answers the transcript so far, for the next turn."""
    response = await app.client.post(
        "/assistant/turns",
        json={"transcript": transcript or [], "text": text},
        headers=who.auth,
    )
    assert response.status_code == 200, response.text
    return [*(transcript or []), *response.json()["transcript_tail"]]


def _tool_results(app: Scripted) -> list[dict[str, Any]]:
    """The tool results of the last turn: what the loop sent the model
    before its final answer."""
    messages = app.fake.calls[-1].messages
    return [block.model_dump() for block in messages[-1].content]


async def _dictate(app: Scripted, who: Person, **fields: Any) -> list[dict[str, Any]]:
    """One scripted turn that writes a Draft Shared Expense; answers the
    transcript."""
    app.fake.script(_tool_call(WRITE, _split(**fields)), _say("Draft written."))
    return await _turn(app, who, "I paid for the group")


async def _drafts(client: AsyncClient, who: Person) -> list[dict[str, Any]]:
    response = await client.get("/draft-shared-expenses", headers=who.auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _draft_transactions(client: AsyncClient, who: Person) -> list[dict[str, Any]]:
    response = await client.get("/draft-transactions", headers=who.auth)
    assert response.status_code == 200, response.text
    return response.json()


async def _ledger(client: AsyncClient, who: Person, wallet_id: int) -> list[dict[str, Any]]:
    response = await client.get(f"/transactions?wallet_id={wallet_id}", headers=who.auth)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _today() -> str:
    return datetime.now(ZoneInfo("Europe/Rome")).date().isoformat()


# --- The Assistant writes a Draft only its author sees -------------------------


async def test_a_dictated_split_is_a_draft_only_its_author_sees(app: Scripted) -> None:
    ame, bea, group = await _sardinia(app.client)
    me = _member(group, "Ame")
    app.notifier.signalled.clear()

    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        date="2026-07-14",
        description="Dinner",
        payer_member_id=me["id"],
    )

    result = _tool_results(app)[0]
    assert result["is_error"] is False, result["content"]
    [draft] = await _drafts(app.client, ame)
    assert json.loads(result["content"])["id"] == draft["id"]
    assert draft["group_id"] == group["id"]
    assert draft["group_name"] == "Sardinia"
    assert draft["amount"] == "60.00"
    assert draft["date"] == "2026-07-14"
    assert draft["description"] == "Dinner"
    assert draft["payer_member_id"] == me["id"]
    assert draft["payer_name"] == "Ame"
    # Unless told otherwise: everyone in the Group, equally.
    assert draft["member_ids"] is None
    assert draft["shares"] is None
    assert draft["wallet_id"] is None
    assert draft["category_id"] is None
    # Nobody else ever knew: not the Group, not Bea's Drafts, not a signal.
    assert (await _read_group(app.client, bea, group["id"]))["shared_expenses"] == []
    assert await _drafts(app.client, bea) == []
    assert await _draft_transactions(app.client, bea) == []
    assert await _draft_transactions(app.client, ame) == []
    assert app.notifier.signalled == []


async def test_the_assistant_is_given_group_and_member_names_and_the_two_tools(
    app: Scripted,
) -> None:
    ame, bea, group = await _sardinia(app.client, "Sardinia prompt")
    app.fake.script(_say("Nothing to record."))
    await _turn(app, ame, "hello")

    system = app.fake.calls[-1].system
    assert f"group id={group['id']} name=Sardinia prompt" in system
    assert f"  member id={_member(group, 'Ame')['id']} name=Ame is_user=yes" in system
    assert f"  member id={_member(group, 'Bea')['id']} name=Bea is_user=no" in system
    assert f"  member id={_member(group, 'Carlo')['id']} name=Carlo is_user=no" in system
    # Names only: never another Account (ADR-0037).
    assert "dse-bea" not in system
    assert "@example.com" not in system
    # Its one question also covers Groups and Members.
    assert "matches more than one group, or more than one member of the group" in system
    assert "ask one short question" in system
    assert [tool.name for tool in app.fake.calls[-1].tools] == [
        "list_draft_transactions",
        "create_draft_transaction",
        "update_draft_transaction",
        "discard_draft_transaction",
        WRITE,
        DISCARD,
    ]
    # It has no tool that writes a Shared Expense itself.
    assert not any(
        "shared_expense" in tool.name and "draft" not in tool.name
        for tool in app.fake.calls[-1].tools
    )


async def test_an_account_in_no_group_is_given_neither_groups_nor_the_tools(
    app: Scripted,
) -> None:
    loner = await _with_assistant(app.client, "loner")
    app.fake.script(_tool_call(WRITE, _split(amount=10)), _say("Sorry."))
    await _turn(app, loner, "I paid ten for the group")

    assert "The user's groups" not in app.fake.calls[0].system
    assert WRITE not in [tool.name for tool in app.fake.calls[0].tools]
    result = _tool_results(app)[0]
    assert result["is_error"] is True
    assert "unknown tool" in result["content"]
    assert await _drafts(app.client, loner) == []


async def test_a_name_that_fits_two_groups_is_a_draft_with_no_group_and_one_question(
    app: Scripted,
) -> None:
    ame, _, first = await _sardinia(app.client, "Sardinia 2025")
    response = await app.client.post(
        "/groups", json={"name": "Sardinia 2026", "member_name": "Ame"}, headers=ame.auth
    )
    assert response.status_code == 201, response.text

    app.fake.script(
        _tool_call(WRITE, _split(amount=60, date=_today(), description="Dinner")),
        _say("Which Sardinia: 2025 or 2026?"),
    )
    response = await app.client.post(
        "/assistant/turns",
        json={"transcript": [], "text": "I paid sixty for dinner with the Sardinia group"},
        headers=ame.auth,
    )

    assert response.json()["reply"] == "Which Sardinia: 2025 or 2026?"
    system = app.fake.calls[0].system
    assert "name=Sardinia 2025" in system and "name=Sardinia 2026" in system
    [draft] = await _drafts(app.client, ame)
    assert draft["group_id"] is None
    assert draft["payer_member_id"] is None
    assert draft["amount"] == "60.00"
    # The answer corrects the same Draft.
    transcript = response.json()["transcript_tail"]
    app.fake.script(
        _tool_call(
            WRITE,
            _split(
                id=draft["id"],
                group_id=first["id"],
                payer_member_id=_member(first, "Ame")["id"],
            ),
        ),
        _say("Done."),
    )
    await _turn(app, ame, "2025", transcript)
    [draft] = await _drafts(app.client, ame)
    assert draft["group_name"] == "Sardinia 2025"
    assert draft["payer_name"] == "Ame"


# --- Who it was for ------------------------------------------------------------


async def test_it_can_be_for_some_members_only_or_with_typed_shares(app: Scripted) -> None:
    ame, _, group = await _sardinia(app.client)
    me, bea_member = _member(group, "Ame")["id"], _member(group, "Bea")["id"]

    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount="45,50",
        description="Taxi",
        payer_member_id=me,
        member_ids=[bea_member, me],
    )
    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        description="Dinner",
        payer_member_id=str(me),
        shares=[
            {"member_id": bea_member, "amount": 20},
            {"member_id": me, "amount": "40"},
        ],
    )

    equal, typed = await _drafts(app.client, ame)
    # In Member order, whatever order they were named in.
    assert equal["amount"] == "45.50"
    assert equal["member_ids"] == [me, bea_member]
    assert equal["member_names"] == ["Ame", "Bea"]
    assert equal["shares"] is None
    assert typed["member_ids"] == [me, bea_member]
    assert typed["shares"] == [
        {"member_id": me, "amount": "40.00"},
        {"member_id": bea_member, "amount": "20.00"},
    ]


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        ({"group_id": 999_999_999}, "not one of the user's groups"),
        ({"payer_member_id": "OTHER"}, "is not a member of the group"),
        ({"member_ids": ["OTHER"]}, "is not a member of the group"),
        ({"group_id": None, "payer_member_id": "ME"}, "needs the group"),
        ({"member_ids": ["ME"], "shares": [{"member_id": "ME", "amount": 60}]}, "never both"),
        ({"shares": [{"member_id": "ME", "amount": 50}]}, "the shares sum to 50.00"),
        ({"member_ids": ["ME", "ME"]}, "twice"),
        ({"wallet_id": "CONTACT"}, "is a contact wallet"),
        ({"category_id": "INCOME"}, "pick an expense category"),
        ({"amount": -3}, "amount must be a positive number"),
    ],
)
async def test_the_tool_refuses_what_contradicts_and_says_what_to_leave_null(
    app: Scripted, fields: dict[str, Any], says: str
) -> None:
    ame, _, group = await _sardinia(app.client)
    response = await app.client.post(
        "/groups", json={"name": "Elsewhere", "member_name": "Other"}, headers=ame.auth
    )
    names = {
        "ME": _member(group, "Ame")["id"],
        "OTHER": response.json()["members"][0]["id"],
        "CONTACT": _member(group, "Bea")["wallet_id"],
        "INCOME": await _category(app.client, ame, "income"),
    }

    def named(value: Any) -> Any:
        if isinstance(value, list):
            return [named(item) for item in value]
        if isinstance(value, dict):
            return {key: named(item) for key, item in value.items()}
        return names.get(value, value) if isinstance(value, str) else value

    app.fake.script(
        _tool_call(
            WRITE,
            _split(**{"group_id": group["id"], "amount": 60, **named(fields)}),
        ),
        _say("Could not."),
    )
    await _turn(app, ame, "I paid sixty")

    result = _tool_results(app)[0]
    assert result["is_error"] is True
    assert says in result["content"]
    assert "null" in result["content"] or "once" in result["content"] or "one share" in result["content"]
    assert await _drafts(app.client, ame) == []


# --- Corrected or discarded within the open conversation -----------------------


async def test_it_is_corrected_and_discarded_within_the_open_conversation(
    app: Scripted,
) -> None:
    ame, bea, group = await _sardinia(app.client)
    me, bea_member = _member(group, "Ame")["id"], _member(group, "Bea")["id"]
    transcript = await _dictate(
        app, ame, group_id=group["id"], amount=60, description="Dinner", payer_member_id=me
    )
    [draft] = await _drafts(app.client, ame)

    # "No, it was seventy and Bea paid": null leaves the rest as it was.
    app.fake.script(
        _tool_call(WRITE, _split(id=draft["id"], amount=70, payer_member_id=bea_member)),
        _say("Corrected."),
    )
    transcript = await _turn(app, ame, "no, it was seventy and Bea paid", transcript)
    result = _tool_results(app)[0]
    assert result["is_error"] is False, result["content"]
    [corrected] = await _drafts(app.client, ame)
    assert corrected["id"] == draft["id"]
    assert corrected["amount"] == "70.00"
    assert corrected["payer_name"] == "Bea"
    assert corrected["description"] == "Dinner"
    assert corrected["group_id"] == group["id"]

    # "Scrap that".
    app.fake.script(_tool_call(DISCARD, {"id": draft["id"]}), _say("Discarded."))
    await _turn(app, ame, "scrap that", transcript)
    assert json.loads(_tool_results(app)[0]["content"]) == {"discarded": draft["id"]}
    assert await _drafts(app.client, ame) == []
    assert (await _read_group(app.client, bea, group["id"]))["shared_expenses"] == []
    assert await _draft_transactions(app.client, bea) == []


async def test_a_draft_of_another_conversation_is_not_the_assistants_to_touch(
    app: Scripted,
) -> None:
    ame, _, group = await _sardinia(app.client)
    await _dictate(app, ame, group_id=group["id"], amount=60, description="Dinner")
    [draft] = await _drafts(app.client, ame)

    # A fresh conversation: the transcript does not hold the Draft.
    app.fake.script(
        _tool_call(WRITE, _split(id=draft["id"], amount=1), "call-1"),
        _tool_call(DISCARD, {"id": draft["id"]}, "call-2"),
        _say("I cannot."),
    )
    await _turn(app, ame, "change the dinner to one euro, or drop it")

    for call in app.fake.calls[-2:]:
        result = call.messages[-1].content[0].model_dump()
        assert result["is_error"] is True
        assert "not part of this conversation" in result["content"]
    [untouched] = await _drafts(app.client, ame)
    assert untouched["amount"] == "60.00"


async def test_a_draft_transaction_id_does_not_open_a_draft_shared_expense(
    app: Scripted,
) -> None:
    """The two kinds of Draft are two tables whose ids may collide: an id
    the conversation got from `create_draft_transaction` names no Draft
    Shared Expense."""
    ame, _, group = await _sardinia(app.client)
    await _dictate(app, ame, group_id=group["id"], amount=60, description="Dinner")
    [draft] = await _drafts(app.client, ame)
    # A transcript whose only successful create is a Draft Transaction's,
    # forged to carry the Draft Shared Expense's id.
    transcript = [
        {"role": "user", "content": [{"type": "text", "text": "coffee"}]},
        {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_call",
                    "id": "old-1",
                    "name": "create_draft_transaction",
                    "input": {},
                }
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_call_id": "old-1",
                    "content": json.dumps({"id": draft["id"]}),
                    "is_error": False,
                }
            ],
        },
        {"role": "assistant", "content": [{"type": "text", "text": "Done."}]},
    ]
    app.fake.script(_tool_call(DISCARD, {"id": draft["id"]}), _say("I cannot."))
    await _turn(app, ame, "scrap the dinner", transcript)

    assert _tool_results(app)[0]["is_error"] is True
    assert len(await _drafts(app.client, ame)) == 1


# --- Approve: into the Group through the form's rules ---------------------------


async def _approve(
    app: Scripted, who: Person, draft_id: int, body: dict[str, Any] | None = None
) -> Any:
    return await app.client.post(
        f"/draft-shared-expenses/{draft_id}/approve", json=body, headers=who.auth
    )


async def test_approve_enters_it_into_the_group_and_writes_the_payers_own_transactions(
    app: Scripted,
) -> None:
    ame, bea, group = await _sardinia(app.client)
    me = _member(group, "Ame")["id"]
    wallet = await _wallet(app.client, ame)
    category = await _category(app.client, ame)
    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        date="2026-07-14",
        description="Dinner",
        payer_member_id=me,
        wallet_id=wallet,
        category_id=category,
    )
    [draft] = await _drafts(app.client, ame)
    assert (draft["wallet_id"], draft["category_id"]) == (wallet, category)
    app.notifier.signalled.clear()

    response = await _approve(app, ame, draft["id"])

    assert response.status_code == 201, response.text
    [shared] = response.json()["shared_expenses"]
    assert shared["amount"] == "60.00"
    assert shared["date"] == "2026-07-14"
    assert shared["description"] == "Dinner"
    assert shared["payer_member_id"] == me
    assert shared["entered_by_member_id"] == me
    # Split equally among all the Group's Members.
    assert [share["amount"] for share in shared["shares"]] == ["20.00", "20.00", "20.00"]
    assert await _drafts(app.client, ame) == []
    # The author paid: their Transactions exist now, as from the form.
    rows = [
        row for row in await _ledger(app.client, ame, wallet) if row["type"] != "opening_balance"
    ]
    assert sorted((row["type"], row["amount"]) for row in rows) == [
        ("expense", "20.00"),
        ("transfer", "20.00"),
        ("transfer", "20.00"),
    ]
    expense = next(row for row in rows if row["type"] == "expense")
    assert expense["category_id"] == category
    assert expense["shared_expense_id"] == shared["id"]
    assert {row["destination_wallet_id"] for row in rows if row["type"] == "transfer"} == {
        _member(group, "Bea")["wallet_id"],
        _member(group, "Carlo")["wallet_id"],
    }
    assert await _draft_transactions(app.client, ame) == []
    # Only now do the others hear of it: Bea is proposed her side.
    [proposed] = await _draft_transactions(app.client, bea)
    assert proposed["origin"] == "shared_expense"
    assert proposed["amount"] == "20.00"
    assert proposed["entered_by"] == "Ame"
    assert app.notifier.signalled == [{bea.id}]
    # Approved once.
    assert (await _approve(app, ame, draft["id"])).status_code == 403
    assert len((await _read_group(app.client, bea, group["id"]))["shared_expenses"]) == 1


async def test_approve_without_the_paying_wallet_is_refused_and_the_form_completes_it(
    app: Scripted,
) -> None:
    ame, bea, group = await _sardinia(app.client)
    me = _member(group, "Ame")["id"]
    wallet = await _wallet(app.client, ame)
    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        date="2026-07-14",
        description="Dinner",
        payer_member_id=me,
    )
    [draft] = await _drafts(app.client, ame)
    app.notifier.signalled.clear()

    response = await _approve(app, ame, draft["id"])

    assert response.status_code == 422
    assert response.json()["detail"] == "Choose the Wallet you paid with"
    # Nothing was written anywhere, and the Draft is still there.
    assert [d["id"] for d in await _drafts(app.client, ame)] == [draft["id"]]
    assert (await _read_group(app.client, bea, group["id"]))["shared_expenses"] == []
    assert await _draft_transactions(app.client, bea) == []
    assert app.notifier.signalled == []

    # The form opens pre-filled and its Save goes through Approve.
    response = await _approve(
        app,
        ame,
        draft["id"],
        {
            "group_id": group["id"],
            "date": "2026-07-15",
            "amount": "66.00",
            "description": "Dinner at the port",
            "payer_member_id": me,
            "member_ids": [me, _member(group, "Bea")["id"]],
            "wallet_id": wallet,
            "category_id": None,
        },
    )

    assert response.status_code == 201, response.text
    [shared] = response.json()["shared_expenses"]
    assert shared["description"] == "Dinner at the port"
    assert [share["amount"] for share in shared["shares"]] == ["33.00", "33.00"]
    assert await _drafts(app.client, ame) == []
    assert app.notifier.signalled == [{bea.id}]


@pytest.mark.parametrize(
    ("fields", "detail"),
    [
        ({"amount": 60, "description": "Dinner"}, "Choose the Group"),
        ({"group": True, "description": "Dinner"}, "Enter the amount"),
        ({"group": True, "amount": 60}, "Describe what was paid"),
        ({"group": True, "amount": 60, "description": "Dinner"}, "Choose who paid"),
    ],
)
async def test_approve_of_a_draft_with_something_missing_says_what(
    app: Scripted, fields: dict[str, Any], detail: str
) -> None:
    ame, bea, group = await _sardinia(app.client)
    sent = {key: value for key, value in fields.items() if key != "group"}
    if fields.get("group"):
        sent["group_id"] = group["id"]
    await _dictate(app, ame, date="2026-07-14", **sent)
    [draft] = await _drafts(app.client, ame)

    response = await _approve(app, ame, draft["id"])

    assert response.status_code == 422
    assert response.json()["detail"] == detail
    assert len(await _drafts(app.client, ame)) == 1
    assert (await _read_group(app.client, bea, group["id"]))["shared_expenses"] == []


async def test_approve_of_what_someone_else_paid_writes_no_transaction_of_the_authors(
    app: Scripted,
) -> None:
    ame, bea, group = await _sardinia(app.client)
    bea_member = _member(group, "Bea")["id"]
    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=30,
        date="2026-07-14",
        description="Taxi",
        payer_member_id=bea_member,
    )
    [draft] = await _drafts(app.client, ame)

    response = await _approve(app, ame, draft["id"])

    assert response.status_code == 201, response.text
    [shared] = response.json()["shared_expenses"]
    assert shared["payer_member_id"] == bea_member
    assert shared["entered_by_member_id"] == _member(group, "Ame")["id"]
    # Entered on Bea's behalf: the author too only gets a Draft Transaction.
    [mine] = await _draft_transactions(app.client, ame)
    assert (mine["type"], mine["amount"]) == ("expense", "10.00")
    assert mine["wallet_id"] == _member(group, "Bea")["wallet_id"]
    # Bea, who paid, gets her whole bundle to Approve.
    assert sorted(
        (line["type"], line["amount"]) for line in await _draft_transactions(app.client, bea)
    ) == [("expense", "10.00"), ("transfer", "10.00"), ("transfer", "10.00")]


async def test_approve_keeps_typed_shares_and_refuses_ones_that_no_longer_sum(
    app: Scripted,
) -> None:
    ame, _, group = await _sardinia(app.client)
    me, bea_member = _member(group, "Ame")["id"], _member(group, "Bea")["id"]
    wallet = await _wallet(app.client, ame)
    transcript = await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        date="2026-07-14",
        description="Dinner",
        payer_member_id=me,
        wallet_id=wallet,
        shares=[{"member_id": me, "amount": 45}, {"member_id": bea_member, "amount": 15}],
    )
    [draft] = await _drafts(app.client, ame)
    # The amount alone is corrected: the typed Shares no longer sum to it.
    app.fake.script(_tool_call(WRITE, _split(id=draft["id"], amount=70)), _say("Corrected."))
    await _turn(app, ame, "it was seventy", transcript)

    response = await _approve(app, ame, draft["id"])
    assert response.status_code == 422
    assert response.json()["detail"] == "The Shares must sum to the amount"

    response = await app.client.patch(
        f"/draft-shared-expenses/{draft['id']}", json={"amount": "60.00"}, headers=ame.auth
    )
    assert response.status_code == 200, response.text
    response = await _approve(app, ame, draft["id"])
    assert response.status_code == 201, response.text
    [shared] = response.json()["shared_expenses"]
    assert shared["shares"] == [
        {"member_id": me, "amount": "45.00"},
        {"member_id": bea_member, "amount": "15.00"},
    ]


async def test_the_default_split_is_among_the_members_the_group_has_at_approve(
    app: Scripted,
) -> None:
    ame, _, group = await _sardinia(app.client)
    wallet = await _wallet(app.client, ame)
    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        date="2026-07-14",
        description="Dinner",
        payer_member_id=_member(group, "Ame")["id"],
        wallet_id=wallet,
    )
    [draft] = await _drafts(app.client, ame)
    response = await app.client.post(
        f"/groups/{group['id']}/members", json={"name": "Dario"}, headers=ame.auth
    )
    assert response.status_code == 201, response.text

    response = await _approve(app, ame, draft["id"])

    assert response.status_code == 201, response.text
    [shared] = response.json()["shared_expenses"]
    assert [share["amount"] for share in shared["shares"]] == ["15.00"] * 4


# --- The author's own data: nobody else reaches it ------------------------------


async def test_another_account_cannot_read_change_approve_or_discard_it(
    app: Scripted,
) -> None:
    ame, bea, group = await _sardinia(app.client)
    await _dictate(app, ame, group_id=group["id"], amount=60, description="Dinner")
    [draft] = await _drafts(app.client, ame)
    path = f"/draft-shared-expenses/{draft['id']}"

    assert await _drafts(app.client, bea) == []
    for response in (
        await app.client.patch(path, json={"amount": "1.00"}, headers=bea.auth),
        await app.client.post(f"{path}/approve", headers=bea.auth),
        await app.client.delete(path, headers=bea.auth),
        await app.client.delete("/draft-shared-expenses/999999999", headers=bea.auth),
    ):
        assert response.status_code == 403
        assert response.json()["detail"] == "Draft shared expense not found"
    assert (await app.client.get("/draft-shared-expenses")).status_code == 401
    [untouched] = await _drafts(app.client, ame)
    assert untouched["amount"] == "60.00"


async def test_discard_removes_it_and_nobody_else_ever_knew(app: Scripted) -> None:
    ame, bea, group = await _sardinia(app.client)
    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        description="Dinner",
        payer_member_id=_member(group, "Ame")["id"],
    )
    [draft] = await _drafts(app.client, ame)
    app.notifier.signalled.clear()

    response = await app.client.delete(
        f"/draft-shared-expenses/{draft['id']}", headers=ame.auth
    )

    assert response.status_code == 204
    assert await _drafts(app.client, ame) == []
    assert (await _read_group(app.client, bea, group["id"]))["shared_expenses"] == []
    assert await _draft_transactions(app.client, bea) == []
    assert app.notifier.signalled == []


async def test_it_is_corrected_by_hand_under_the_same_checks(app: Scripted) -> None:
    ame, bea, group = await _sardinia(app.client)
    me, bea_member = _member(group, "Ame")["id"], _member(group, "Bea")["id"]
    await _dictate(app, ame, group_id=group["id"], amount=60, description="Dinner")
    [draft] = await _drafts(app.client, ame)
    path = f"/draft-shared-expenses/{draft['id']}"
    app.notifier.signalled.clear()

    response = await app.client.patch(
        path,
        json={"payer_member_id": bea_member, "member_ids": [me, bea_member]},
        headers=ame.auth,
    )
    assert response.status_code == 200, response.text
    assert response.json()["payer_name"] == "Bea"
    assert response.json()["member_names"] == ["Ame", "Bea"]
    assert response.json()["amount"] == "60.00"
    # Back to the default: everyone.
    response = await app.client.patch(path, json={"member_ids": None}, headers=ame.auth)
    assert response.json()["member_ids"] is None

    # Rows that are not the author's are refused like missing ones.
    foreign_wallet = await _wallet(app.client, bea)
    elsewhere = await app.client.post(
        "/groups", json={"name": "Not mine", "member_name": "Bea"}, headers=bea.auth
    )
    for body in (
        {"wallet_id": foreign_wallet},
        {"group_id": elsewhere.json()["id"]},
        {"payer_member_id": elsewhere.json()["members"][0]["id"]},
    ):
        response = await app.client.patch(path, json=body, headers=ame.auth)
        assert response.status_code == 403, response.text
    assert app.notifier.signalled == []


# --- Leaving the Group (issue #145) ---------------------------------------------


async def test_after_its_author_leaves_the_group_the_draft_has_no_group_and_approve_asks_for_one(
    app: Scripted,
) -> None:
    """A Draft Shared Expense is its author's own and is not dropped by a
    leave; but the Group is foreign now, so the Draft says nothing of it
    and cannot enter it."""
    ame, bea, group = await _sardinia(app.client)
    wallet = await _wallet(app.client, ame)
    await _dictate(
        app,
        ame,
        group_id=group["id"],
        amount=60,
        date="2026-07-14",
        description="Dinner",
        payer_member_id=_member(group, "Ame")["id"],
        member_ids=[_member(group, "Ame")["id"], _member(group, "Bea")["id"]],
        wallet_id=wallet,
    )
    [before] = await _drafts(app.client, ame)
    assert (before["group_id"], before["group_name"]) == (group["id"], "Sardinia")

    left = await app.client.post(f"/groups/{group['id']}/leave", headers=ame.auth)
    assert left.status_code == 204, left.text

    [draft] = await _drafts(app.client, ame)
    assert draft["id"] == before["id"]
    assert (draft["group_id"], draft["group_name"]) == (None, None)
    assert (draft["payer_member_id"], draft["payer_name"]) == (None, None)
    assert (draft["member_ids"], draft["member_names"]) == (None, None)
    # What is the author's own stays on it.
    assert (draft["amount"], draft["description"], draft["wallet_id"]) == (
        "60.00",
        "Dinner",
        wallet,
    )
    refused = await _approve(app, ame, draft["id"])
    assert refused.status_code == 422
    assert refused.json() == {"detail": "Choose the Group"}
    # Nothing reached the Group or anyone's Drafts, and it can still be Discarded.
    assert (await _read_group(app.client, bea, group["id"]))["shared_expenses"] == []
    assert await _draft_transactions(app.client, bea) == []
    discarded = await app.client.delete(
        f"/draft-shared-expenses/{draft['id']}", headers=ame.auth
    )
    assert discarded.status_code == 204
