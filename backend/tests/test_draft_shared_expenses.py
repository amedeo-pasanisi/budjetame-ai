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
