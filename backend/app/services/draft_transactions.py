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
form's rule errors. Approve (#125) is one step in one database
transaction: the same `create_transaction` the ledger uses judges the
Draft (or the edited fields the form sends back), inserts the Transaction
and the Draft is deleted before the commit — so a Draft is never approved
twice and never left behind. A Draft counts toward nothing: it lives in
its own table and no derived read, Export, Backup, Restore or Duplicate
check ever selects from it.
"""

from datetime import date as DateObj
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    Category,
    DraftOrigin,
    DraftPurpose,
    DraftTransaction,
    GroupMember,
    RecurringCost,
    RecurringIncome,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import mirrors as mirror_service
from app.services import shared_expenses as shared_expense_service
from app.services.rules import RuleError
from app.services.scoping import NotOwned, owned_or_raise
from app.services.transactions import (
    TransactionRuleError,
    create_transaction,
    remove_transaction,
)

# The fields a Draft carries, in the wire's order; the Assistant tools and
# the endpoints write any subset of them.
DRAFT_FIELDS = (
    "type",
    "amount",
    "date",
    "wallet_id",
    "source_wallet_id",
    "destination_wallet_id",
    "category_id",
    "recurring_cost_id",
    "recurring_income_id",
    "description",
)

# Which referenced table each id field points at; the ownership check reads
# it so a Draft can never reference another Account's row (ADR-0003).
_REFERENCES: dict[str, Any] = {
    "wallet_id": Wallet,
    "source_wallet_id": Wallet,
    "destination_wallet_id": Wallet,
    "category_id": Category,
    "recurring_cost_id": RecurringCost,
    "recurring_income_id": RecurringIncome,
}


class DraftRuleError(RuleError):
    """A rule of Drafts that came from another person was broken (ADR-0039);
    the message says which."""


# What a Shared Expense fixes on the Drafts it produces (issue #141): the
# receiver completes them — a Category today — and never rewrites them. The
# author corrects the Shared Expense instead, and the Draft follows.
_FIXED_BY_A_SHARED_EXPENSE = (
    "type",
    "amount",
    "date",
    "wallet_id",
    "source_wallet_id",
    "destination_wallet_id",
)
_FIXED_MESSAGE = (
    "A Draft that came from a Shared Expense keeps its amount, date and "
    "Wallet: only its Category can be set"
)


def _is_foreign(draft: DraftTransaction) -> bool:
    """Whether another person's hand is behind the Draft (ADR-0039)."""
    return draft.origin != DraftOrigin.ASSISTANT.value


_MIRROR_FIXED_MESSAGE = (
    "A Draft that mirrors a Transaction keeps its amount, date and Contact "
    "Wallet: only the Wallet of your own can be chosen"
)


def _check_fixed_fields(
    session: Session,
    draft: DraftTransaction,
    fields: dict[str, Any],
    *,
    also: tuple[str, ...] = (),
) -> None:
    """Refuse a write that would change what the Shared Expense fixed. A
    field sent back with the value it already has is no change — the form
    sends every field. A mirrored Draft (issue #146) fixes less: the
    Wallet of one's own is the receiver's to pick, and the Description is
    theirs, since none travelled."""
    if mirror_service.is_mirror(draft):
        fixed: tuple[str, ...] = mirror_service.fixed_fields(session, draft)
        message, code = _MIRROR_FIXED_MESSAGE, "draft.fixed_by_mirror"
    else:
        fixed = (*_FIXED_BY_A_SHARED_EXPENSE, *also)
        message, code = _FIXED_MESSAGE, "draft.fixed_by_shared_expense"
    for field in fixed:
        if field not in fields:
            continue
        current = getattr(draft, field)
        value = fields[field]
        if field == "date":
            value = _as_day(value)
        if value != current:
            raise DraftRuleError(message, code=code)


def _check_references(session: Session, account_id: int, fields: dict[str, Any]) -> None:
    """Every id the write carries must be the Account's own row, or
    `NotOwned` (ADR-0003: foreign and missing are indistinguishable)."""
    for field, model in _REFERENCES.items():
        value = fields.get(field)
        if value is not None:
            owned_or_raise(session, model, account_id, value)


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
    recurring_cost_id: int | None = None,
    recurring_income_id: int | None = None,
    description: str | None = None,
) -> DraftTransaction:
    """Store a Draft with any subset of a Transaction's fields (ADR-0036).
    `date` is a Europe/Rome calendar day (`YYYY-MM-DD`) or none."""
    references: dict[str, Any] = {
        "wallet_id": wallet_id,
        "source_wallet_id": source_wallet_id,
        "destination_wallet_id": destination_wallet_id,
        "category_id": category_id,
        "recurring_cost_id": recurring_cost_id,
        "recurring_income_id": recurring_income_id,
    }
    _check_references(session, account_id, references)
    draft = DraftTransaction(
        account_id=account_id,
        type=type,
        amount=amount,
        date=_as_day(date),
        description=description,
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
    every new reference is the Account's own (ADR-0003). A Draft that came
    from a Shared Expense keeps what the Shared Expense fixed, Description
    included: `DraftRuleError` (issue #141)."""
    if _is_foreign(draft):
        _check_fixed_fields(session, draft, changes, also=("description",))
    _check_references(session, account_id, changes)
    for field, value in changes.items():
        if field not in DRAFT_FIELDS:
            continue
        setattr(draft, field, _as_day(value) if field == "date" else value)
    session.commit()
    session.refresh(draft)
    return draft


def delete_draft(session: Session, draft: DraftTransaction) -> None:
    """Discard (ADR-0036): remove the Draft without creating anything.
    Nothing it referred to changes, and there is no Undo — a Draft has no
    history and is cheaper to dictate again than to keep in the stack.
    Only what one's own Assistant wrote can be Discarded: a Draft that came
    from another person is Approved or stays pending, so two ledgers never
    disagree by a silent refusal (ADR-0039) — `DraftRuleError`."""
    if _is_foreign(draft):
        raise DraftRuleError(
            "A Draft that came from another person cannot be discarded: "
            "ask them to correct or delete what they entered",
            code="draft.no_discard",
        )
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
            raise TransactionRuleError(message)
    assert draft.date is not None  # checked just above
    return {
        field: draft.date.isoformat() if field == "date" else getattr(draft, field)
        for field in DRAFT_FIELDS
    }


_PAYING_WALLET_MISSING = "Choose the Wallet you paid with"
_PAYING_WALLET_IS_A_CONTACT = (
    "The paying Wallet must be one of your own, not a Contact Wallet"
)


def _needs_paying_wallet(draft: DraftTransaction) -> bool:
    """Whether the line is one of a payer's bundle (issue #142): their own
    Expense, or a Transfer to another Member's Contact Wallet — both leave
    a Wallet of the payer's own, chosen once for the bundle at Approve."""
    return (
        draft.type == TransactionType.TRANSFER.value
        or draft.contact_member_id is None
    )


def contact_unresolved(name: str | None) -> TransactionRuleError:
    """The refusal of an Approve that waits for the Account to say which of
    its Contact Wallets a person is: named when the person's name is
    known."""
    if name is None:
        return TransactionRuleError(
            "Open the Group and say which of your Contact Wallets that Member "
            "is, then Approve",
            code="draft.contact_unresolved_unnamed",
        )
    return TransactionRuleError(
        f"Open the Group and say which of your Contact Wallets {name} is, "
        "then Approve",
        code="draft.contact_unresolved",
        name=name,
    )


def _contact_wallet_or_raise(session: Session, draft: DraftTransaction) -> int:
    """The Contact Wallet a line of a bundle touches, or
    `TransactionRuleError` while the Account has not said which of its
    Contact Wallets that Member is."""
    wallet_id = (
        draft.destination_wallet_id
        if draft.type == TransactionType.TRANSFER.value
        else draft.wallet_id
    )
    if wallet_id is None:
        name = session.scalar(
            select(GroupMember.name).where(GroupMember.id == draft.contact_member_id)
        )
        raise contact_unresolved(name)
    return wallet_id


# The purposes whose Approve removes the Transactions the Account already
# has for the Shared Expense (issue #143).
_TAKES_BACK = (DraftPurpose.REPLACEMENT.value, DraftPurpose.REMOVAL.value)


def forget_changes_after_restore(session: Session, account_id: int) -> None:
    """Drop the replacements and removals proposed to an Account whose
    Transactions a Restore has just replaced, whatever they came from — a
    Shared Expense or a mirrored Transaction (issues #147, #150). The
    restored Transactions carry no tie to either (ADR-0039), so nothing is
    left for a replacement to replace or a removal to remove: Approved, a
    replacement would add its Transactions on top of the restored ones.
    And a Draft with no Discard would otherwise stay for ever. What is
    proposed as new stays: it never depended on what the ledger held. The
    caller commits."""
    session.execute(
        delete(DraftTransaction).where(
            DraftTransaction.account_id == account_id,
            DraftTransaction.purpose.in_(_TAKES_BACK),
        )
    )


def shared_expense_of_bundle(
    session: Session, account_id: int, bundle_key: str
) -> int | None:
    """The Shared Expense behind one of the Account's bundles, or None —
    read before the Approve, which leaves nothing to read it from when the
    bundle was a removal."""
    return session.scalar(
        select(DraftTransaction.shared_expense_id)
        .where(
            DraftTransaction.account_id == account_id,
            DraftTransaction.bundle_key == bundle_key,
        )
        .limit(1)
    )


def approve_bundle(
    session: Session,
    account_id: int,
    bundle_key: str,
    *,
    wallet_id: int | None = None,
    category_id: int | None = None,
) -> list[Transaction]:
    """Approve every Draft of one bundle — what one Shared Expense means
    for the Account — whole, in one database transaction (issue #142,
    ADR-0039). A replacement changes the Transactions the Account already
    has for that Shared Expense in place (`bring_in_line`): each keeps what
    the Account set on it — Geographic Location, Recurring link,
    Description, Category — a line with nothing to replace is added and a
    Transaction no line replaces is removed, all in the same transaction,
    so the old and the new never stand together and a refused line changes
    nothing; a removal only removes them and answers no Transaction
    (issue #143). `wallet_id` is the paying Wallet, chosen once: the Wallet of
    the payer's own Expense and the source of every Transfer; it must be
    one of the Account's own, not a Contact Wallet; a replacement sent
    without one keeps the Wallet the Account paid with before. `category_id`,
    chosen once too, goes on every Expense line (a Transfer carries none);
    left out, each line keeps the Category set on its Draft. Every line is
    judged by the ledger's own rules; if any is refused — paying Wallet not
    chosen, a frozen Wallet, a Member whose Contact Wallet the Account has
    not named — `TransactionRuleError`, nothing is written and every Draft
    stays. A bundle that is not the Account's, or already Approved, is
    `NotOwned`."""
    drafts = list(
        session.scalars(
            select(DraftTransaction)
            .where(
                DraftTransaction.account_id == account_id,
                DraftTransaction.bundle_key == bundle_key,
            )
            .order_by(DraftTransaction.id.asc())
        )
    )
    if not drafts:
        raise NotOwned()
    if mirror_service.is_mirror(drafts[0]):
        # A replacement or a removal of the Account's half of a mirrored
        # pair (issue #147): its own Transaction changes or goes.
        return mirror_service.approve_change(session, account_id, drafts)
    purpose = drafts[0].purpose
    shared_expense_id = drafts[0].shared_expense_id
    try:
        previous: list[Transaction] = []
        if purpose in _TAKES_BACK and shared_expense_id is not None:
            previous = shared_expense_service.transactions_from(
                session, account_id, shared_expense_id
            )
        if purpose == DraftPurpose.REMOVAL.value:
            # Its Drafts only say what is removed: nothing is created.
            for transaction in previous:
                remove_transaction(session, transaction)
            for draft in drafts:
                session.delete(draft)
            session.commit()
            return []
        paying: Wallet | None = None
        if any(_needs_paying_wallet(draft) for draft in drafts):
            if wallet_id is None:
                # What the Account paid with before is its own choice, and
                # stays (issue #143).
                wallet_id = shared_expense_service.paying_wallet_of(session, previous)
            if wallet_id is None:
                raise TransactionRuleError(
                    _PAYING_WALLET_MISSING, code="paying_wallet.missing"
                )
            paying = owned_or_raise(session, Wallet, account_id, wallet_id)
            if paying.type == WalletType.CONTACT.value:
                raise TransactionRuleError(
                    _PAYING_WALLET_IS_A_CONTACT, code="paying_wallet.contact"
                )
        lines = []
        for draft in drafts:
            fields = _draft_as_create(draft)
            if draft.type == TransactionType.TRANSFER.value:
                assert paying is not None
                fields["source_wallet_id"] = paying.id
                fields["destination_wallet_id"] = _contact_wallet_or_raise(
                    session, draft
                )
            else:
                if draft.contact_member_id is not None:
                    fields["wallet_id"] = _contact_wallet_or_raise(session, draft)
                else:
                    assert paying is not None
                    fields["wallet_id"] = paying.id
                if category_id is not None:
                    fields["category_id"] = category_id
            lines.append(
                shared_expense_service.LedgerLine(
                    type=fields["type"],
                    amount=fields["amount"],
                    day=fields["date"],
                    wallet_id=fields["wallet_id"],
                    source_wallet_id=fields["source_wallet_id"],
                    destination_wallet_id=fields["destination_wallet_id"],
                    category_id=fields["category_id"],
                    description=fields["description"],
                )
            )
            session.delete(draft)
        assert shared_expense_id is not None  # only a Shared Expense has bundles
        transactions = shared_expense_service.bring_in_line(
            session, account_id, shared_expense_id, previous, lines
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    for transaction in transactions:
        session.refresh(transaction)
    return transactions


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

    A Draft that came from a Shared Expense (issue #141) goes through the
    same rules; the form may complete it but not change its type, amount,
    date or Wallet (`DraftRuleError`), and the Transaction remembers the
    Shared Expense. While the Account has not said which Contact Wallet
    the paying Member is, the Draft has no Wallet and cannot be Approved.
    A line of a payer's bundle is never Approved alone (issue #142): the
    bundle is Approved whole, through `approve_bundle`."""
    mirrored = mirror_service.is_mirror(draft)
    if _is_foreign(draft):
        if draft.purpose in _TAKES_BACK:
            # Approved alone it would add to what it is meant to replace,
            # or create what it is meant to remove (issue #143; the same
            # for a mirrored pair, issue #147).
            raise DraftRuleError(
                "A correction or a removal is Approved as a whole, from its card",
                code="draft.approved_whole",
            )
        if draft.shared_expense_id is not None and _needs_paying_wallet(draft):
            raise DraftRuleError(
                "A bundle is Approved whole: choose the Wallet you paid with "
                "and Approve it in one go",
                code="draft.approved_whole",
            )
        if override is not None:
            _check_fixed_fields(session, draft, override)
        if mirrored:
            # The receiver has not said yet which of its Contact Wallets
            # the person who recorded the Transaction is (issue #146).
            if getattr(draft, mirror_service.contact_slot(session, draft)) is None:
                raise contact_unresolved(mirror_service.origin_name(session, draft))
        elif draft.shared_expense_id is not None:
            _contact_wallet_or_raise(session, draft)
    fields = dict(override) if override is not None else _draft_as_create(draft)
    fields["shared_expense_id"] = draft.shared_expense_id
    try:
        transaction = create_transaction(session, account_id, commit=False, **fields)
        if mirrored:
            # The other half of the Transaction it mirrors, never mirrored
            # back (ADR-0039).
            mirror_service.approve(session, draft, transaction)
        elif not _is_foreign(draft):
            # Approving what one's own Assistant wrote is one's own hand,
            # like the form: on a claimed Member's Contact Wallet it is
            # mirrored (issue #146).
            mirror_service.propose(session, transaction)
        session.delete(draft)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(transaction)
    return transaction
