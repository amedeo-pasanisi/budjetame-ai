"""Shared Expense rules (issues #141, #142, ADR-0039). Called by the HTTP
layer; never from tests.

A Shared Expense is shared data: who paid, how much, and each Member's
Share. It never writes into a ledger by itself. Writing one brings the side
of every Account in the Group in line, in one database transaction:

- `bundle_for` says which Transactions a Shared Expense means for one
  Member's own ledger — the payer's: an Expense for their own Share plus a
  Transfer to each other Member's Contact Wallet; anyone else's: one
  Expense on the payer's Contact Wallet;
- `_sync_side` turns that into rows for one Account: Transactions at once
  when it is that Account's own hand (the author who paid picks the Wallet
  and Category in the form), Draft Transactions otherwise — nothing
  another Account does ever creates a Transaction (ADR-0039). Entered on
  behalf of another Member, that goes for the author too: nobody's ledger
  is written on Save, and the paying Account gets its bundle as Drafts
  it Approves whole (`draft_transactions.approve_bundle`, issue #142).

Money is split in integer cents and stored in the ledger's own
representation; Shares always sum to the amount.
"""

import enum
from dataclasses import dataclass
from datetime import date as DateObj
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    DraftOrigin,
    DraftPurpose,
    DraftTransaction,
    Group,
    GroupMember,
    MemberLink,
    Share,
    SharedExpense,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import groups as group_service
from app.services import scoping
from app.services.transactions import create_transaction

_CENT = Decimal("0.01")


class SharedExpenseRuleError(Exception):
    """A Shared Expense rule was broken; the message says which."""


class SideState(str, enum.Enum):
    """Where one Member's side of a Shared Expense stands (issue #144): the
    one word an Account learns about another Account's ledger (ADR-0037)."""

    PENDING = "pending"
    APPROVED = "approved"
    NOT_CONCERNED = "not_concerned"
    UNCLAIMED = "unclaimed"


@dataclass(frozen=True)
class BundleLine:
    """One Transaction a Shared Expense means for a Member's ledger.
    `contact_member_id` is the Member whose Contact Wallet the line touches:
    the Wallet of an Expense someone else paid, the destination of a
    Transfer. None is an Expense on a Wallet of one's own."""

    type: TransactionType
    amount: Decimal
    contact_member_id: int | None


@dataclass(frozen=True)
class SharedExpenseView:
    """A Shared Expense with its Shares in Member order."""

    shared_expense: SharedExpense
    shares: list[Share]


@dataclass(frozen=True)
class TallyRow:
    """One pair's Group Tally: above zero when `member_id` paid more for
    `other_member_id`'s Shares than the reverse."""

    member_id: int
    other_member_id: int
    amount: Decimal


@dataclass(frozen=True)
class DraftProvenance:
    """What a Draft that came from a Shared Expense says about where it
    came from: the Group, the Member who entered it — a name, never an
    Account (ADR-0037) — and the name of the Member whose Contact Wallet
    the line touches, None for the payer's own Expense (issue #142)."""

    group_id: int
    group_name: str
    entered_by: str | None
    contact_name: str | None = None


def bundle_key(shared_expense_id: int) -> str:
    """The key the Drafts of one Shared Expense share for one Account."""
    return f"shared-expense:{shared_expense_id}"


def split_equally(amount: Decimal, member_ids: list[int]) -> dict[int, Decimal]:
    """An equal split: each Share floored to the cent, the leftover cents
    one each in the order given — which must be the Group's Member order,
    so every device and every correction lands them on the same people."""
    cents = int(amount / _CENT)
    base, rest = divmod(cents, len(member_ids))
    return {
        member_id: (base + (1 if index < rest else 0)) * _CENT
        for index, member_id in enumerate(member_ids)
    }


def bundle_for(
    shared_expense: SharedExpense, shares: dict[int, Decimal], member_id: int
) -> list[BundleLine]:
    """The Transactions one Shared Expense means for one Member's own
    ledger (ADR-0039). `shares` is in Member order. A deleted Shared
    Expense means none; so does one that Member neither paid nor has a
    Share in."""
    if shared_expense.deleted_at is not None:
        return []
    own = shares.get(member_id)
    if shared_expense.payer_member_id == member_id:
        lines = []
        if own:
            lines.append(BundleLine(TransactionType.EXPENSE, own, None))
        lines.extend(
            BundleLine(TransactionType.TRANSFER, share, other)
            for other, share in shares.items()
            if other != member_id
        )
        return lines
    if not own:
        return []
    return [BundleLine(TransactionType.EXPENSE, own, shared_expense.payer_member_id)]


def _contact_wallets(session: Session, account_id: int, group: Group) -> dict[int, int]:
    """For one Account, the Contact Wallet that stands for each Member of
    the Group it has said so for (ADR-0038). A link with no Wallet — the
    question a Restore left open (issue #150) — is no Wallet yet."""
    rows = session.execute(
        select(MemberLink.member_id, MemberLink.wallet_id)
        .join(GroupMember, GroupMember.id == MemberLink.member_id)
        .where(
            MemberLink.account_id == account_id,
            MemberLink.wallet_id.is_not(None),
            GroupMember.group_id == group.id,
        )
    ).all()
    return {
        member_id: wallet_id for member_id, wallet_id in rows if wallet_id is not None
    }


def _sync_side(
    session: Session,
    group: Group,
    shared_expense: SharedExpense,
    shares: dict[int, Decimal],
    member: GroupMember,
    members: dict[int, GroupMember],
    *,
    actor_account_id: int | None,
    wallet_id: int | None = None,
    category_id: int | None = None,
) -> None:
    """Bring one claiming Account's side of a Shared Expense in line
    (ADR-0039). Its pending Drafts for it are dropped first. When the write
    is that Account's own hand and it paid, its Transactions are written at
    once on `wallet_id` with `category_id`; otherwise the Account is only
    ever proposed a bundle of Drafts — new when it has no Transactions for
    the Shared Expense yet. `actor_account_id` is None when nobody's hand
    is behind the write (a late claim). The caller holds the Group lock
    and commits."""
    account_id = member.account_id
    assert account_id is not None  # only claimed Members have a side
    want = bundle_for(shared_expense, shares, member.id)
    has = (
        session.scalar(
            select(Transaction.id)
            .where(
                Transaction.account_id == account_id,
                Transaction.shared_expense_id == shared_expense.id,
            )
            .limit(1)
        )
        is not None
    )
    session.execute(
        delete(DraftTransaction).where(
            DraftTransaction.account_id == account_id,
            DraftTransaction.shared_expense_id == shared_expense.id,
        )
    )
    contacts = _contact_wallets(session, account_id, group)
    day = shared_expense.date.isoformat()
    if account_id == actor_account_id and shared_expense.payer_member_id == member.id:
        if wallet_id is None:
            raise SharedExpenseRuleError("Choose the Wallet you paid with")
        paying = scoping.owned_or_raise(session, Wallet, account_id, wallet_id)
        if paying.type == WalletType.CONTACT.value:
            raise SharedExpenseRuleError(
                "The paying Wallet must be one of your own, not a Contact Wallet"
            )
        for line in want:
            if line.contact_member_id is None:
                create_transaction(
                    session,
                    account_id,
                    type=line.type.value,
                    amount=line.amount,
                    date=day,
                    wallet_id=paying.id,
                    category_id=category_id,
                    description=shared_expense.description,
                    shared_expense_id=shared_expense.id,
                    commit=False,
                )
                continue
            contact_wallet_id = contacts.get(line.contact_member_id)
            if contact_wallet_id is None:
                raise SharedExpenseRuleError(
                    f"Say which of your Contact Wallets "
                    f"{members[line.contact_member_id].name} is before splitting "
                    "with them"
                )
            create_transaction(
                session,
                account_id,
                type=line.type.value,
                amount=line.amount,
                date=day,
                source_wallet_id=paying.id,
                destination_wallet_id=contact_wallet_id,
                description=shared_expense.description,
                shared_expense_id=shared_expense.id,
                commit=False,
            )
        return
    if not want and not has:
        return
    purpose = (
        DraftPurpose.NEW
        if not has
        else DraftPurpose.REPLACEMENT
        if want
        else DraftPurpose.REMOVAL
    )
    for line in want:
        # The payer's own Wallet is theirs to choose, once for the whole
        # bundle, at Approve (issue #142): it stays empty here. A Contact
        # Wallet the Account has not named yet (an unresolved Member) is
        # left missing too: `group_service` fills it in when the Account
        # answers. Another Account's write never creates a Wallet.
        contact_wallet_id = (
            contacts.get(line.contact_member_id)
            if line.contact_member_id is not None
            else None
        )
        is_transfer = line.type is TransactionType.TRANSFER
        session.add(
            DraftTransaction(
                account_id=account_id,
                type=line.type.value,
                amount=line.amount,
                date=shared_expense.date,
                wallet_id=None if is_transfer else contact_wallet_id,
                destination_wallet_id=contact_wallet_id if is_transfer else None,
                description=shared_expense.description,
                contact_member_id=line.contact_member_id,
                origin=DraftOrigin.SHARED_EXPENSE.value,
                shared_expense_id=shared_expense.id,
                bundle_key=bundle_key(shared_expense.id),
                purpose=purpose.value,
            )
        )


def create_shared_expense(
    session: Session,
    account_id: int,
    group: Group,
    *,
    date: str,
    amount: Decimal,
    description: str,
    payer_member_id: int,
    member_ids: list[int] | None = None,
    typed_shares: dict[int, Decimal] | None = None,
    wallet_id: int | None = None,
    category_id: int | None = None,
) -> SharedExpense:
    """Enter a Shared Expense any Member paid (issues #141, #142), split
    equally among `member_ids` or as `typed_shares` (Member id to Share),
    which must sum exactly to the amount — the payer in or out either way.
    In one database transaction: the Shared Expense, its Shares, and every
    claiming Account's side. When the author paid, their own Transactions
    are written on `wallet_id` with `category_id`; entered on someone's
    behalf, nothing is written to any ledger and the author too gets a
    Draft (`wallet_id` and `category_id` are then not used). A Member of
    another Group is `NotInGroup`; a foreign Wallet or Category
    `scoping.NotOwned`; a rule of the ledger the author's Transactions
    break `TransactionRuleError`. On any of them nothing is written."""
    try:
        group_service.lock_group(session, group)
        members = {
            member.id: member
            for member in session.scalars(
                select(GroupMember)
                .where(GroupMember.group_id == group.id)
                .order_by(GroupMember.position)
            )
        }
        chosen = set(typed_shares if typed_shares is not None else member_ids or ())
        for member_id in (payer_member_id, *chosen):
            if member_id not in members:
                raise group_service.NotInGroup()
        author = next(m for m in members.values() if m.account_id == account_id)
        if not chosen:
            raise SharedExpenseRuleError("Choose at least one Member it was for")
        in_order = [member_id for member_id in members if member_id in chosen]
        if typed_shares is not None:
            if sum(typed_shares.values()) != amount:
                raise SharedExpenseRuleError("The Shares must sum to the amount")
            shares = {member_id: typed_shares[member_id] for member_id in in_order}
        else:
            shares = split_equally(amount, in_order)
        if any(share <= 0 for share in shares.values()):
            raise SharedExpenseRuleError(
                "The amount is too small to give every Member a Share"
            )
        shared_expense = SharedExpense(
            group_id=group.id,
            date=DateObj.fromisoformat(date),
            amount=amount,
            description=description,
            payer_member_id=payer_member_id,
            entered_by_member_id=author.id,
            changed_by_member_id=author.id,
        )
        session.add(shared_expense)
        session.flush()
        for member_id, share in shares.items():
            session.add(
                Share(
                    shared_expense_id=shared_expense.id,
                    member_id=member_id,
                    amount=share,
                )
            )
        for member in members.values():
            if member.account_id is None:
                continue
            _sync_side(
                session,
                group,
                shared_expense,
                shares,
                member,
                members,
                actor_account_id=account_id,
                wallet_id=wallet_id,
                category_id=category_id,
            )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return shared_expense


def propose_history(session: Session, group: Group, member: GroupMember) -> None:
    """A late claim (issue #145, ADR-0039): the Account that has just
    claimed `member` is proposed one new bundle for every Shared Expense of
    the Group that already concerns the Member, exactly as if each had been
    entered with the Member claimed — nobody's hand is behind it, so
    nothing is ever written to its ledger. A Shared Expense the Account
    already has Transactions for (it Approved, left and came back) is
    skipped: its side is there, and only a correction or a deletion
    proposes a change to it. The caller holds the Group lock and commits."""
    account_id = member.account_id
    assert account_id is not None  # a claim was just made
    members = {
        row.id: row
        for row in session.scalars(
            select(GroupMember)
            .where(GroupMember.group_id == group.id)
            .order_by(GroupMember.position)
        )
    }
    already = set(
        session.scalars(
            select(Transaction.shared_expense_id).where(
                Transaction.account_id == account_id,
                Transaction.shared_expense_id.is_not(None),
            )
        )
    )
    # Oldest first, so the bundles are listed in the order they were entered.
    for view in reversed(shared_expenses_of(session, group)):
        if view.shared_expense.id in already:
            continue
        _sync_side(
            session,
            group,
            view.shared_expense,
            {share.member_id: share.amount for share in view.shares},
            member,
            members,
            actor_account_id=None,
        )


def shared_expenses_of(session: Session, group: Group) -> list[SharedExpenseView]:
    """The Group's Shared Expenses, newest day first, each with its Shares
    in Member order. Deleted ones are not listed."""
    shared_expenses = list(
        session.scalars(
            select(SharedExpense)
            .where(
                SharedExpense.group_id == group.id, SharedExpense.deleted_at.is_(None)
            )
            .order_by(SharedExpense.date.desc(), SharedExpense.id.desc())
        )
    )
    shares: dict[int, list[Share]] = {}
    for share in session.scalars(
        select(Share)
        .join(GroupMember, GroupMember.id == Share.member_id)
        .where(Share.shared_expense_id.in_([row.id for row in shared_expenses]))
        .order_by(GroupMember.position)
    ):
        shares.setdefault(share.shared_expense_id, []).append(share)
    return [
        SharedExpenseView(shared_expense=row, shares=shares.get(row.id, []))
        for row in shared_expenses
    ]


def _members_in_order(session: Session, group: Group) -> list[GroupMember]:
    return list(
        session.scalars(
            select(GroupMember)
            .where(GroupMember.group_id == group.id)
            .order_by(GroupMember.position)
        )
    )


def group_tally(
    session: Session, group: Group, views: list[SharedExpenseView]
) -> list[TallyRow]:
    """The Group Tally (issue #144, ADR-0038): for every pair of Members,
    the earlier in Member order first, what the first paid for the second's
    Shares minus what the second paid for the first's, over `views` — the
    Group's Shared Expenses that are not deleted. Derived on every read and
    never stored. It holds for any payer and any Shares, and for Members
    nobody claimed. It is what the Group generated between the two, not
    what is outstanding: a repayment is a Transfer in a ledger, enters no
    Group, and so never moves it."""
    paid: dict[tuple[int, int], Decimal] = {}
    for view in views:
        payer = view.shared_expense.payer_member_id
        for share in view.shares:
            if share.member_id != payer:
                key = (payer, share.member_id)
                paid[key] = paid.get(key, Decimal("0.00")) + share.amount
    members = _members_in_order(session, group)
    nothing = Decimal("0.00")
    return [
        TallyRow(
            member_id=first.id,
            other_member_id=second.id,
            amount=paid.get((first.id, second.id), nothing)
            - paid.get((second.id, first.id), nothing),
        )
        for index, first in enumerate(members)
        for second in members[index + 1 :]
    ]


def side_states(
    session: Session, group: Group, views: list[SharedExpenseView]
) -> dict[int, dict[int, SideState]]:
    """For each Shared Expense (by id), every Member's side in the Group's
    Member order (issue #144). Derived on every read, never stored: a
    Member nobody claimed is not on the app; an Account with a Draft for
    the Shared Expense is pending — also when it Approved an earlier
    version and a correction waits — and so is one it concerns that has
    neither Draft nor Transactions yet; an Account whose Transactions for
    it stand with nothing waiting has Approved; anyone else is not
    concerned. That word is all another Account's ledger gives away
    (ADR-0037)."""
    members = _members_in_order(session, group)
    ids = [view.shared_expense.id for view in views]
    claimers = [m.account_id for m in members if m.account_id is not None]

    def _sides_with(model: type[DraftTransaction] | type[Transaction]) -> set[tuple[int, int]]:
        """The (Account, Shared Expense) pairs with a row of `model`."""
        if not ids or not claimers:
            return set()
        rows = session.execute(
            select(model.account_id, model.shared_expense_id)
            .where(
                model.shared_expense_id.in_(ids),
                model.account_id.in_(claimers),
            )
            .distinct()
        ).all()
        return {(account_id, shared_expense_id) for account_id, shared_expense_id in rows}

    waiting = _sides_with(DraftTransaction)
    written = _sides_with(Transaction)
    states: dict[int, dict[int, SideState]] = {}
    for view in views:
        shared_expense = view.shared_expense
        concerned = {share.member_id for share in view.shares}
        concerned.add(shared_expense.payer_member_id)
        sides: dict[int, SideState] = {}
        for member in members:
            if member.account_id is None:
                state = SideState.UNCLAIMED
            elif (member.account_id, shared_expense.id) in waiting:
                state = SideState.PENDING
            elif (member.account_id, shared_expense.id) in written:
                state = SideState.APPROVED
            elif member.id in concerned:
                state = SideState.PENDING
            else:
                state = SideState.NOT_CONCERNED
            sides[member.id] = state
        states[shared_expense.id] = sides
    return states


def draft_provenance(
    session: Session, drafts: list[DraftTransaction]
) -> dict[int, DraftProvenance]:
    """For each Draft that came from a Shared Expense (by Draft id): the
    Group it belongs to and the name of the Member who entered it — whom to
    talk to, since such a Draft has no Discard (ADR-0039)."""
    by_expense: dict[int, list[DraftTransaction]] = {}
    for draft in drafts:
        if draft.shared_expense_id is not None:
            by_expense.setdefault(draft.shared_expense_id, []).append(draft)
    if not by_expense:
        return {}
    rows = session.execute(
        select(SharedExpense.id, Group.id, Group.name, GroupMember.name)
        .join(Group, Group.id == SharedExpense.group_id)
        .outerjoin(GroupMember, GroupMember.id == SharedExpense.entered_by_member_id)
        .where(SharedExpense.id.in_(by_expense))
    ).all()
    contact_ids = {
        draft.contact_member_id
        for draft in drafts
        if draft.contact_member_id is not None
    }
    contact_names = dict(
        session.execute(
            select(GroupMember.id, GroupMember.name).where(
                GroupMember.id.in_(contact_ids)
            )
        )
        .tuples()
        .all()
    )
    provenance: dict[int, DraftProvenance] = {}
    for shared_expense_id, group_id, group_name, entered_by in rows:
        for draft in by_expense[shared_expense_id]:
            provenance[draft.id] = DraftProvenance(
                group_id=group_id,
                group_name=group_name,
                entered_by=entered_by,
                contact_name=(
                    contact_names.get(draft.contact_member_id)
                    if draft.contact_member_id is not None
                    else None
                ),
            )
    return provenance
