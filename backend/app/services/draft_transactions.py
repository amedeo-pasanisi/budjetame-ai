"""Draft Transaction rules (ADR-0036, issues #122/#123/#125). Called by the
HTTP layer and, once the Assistant lands (#128), by its tools; never from
tests.

A Draft is a stored, unapproved record of a money movement: the fields of
a Transaction, any of which may be missing. The only rule enforced on a
Draft's own writes is ownership — every Wallet, Category or Recurring
definition a Draft points at must belong to the Account (ADR-0003) —
because the create rules the form applies (Wallet and Category types,
Recurring pins, frozen Wallets) run at Approve time, not at Draft time: a
Wallet frozen in between or a pin paid in between surfaces then, as the
form's rule errors. So a Draft lists the Recurring definitions it is meant
to pay, in order and with no Occurrence pinned (ADR-0041, issue #167):
Approve turns each into a Recurring link, paying what is oldest then, or
refuses the whole. Approve (#125) is one step in one database
transaction: the same `create_transaction` the ledger uses judges the
Draft (or the edited fields the form sends back), inserts the Transaction
and the Draft is deleted before the commit — so a Draft is never approved
twice and never left behind. A Draft counts toward nothing: it lives in
its own table and no derived read, Export, Backup, Restore or Duplicate
check ever selects from it.
"""

from collections.abc import Iterable, Mapping
from datetime import date as DateObj
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Category,
    DraftRecurringLink,
    DraftTransaction,
    Transaction,
    Wallet,
)
from app.services import bundle_keys
from app.services import mirrors as mirror_service
from app.services import recurring as recurring_service
from app.services.recurring import COST, INCOME, Kind
from app.services.rules import RuleError
from app.services.scoping import owned_or_raise
from app.services.transactions import (
    LinkRequest,
    TransactionRuleError,
    create_transaction,
)

# The fields a Draft carries, in the wire's order; the endpoints write any
# subset of them. `links` is the ordered list of Recurring definitions the
# Draft is meant to pay (`links_of`); the others are columns.
DRAFT_FIELDS = (
    "type",
    "amount",
    "date",
    "wallet_id",
    "source_wallet_id",
    "destination_wallet_id",
    "category_id",
    "links",
    "description",
)

# Which referenced table each id field points at; the ownership check reads
# it so a Draft can never reference another Account's row (ADR-0003).
_REFERENCES: dict[str, Any] = {
    "wallet_id": Wallet,
    "source_wallet_id": Wallet,
    "destination_wallet_id": Wallet,
    "category_id": Category,
}

# The kinds by the name the wire gives them.
_KINDS: dict[str, Kind] = {COST.noun: COST, INCOME.noun: INCOME}

# One listed definition as the wire and the callers name it: `kind`
# ("cost" or "income") and `definition_id`. Unlike a Transaction's link
# entry it says its kind: a Draft may have no type yet to tell it, and the
# two kinds number their definitions apart.
DraftLink = Mapping[str, Any]


def links_of(draft: DraftTransaction) -> list[dict[str, Any]]:
    """The Recurring definitions a Draft is meant to pay, in order, each as
    `{"kind", "definition_id"}` — what a write takes back."""
    return [
        {"kind": COST.noun, "definition_id": link.recurring_cost_id}
        if link.recurring_cost_id is not None
        else {"kind": INCOME.noun, "definition_id": link.recurring_income_id}
        for link in draft.links
    ]


def _link_rows(links: Iterable[DraftLink] | None) -> list[DraftRecurringLink]:
    """The rows of a list of intended definitions; no list is no rows."""
    return [
        DraftRecurringLink(
            recurring_cost_id=link["definition_id"] if link["kind"] == COST.noun else None,
            recurring_income_id=link["definition_id"] if link["kind"] == INCOME.noun else None,
        )
        for link in links or ()
    ]


class DraftRuleError(RuleError):
    """A rule of mirrored Drafts was broken (ADR-0039); it names itself by
    `code`."""


def _check_fixed_fields(
    session: Session, draft: DraftTransaction, fields: dict[str, Any]
) -> None:
    """Refuse a write that would change what a mirrored Draft fixes (issue
    #156): it is a Transfer of that amount on that day with that person,
    and only the Wallet of one's own is to pick. A field sent back with the
    value it already has is no change — the form sends every field."""
    for field in mirror_service.fixed_fields(session, draft):
        if field not in fields:
            continue
        value = fields[field]
        if field == "date":
            value = _as_day(value)
        if field == "links":
            # Only a replacement or a removal fixes them (issue #158); on a
            # new mirrored Draft they are the receiver's own to fill.
            unchanged = [dict(link) for link in value or ()] == links_of(draft)
        else:
            unchanged = value == getattr(draft, field)
        if not unchanged:
            raise DraftRuleError(
                "A Draft that mirrors a Transaction keeps its amount, date and "
                "Contact Wallet: only the Wallet of your own can be chosen",
                code="draft.fixed_by_mirror",
            )


def _refuse_bundle_line(draft: DraftTransaction) -> None:
    """A line of a Shared Expense the Assistant wrote (issue #161) is
    Approved and Discarded with its bundle, never alone."""
    if bundle_keys.is_shared_expense(draft.bundle_key):
        raise DraftRuleError(
            "This Draft is part of a Shared Expense: Approve or Discard it whole",
            code="draft.in_bundle",
        )


def _check_references(session: Session, account_id: int, fields: dict[str, Any]) -> None:
    """Every id the write carries must be the Account's own row, or
    `NotOwned` (ADR-0003: foreign and missing are indistinguishable) —
    every listed Recurring definition too, each of its own kind (issue
    #167). Whether it can be linked is judged at Approve time."""
    for field, model in _REFERENCES.items():
        value = fields.get(field)
        if value is not None:
            owned_or_raise(session, model, account_id, value)
    for link in fields.get("links") or ():
        recurring_service.owned(
            session, _KINDS[link["kind"]], account_id, link["definition_id"]
        )


def _as_day(value: str | None) -> DateObj | None:
    return DateObj.fromisoformat(value) if value is not None else None


def list_drafts(session: Session, account_id: int) -> list[DraftTransaction]:
    """The Account's Drafts, oldest first — the order they were dictated,
    which is the order the pinned block shows them in."""
    return list(
        session.scalars(
            select(DraftTransaction)
            .where(DraftTransaction.account_id == account_id)
            .order_by(DraftTransaction.id.asc())
        ).all()
    )


def create_draft(
    session: Session,
    account_id: int,
    *,
    type: str | None = None,
    amount: Decimal | None = None,
    date: str | None = None,
    wallet_id: int | None = None,
    source_wallet_id: int | None = None,
    destination_wallet_id: int | None = None,
    category_id: int | None = None,
    links: Iterable[DraftLink] | None = None,
    description: str | None = None,
) -> DraftTransaction:
    """Store a Draft with any subset of a Transaction's fields (ADR-0036).
    `date` is a Europe/Rome calendar day (`YYYY-MM-DD`) or none; `links`
    is the ordered list of Recurring definitions it is meant to pay
    (`DraftLink`), the same one allowed more than once."""
    links = list(links or ())
    references: dict[str, Any] = {
        "wallet_id": wallet_id,
        "source_wallet_id": source_wallet_id,
        "destination_wallet_id": destination_wallet_id,
        "category_id": category_id,
    }
    _check_references(session, account_id, {**references, "links": links})
    draft = DraftTransaction(
        account_id=account_id,
        type=type,
        amount=amount,
        date=_as_day(date),
        description=description,
        links=_link_rows(links),
        **references,
    )
    session.add(draft)
    session.commit()
    session.refresh(draft)
    return draft


def update_draft(
    session: Session,
    account_id: int,
    draft: DraftTransaction,
    *,
    changes: dict[str, Any],
) -> DraftTransaction:
    """Apply `changes` — the fields present in the PATCH, each applied even
    when null (clearing it), absent ones untouched — after checking that
    every new reference is the Account's own (ADR-0003). `links`, when
    present, is the whole list the Draft ends with (none or empty clears
    it). A mirrored Draft keeps what the other person's Transaction fixed:
    `DraftRuleError`."""
    if mirror_service.is_mirror(draft):
        _check_fixed_fields(session, draft, changes)
    _check_references(session, account_id, changes)
    for field, value in changes.items():
        if field not in DRAFT_FIELDS:
            continue
        if field == "links":
            # Entries are intentions, not pins: nothing is unique, so the
            # old rows and the new ones can go in one flush.
            draft.links[:] = _link_rows(value)
            continue
        setattr(draft, field, _as_day(value) if field == "date" else value)
    session.commit()
    session.refresh(draft)
    return draft


def delete_draft(session: Session, draft: DraftTransaction) -> None:
    """Discard (ADR-0036): remove the Draft without creating anything.
    Nothing it referred to changes, and there is no Undo — a Draft has no
    history and is cheaper to dictate again than to keep in the stack.
    Only what one's own Assistant wrote can be Discarded: a mirrored Draft
    is Approved or stays pending, so two ledgers never disagree by a
    refusal (ADR-0039) — `DraftRuleError`."""
    if mirror_service.is_mirror(draft):
        raise DraftRuleError(
            "A Draft that came from another person cannot be discarded: "
            "ask them to correct or delete what they entered",
            code="draft.no_discard",
        )
    _refuse_bundle_line(draft)
    session.delete(draft)
    session.commit()


# What a Draft must carry before the create rules can even start: the
# fields `TransactionCreate` requires. Missing, each is a rule error — the
# form's Field Error on the same field — never a server error (#125).
_REQUIRED_MESSAGES = {
    "type": "A type is required: expense, income, or transfer",
    "amount": "An amount is required",
    "date": "A date is required",
}


def _draft_as_create(draft: DraftTransaction) -> dict[str, Any]:
    """The Draft's fields — `DRAFT_FIELDS`, the date back on the wire as a
    Rome day — as `create_transaction` keyword arguments, or
    `TransactionRuleError` naming the first required field it lacks."""
    for field, message in _REQUIRED_MESSAGES.items():
        if getattr(draft, field) is None:
            raise TransactionRuleError(message, code=f"draft.{field}_required")
    assert draft.date is not None  # checked just above
    fields: dict[str, Any] = {
        field: draft.date.isoformat() if field == "date" else getattr(draft, field)
        for field in DRAFT_FIELDS
        if field != "links"
    }
    # Each listed definition asks for a new link (ADR-0041), resolved in
    # list order at Approve time. The Draft states the kind of each, so a
    # Recurring Cost on money coming in is refused by the kind rule rather
    # than looked up as a Recurring Income.
    fields["links"] = [
        LinkRequest(definition_id=link["definition_id"], kind=_KINDS[link["kind"]])
        for link in links_of(draft)
    ]
    return fields


def approve_draft(
    session: Session,
    account_id: int,
    draft: DraftTransaction,
    *,
    override: dict[str, Any] | None = None,
) -> Transaction:
    """Approve (ADR-0036, #125): create the Transaction and remove the Draft
    in one database transaction. `override`, when given, is the full
    create payload the form sent back after a rejected one-tap Approve
    (the edited fields, `TransactionCreate`'s keyword arguments); without
    it the Draft is judged as it stands. Either way the rules are the
    ledger's own `create_transaction` — Wallet and Category types, frozen
    Wallets, Recurring pins — so a typed Transaction and an approved Draft
    cannot drift; a rule it breaks raises `TransactionRuleError` (422) and
    a foreign reference raises `NotOwned` (403), and in both cases nothing
    is written and the Draft stays. The insert and the delete share one
    commit: a second Approve finds no Draft (403), and no Draft outlives
    its Transaction.

    A mirrored Draft (issue #156) goes through the same rules; the form
    may pick the Wallet of one's own but not change its type, amount, date
    or Contact Wallet (`DraftRuleError`), and the Transaction becomes the
    other half of the one it mirrors, never mirrored back. Approving what
    one's own Assistant wrote is one's own hand, like the form: on a linked
    Contact Wallet it is mirrored, and only then."""
    _refuse_bundle_line(draft)
    if mirror_service.is_change(draft):
        raise DraftRuleError(
            "A correction or a removal from another person is Approved as it "
            "stands, as a change to your own Transaction",
            code="draft.is_change",
        )
    mirrored = mirror_service.is_mirror(draft)
    if mirrored and override is not None:
        _check_fixed_fields(session, draft, override)
    fields = override if override is not None else _draft_as_create(draft)
    try:
        transaction = create_transaction(session, account_id, commit=False, **fields)
        if mirrored:
            mirror_service.approve(draft, transaction)
        else:
            mirror_service.propose(session, transaction)
        session.delete(draft)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(transaction)
    return transaction


def approve_change(
    session: Session, account_id: int, draft: DraftTransaction
) -> Transaction | None:
    """Approve a replacement or a removal another Account proposed for the
    Account's half of a mirrored pair (issue #158): the half is changed in
    place or removed, and the Draft goes, in one database transaction.
    Answers the changed Transaction, or None after a removal (or when the
    half is already gone). Any other Draft is Approved with `approve_draft`
    (`DraftRuleError`); a rule of the ledger the change breaks — a frozen
    Wallet — raises `TransactionRuleError` and the Draft stays."""
    if not mirror_service.is_change(draft):
        raise DraftRuleError(
            "Only a correction or a removal from another person is Approved "
            "as a change",
            code="draft.not_a_change",
        )
    try:
        changed = mirror_service.apply_change(session, account_id, draft)
        session.delete(draft)
        session.commit()
    except Exception:
        session.rollback()
        raise
    if changed is not None:
        session.refresh(changed)
    return changed
