"""Draft Shared Expense rules (issue #149, ADR-0036/0039). Called by the
HTTP layer and by the Assistant's tools; never from tests.

A Draft Shared Expense is a Shared Expense the Account's Assistant wrote
and nobody else has seen: the fields of one, any of which may be missing,
plus the author's own side (the Wallet they paid with, the Category of
their own Share). It is the author's own data — no Group read selects from
its table, and no write here signals anyone.

Like a Draft Transaction, the only rules its own writes enforce are about
whose rows it points at: a Group the Account claims a Member in, Members of
that Group, a Wallet and a Category of the Account (ADR-0003, ADR-0037).
Everything else — the Shares summing to the amount, the paying Wallet, the
Contact Wallets — is judged at Approve by the one function the Shared
Expense form calls, `shared_expenses.create_shared_expense`, own-hand rule
included: the Draft is deleted and the Shared Expense written in one
database transaction, or nothing is.

Who it was for is the Draft's Share rows: none is the default, everyone in
the Group equally — read at Approve, so a Member added in between is in.
"""

from dataclasses import dataclass
from datetime import date as DateObj
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    Category,
    DraftShare,
    DraftSharedExpense,
    Group,
    GroupMember,
    Wallet,
)
from app.services import groups as group_service
from app.services import shared_expenses as shared_expense_service
from app.services.rules import RuleError
from app.services.scoping import owned_or_raise

# The scalar fields a Draft Shared Expense carries, in the wire's order.
# Who it was for travels beside them as `member_ids` or `shares`.
DRAFT_FIELDS = (
    "group_id",
    "date",
    "amount",
    "description",
    "payer_member_id",
    "wallet_id",
    "category_id",
)


class DraftSharedExpenseRuleError(RuleError):
    """A Draft Shared Expense cannot be written or Approved as it stands;
    the message says what is missing."""


@dataclass(frozen=True)
class DraftSharedExpenseView:
    """A Draft Shared Expense as its author reads it. `group` is None when
    the Draft names none, or one the author is no longer in — then the
    payer and the Members mean nothing either. `shares` are the Members it
    was for in Member order, each with its typed Share or None; empty is
    everyone, equally."""

    draft: DraftSharedExpense
    group: Group | None
    payer: GroupMember | None
    shares: list[tuple[GroupMember, Decimal | None]]

    @property
    def typed(self) -> bool:
        return bool(self.shares) and all(
            amount is not None for _, amount in self.shares
        )


def _members(session: Session, group: Group) -> dict[int, GroupMember]:
    """The Group's Members by id, in Member order."""
    return {
        member.id: member
        for member in session.scalars(
            select(GroupMember)
            .where(GroupMember.group_id == group.id)
            .order_by(GroupMember.position)
        )
    }


def view_of(
    session: Session, account_id: int, draft: DraftSharedExpense
) -> DraftSharedExpenseView:
    group = None
    if draft.group_id is not None:
        try:
            group = group_service.claimed_group_or_raise(
                session, account_id, draft.group_id
            )
        except group_service.NotInGroup:
            group = None
    if group is None:
        return DraftSharedExpenseView(draft=draft, group=None, payer=None, shares=[])
    members = _members(session, group)
    typed = dict(
        session.execute(
            select(DraftShare.member_id, DraftShare.amount).where(
                DraftShare.draft_shared_expense_id == draft.id
            )
        )
        .tuples()
        .all()
    )
    return DraftSharedExpenseView(
        draft=draft,
        group=group,
        payer=members.get(draft.payer_member_id)
        if draft.payer_member_id is not None
        else None,
        shares=[
            (member, typed[member.id])
            for member in members.values()
            if member.id in typed
        ],
    )


def list_drafts(session: Session, account_id: int) -> list[DraftSharedExpenseView]:
    """The Account's Draft Shared Expenses, oldest first: the order they
    were dictated in."""
    drafts = session.scalars(
        select(DraftSharedExpense)
        .where(DraftSharedExpense.account_id == account_id)
        .order_by(DraftSharedExpense.id.asc())
    ).all()
    return [view_of(session, account_id, draft) for draft in drafts]


def _apply(
    session: Session,
    account_id: int,
    draft: DraftSharedExpense,
    changes: dict[str, Any],
) -> None:
    """Write `changes` on the Draft and check whose rows it now points at.
    A field present is applied even when null; absent is untouched. Who it
    was for: `shares` (Member id to Share) replaces it with typed Shares,
    `member_ids` with an equal split among them — none or null being
    everyone. A new Group drops the payer and the Members of the old one
    unless the same write names new ones. The caller commits."""
    group_changed = (
        "group_id" in changes and changes["group_id"] != draft.group_id
    )
    for field in DRAFT_FIELDS:
        if field not in changes:
            continue
        value = changes[field]
        if field == "date" and value is not None:
            value = DateObj.fromisoformat(value)
        setattr(draft, field, value)
    if group_changed and "payer_member_id" not in changes:
        draft.payer_member_id = None

    typed: dict[int, Decimal | None] | None = None
    if changes.get("shares") is not None:
        typed = dict(changes["shares"])
    elif "member_ids" in changes:
        typed = {member_id: None for member_id in changes["member_ids"] or ()}
    elif group_changed:
        typed = {}
    if typed is not None:
        session.execute(
            delete(DraftShare).where(DraftShare.draft_shared_expense_id == draft.id)
        )
        session.add_all(
            DraftShare(
                draft_shared_expense_id=draft.id, member_id=member_id, amount=amount
            )
            for member_id, amount in typed.items()
        )

    named = set(typed or ())
    if draft.payer_member_id is not None:
        named.add(draft.payer_member_id)
    if draft.group_id is None:
        if named:
            raise DraftSharedExpenseRuleError("Say the Group before its Members")
    else:
        group = group_service.claimed_group_or_raise(
            session, account_id, draft.group_id
        )
        if not named <= set(_members(session, group)):
            raise group_service.NotInGroup()
    if draft.wallet_id is not None:
        owned_or_raise(session, Wallet, account_id, draft.wallet_id)
    if draft.category_id is not None:
        owned_or_raise(session, Category, account_id, draft.category_id)


def create_draft(
    session: Session, account_id: int, *, fields: dict[str, Any]
) -> DraftSharedExpense:
    """Store a Draft Shared Expense with any subset of its fields. A Group
    the Account is not in, or a Member of another Group, is `NotInGroup`; a
    foreign Wallet or Category `scoping.NotOwned`. Nothing is written
    then."""
    draft = DraftSharedExpense(account_id=account_id)
    try:
        session.add(draft)
        session.flush()
        _apply(session, account_id, draft, fields)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(draft)
    return draft


def update_draft(
    session: Session,
    account_id: int,
    draft: DraftSharedExpense,
    *,
    changes: dict[str, Any],
) -> DraftSharedExpense:
    """Correct a Draft Shared Expense: the fields present in `changes`,
    under the same checks as a create."""
    try:
        _apply(session, account_id, draft, changes)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(draft)
    return draft


def delete_draft(session: Session, draft: DraftSharedExpense) -> None:
    """Discard: the Draft is removed and nobody else ever knew of it."""
    session.delete(draft)
    session.commit()


def _as_it_stands(
    session: Session, account_id: int, draft: DraftSharedExpense
) -> tuple[Group, dict[str, Any]]:
    """The Draft as the arguments of `create_shared_expense`, or a
    `DraftSharedExpenseRuleError` naming the first thing still missing —
    which is what opens the form pre-filled."""
    view = view_of(session, account_id, draft)
    if view.group is None:
        raise DraftSharedExpenseRuleError(
            "Choose the Group", code="draft_shared_expense.no_group"
        )
    if draft.amount is None:
        raise DraftSharedExpenseRuleError(
            "Enter the amount", code="draft_shared_expense.no_amount"
        )
    if draft.date is None:
        raise DraftSharedExpenseRuleError(
            "Enter the date", code="draft_shared_expense.no_date"
        )
    if draft.description is None or draft.description.strip() == "":
        raise DraftSharedExpenseRuleError(
            "Describe what was paid", code="draft_shared_expense.no_description"
        )
    if view.payer is None:
        raise DraftSharedExpenseRuleError(
            "Choose who paid", code="draft_shared_expense.no_payer"
        )
    fields: dict[str, Any] = {
        "date": draft.date.isoformat(),
        "amount": draft.amount,
        "description": draft.description,
        "payer_member_id": view.payer.id,
        "wallet_id": draft.wallet_id,
        "category_id": draft.category_id,
    }
    if view.typed:
        fields["typed_shares"] = {
            member.id: amount for member, amount in view.shares
        }
    elif view.shares:
        fields["member_ids"] = [member.id for member, _ in view.shares]
    else:
        # Unless told otherwise: everyone in the Group, as it is now.
        fields["member_ids"] = list(_members(session, view.group))
    return view.group, fields


def approve_draft(
    session: Session,
    account_id: int,
    draft: DraftSharedExpense,
    *,
    override: tuple[int, dict[str, Any]] | None = None,
) -> Group:
    """Approve (ADR-0039): the Draft enters its Group as a Shared Expense
    through `create_shared_expense` — the rules of the form, the author's
    own Transactions when the author paid, a Draft for every other Account
    it concerns — and is removed, in one database transaction. `override`
    is what the form sends back after a refused one-tap Approve: the Group
    and the arguments of `create_shared_expense`, used in place of the
    Draft's fields. Whatever is missing or refused raises and writes
    nothing: `DraftSharedExpenseRuleError`, the Shared Expense's and the
    ledger's rule errors, `NotInGroup`, `scoping.NotOwned`. Answers the
    Group it entered."""
    if override is None:
        group, fields = _as_it_stands(session, account_id, draft)
    else:
        group_id, fields = override
        group = group_service.claimed_group_or_raise(session, account_id, group_id)
    # Deleted first, in the transaction `create_shared_expense` commits or
    # rolls back whole: the Draft is never Approved twice, never left
    # behind, and comes back untouched when the Shared Expense is refused.
    session.delete(draft)
    try:
        session.flush()
        shared_expense_service.create_shared_expense(
            session, account_id, group, **fields
        )
    except Exception:
        session.rollback()
        raise
    return group
