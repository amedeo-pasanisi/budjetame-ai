"""Mirroring of hand-recorded Transactions (issue #146, ADR-0038/0039).
Called by the HTTP layer and by the Draft and Group services; never from
tests.

For an Account in a Group, every other Member is one of its Contact Wallets
and what the two owe each other is that Wallet's Balance. So that the two
ledgers do not drift apart, a Transaction an Account records by hand on the
Contact Wallet of a Member another Account claimed is proposed to that
Account as a Draft Transaction mirroring it: date and amount only, never
the Description, the Category or the Geographic Location.

Mirroring is deliberately not part of `create_transaction`: imports, the
Shared Expense write and the Approve of a Draft that came from another
person all create Transactions through that service and none of them may
produce a mirror. The two entrances for a person's own hand call `propose`
explicitly: the Transaction form (`record_by_hand`) and the Approve of a
Draft the Account's own Assistant wrote.

The pair is stored as a key both halves carry (`Transaction.mirror_key`)
plus which half each is (`mirror_role`); the pending Draft points at the
Transaction it mirrors (`DraftTransaction.mirror_transaction_id`). Nothing
here ever writes a Transaction into another Account's ledger (ADR-0039).
"""

from dataclasses import dataclass
from datetime import date as DateObj
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.dates import to_rome_day
from app.models import (
    DraftOrigin,
    DraftPurpose,
    DraftTransaction,
    GroupMember,
    MemberLink,
    MirrorRole,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services.transactions import create_transaction

# What the other side of a mirrored Transaction looks like to the Account
# that recorded it: the one fact of another ledger it may see (ADR-0037).
MirrorState = Literal["pending", "approved"]
WalletField = Literal["source_wallet_id", "destination_wallet_id"]


def bundle_key(mirror_key: str) -> str:
    """The bundle key of the Draft that mirrors one Transaction."""
    return f"mirror:{mirror_key}"


def _contact_side(session: Session, transaction: Transaction) -> tuple[int, bool] | None:
    """The Contact Wallet a Transaction touches and whether its person
    received money from one of the Account's own Wallets, or None when the
    Transaction is not between the Account and one person: no Contact
    Wallet, or a Transfer between two of them."""
    if transaction.type == TransactionType.EXPENSE.value:
        wallet = session.get(Wallet, transaction.wallet_id)
        if wallet is not None and wallet.type == WalletType.CONTACT.value:
            return wallet.id, False
        return None
    if transaction.type != TransactionType.TRANSFER.value:
        return None
    source = session.get(Wallet, transaction.source_wallet_id)
    destination = session.get(Wallet, transaction.destination_wallet_id)
    if source is None or destination is None:
        return None
    source_is_contact = source.type == WalletType.CONTACT.value
    destination_is_contact = destination.type == WalletType.CONTACT.value
    if source_is_contact == destination_is_contact:
        return None
    if destination_is_contact:
        return destination.id, True
    return source.id, False


def _groups_of(account_id: int) -> Any:
    """The Groups an Account currently claims a Member in, as a subquery."""
    return select(GroupMember.group_id).where(GroupMember.account_id == account_id)


def _sharing_a_group_with(account_id: int) -> Any:
    """The Accounts that currently claim a Member in a Group `account_id`
    is in, as a subquery: who it shares a Group with (itself included)."""
    return select(GroupMember.account_id).where(
        GroupMember.account_id.is_not(None),
        GroupMember.group_id.in_(_groups_of(account_id)),
    )


def _account_behind(session: Session, account_id: int, wallet_id: int) -> int | None:
    """The other Account a Contact Wallet stands for: the claimer of a
    Member the Wallet is linked to, while the two Accounts share a Group.
    Which Group does not matter (issue #145): the link may live in a Group
    the Account has left — it keeps its links — as long as the two still
    share another one, since one Wallet is one person wherever they meet
    (ADR-0038). None for a Wallet that stands for nobody, for an unclaimed
    Member, and once the two share no Group at all."""
    return session.scalar(
        select(GroupMember.account_id)
        .join(MemberLink, MemberLink.member_id == GroupMember.id)
        .where(
            MemberLink.account_id == account_id,
            MemberLink.wallet_id == wallet_id,
            GroupMember.account_id.is_not(None),
            GroupMember.account_id != account_id,
            GroupMember.account_id.in_(_sharing_a_group_with(account_id)),
        )
        .order_by(GroupMember.id)
        .limit(1)
    )


def _contact_wallet_for(session: Session, account_id: int, other_account_id: int) -> int | None:
    """The Contact Wallet that stands, for `account_id`, for a Member the
    other Account claims; None while it has not said which Wallet that is.
    A link in a Group both are in comes first; failing that, one kept from
    a Group `account_id` has left (the caller knows the two share one)."""
    return session.scalar(
        select(MemberLink.wallet_id)
        .join(GroupMember, GroupMember.id == MemberLink.member_id)
        .where(
            MemberLink.account_id == account_id,
            MemberLink.wallet_id.is_not(None),
            GroupMember.account_id == other_account_id,
        )
        .order_by(
            GroupMember.group_id.in_(_groups_of(account_id)).desc(), GroupMember.id
        )
        .limit(1)
    )


def drop_pending_between(
    session: Session, account_id: int, other_account_ids: set[int]
) -> None:
    """Remove the mirrors still pending between an Account and each of the
    others, in both directions (issue #145): the two no longer share any
    Group, so mirroring between them has stopped, and a Draft that has no
    Discard would be left with nobody able to correct or withdraw it
    (ADR-0039). Approved halves stay where they are, in each one's own
    ledger. The caller commits."""
    if not other_account_ids:
        return
    pending = session.scalars(
        select(DraftTransaction)
        .join(Transaction, Transaction.id == DraftTransaction.mirror_transaction_id)
        .where(
            DraftTransaction.origin == DraftOrigin.MIRROR.value,
            or_(
                and_(
                    DraftTransaction.account_id == account_id,
                    Transaction.account_id.in_(other_account_ids),
                ),
                and_(
                    DraftTransaction.account_id.in_(other_account_ids),
                    Transaction.account_id == account_id,
                ),
            ),
        )
    ).all()
    for draft in pending:
        session.delete(draft)


def _contact_slot(they_received: bool) -> WalletField:
    """The field of a mirrored Draft that holds the receiver's Contact
    Wallet for the Account that recorded the Transaction. Paid by that
    Account, the money came from it; otherwise it went to it."""
    return "source_wallet_id" if they_received else "destination_wallet_id"


def _other_slot(slot: WalletField) -> WalletField:
    return (
        "destination_wallet_id" if slot == "source_wallet_id" else "source_wallet_id"
    )


def propose(session: Session, transaction: Transaction) -> None:
    """Propose the mirror of a Transaction its Account has just recorded by
    hand, if it is on the Contact Wallet of a Member another Account claims
    in a Group the two share (CONTEXT.md, the mirroring rules):

    - I paid them (a Transfer from a Wallet of mine to the Contact Wallet):
      a Draft Transfer from their Contact Wallet for me to a Wallet they
      pick;
    - they paid for me or sent me money (an Expense on the Contact Wallet,
      a Transfer from it): a Draft Transfer from a Wallet they pick to
      their Contact Wallet for me.

    Only the date and amount travel. A Transaction that came from a Shared
    Expense, and one that already belongs to a pair, is never mirrored.
    The caller commits."""
    if transaction.shared_expense_id is not None or transaction.mirror_key is not None:
        return
    side = _contact_side(session, transaction)
    if side is None:
        return
    wallet_id, they_received = side
    other_account_id = _account_behind(session, transaction.account_id, wallet_id)
    if other_account_id is None:
        return
    session.flush()  # the Draft points at the Transaction's id
    transaction.mirror_key = uuid4().hex
    transaction.mirror_role = MirrorRole.ORIGIN.value
    draft = DraftTransaction(
        account_id=other_account_id,
        type=TransactionType.TRANSFER.value,
        amount=transaction.amount,
        date=DateObj.fromisoformat(to_rome_day(transaction.date)),
        origin=DraftOrigin.MIRROR.value,
        mirror_transaction_id=transaction.id,
        bundle_key=bundle_key(transaction.mirror_key),
        purpose=DraftPurpose.NEW.value,
    )
    # Another Account's write never creates a Wallet: while the receiver
    # has not said which Contact Wallet this Account is, the slot waits.
    setattr(
        draft,
        _contact_slot(they_received),
        _contact_wallet_for(session, other_account_id, transaction.account_id),
    )
    session.add(draft)


def record_by_hand(session: Session, account_id: int, **fields: Any) -> Transaction:
    """Create the Transaction the form sent — the ledger's own create rules
    — and propose its mirror, in one database transaction."""
    try:
        transaction = create_transaction(session, account_id, commit=False, **fields)
        propose(session, transaction)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(transaction)
    return transaction


def is_mirror(draft: DraftTransaction) -> bool:
    return draft.origin == DraftOrigin.MIRROR.value


def _mirrored(session: Session, draft: DraftTransaction) -> Transaction:
    """The Transaction a mirrored Draft mirrors. It exists for as long as
    the Draft does: the Draft goes with it (ON DELETE CASCADE)."""
    transaction = session.get(Transaction, draft.mirror_transaction_id)
    assert transaction is not None
    return transaction


def contact_slot(session: Session, draft: DraftTransaction) -> WalletField:
    """Which Wallet field of a mirrored Draft is the Contact Wallet of the
    person who recorded the Transaction; the other one is the receiver's
    own Wallet, theirs to pick."""
    side = _contact_side(session, _mirrored(session, draft))
    assert side is not None  # only such a Transaction is ever mirrored
    return _contact_slot(side[1])


def fixed_fields(session: Session, draft: DraftTransaction) -> tuple[str, ...]:
    """What the receiver of a mirrored Draft cannot change: it is a
    Transfer of that amount on that day with that person. The Wallet of
    their own, the Description and the Recurring link are theirs."""
    return ("type", "amount", "date", "wallet_id", contact_slot(session, draft))


def origin_name(session: Session, draft: DraftTransaction) -> str | None:
    """Who recorded the Transaction behind a mirrored Draft, as the
    receiver knows them — never an Account (ADR-0037): the name of the
    receiver's Contact Wallet for them, or, while the receiver has not
    said which Wallet that is, their Member name in a Group the two
    share."""
    wallet_id = getattr(draft, contact_slot(session, draft))
    if wallet_id is not None:
        wallet = session.get(Wallet, wallet_id)
        if wallet is not None:
            return wallet.name
    return session.scalar(
        select(GroupMember.name)
        .where(
            GroupMember.account_id == _mirrored(session, draft).account_id,
            GroupMember.group_id.in_(_groups_of(draft.account_id)),
        )
        .order_by(GroupMember.id)
        .limit(1)
    )


@dataclass(frozen=True)
class MirrorView:
    """What a mirrored Draft says about itself to its receiver: who
    recorded the Transaction it mirrors, and which of its two Wallet
    fields is the receiver's own to pick."""

    recorded_by: str | None
    own_wallet_field: WalletField


def views(session: Session, drafts: list[DraftTransaction]) -> dict[int, MirrorView]:
    """The `MirrorView` of each mirrored Draft among `drafts`, by Draft id."""
    return {
        draft.id: MirrorView(
            recorded_by=origin_name(session, draft),
            own_wallet_field=_other_slot(contact_slot(session, draft)),
        )
        for draft in drafts
        if is_mirror(draft)
    }


def approve(session: Session, draft: DraftTransaction, twin: Transaction) -> None:
    """Make the Transaction an Approve has just created from a mirrored
    Draft the other half of the one it mirrors: the same key, the twin's
    role — which is what keeps it from ever being mirrored back. The
    caller commits."""
    twin.mirror_key = _mirrored(session, draft).mirror_key
    twin.mirror_role = MirrorRole.TWIN.value


def state_of(session: Session, transaction: Transaction) -> MirrorState | None:
    """For a Transaction its Account recorded by hand and that was mirrored:
    whether the other Account's side is still a Draft (`pending`) or a
    Transaction (`approved`). None for every other Transaction, the twin
    included, and when the other side is gone (a Restore, a deleted
    Account)."""
    if transaction.mirror_role != MirrorRole.ORIGIN.value:
        return None
    pending = session.scalar(
        select(DraftTransaction.id)
        .where(DraftTransaction.mirror_transaction_id == transaction.id)
        .limit(1)
    )
    if pending is not None:
        return "pending"
    twin = session.scalar(
        select(Transaction.id)
        .where(
            Transaction.mirror_key == transaction.mirror_key,
            Transaction.id != transaction.id,
        )
        .limit(1)
    )
    return "approved" if twin is not None else None


def give_wallet_to_waiting_drafts(
    session: Session, account_id: int, member_id: int, wallet_id: int
) -> None:
    """Fill in the Contact Wallet of the Account's mirrored Drafts that were
    waiting for it: the Transactions the Account behind the Member recorded
    before this Account said which of its Contact Wallets that person is,
    or before a Restore replaced that Wallet. The caller commits."""
    other_account_id = session.scalar(
        select(GroupMember.account_id).where(GroupMember.id == member_id)
    )
    if other_account_id is None:
        return
    waiting = session.scalars(
        select(DraftTransaction)
        .join(Transaction, Transaction.id == DraftTransaction.mirror_transaction_id)
        .where(
            DraftTransaction.account_id == account_id,
            DraftTransaction.origin == DraftOrigin.MIRROR.value,
            Transaction.account_id == other_account_id,
        )
    )
    for draft in waiting:
        slot = contact_slot(session, draft)
        if getattr(draft, slot) is None:
            setattr(draft, slot, wallet_id)


def other_side(session: Session, transaction: Transaction) -> set[int]:
    """The Account on the other side of a Transaction's mirror, to signal
    after a write to it (issue #148): the one holding the pending Draft
    that mirrors it, or the other half of its pair. Empty for a
    Transaction that is in no pair."""
    if transaction.mirror_key is None:
        return set()
    pending = session.scalars(
        select(DraftTransaction.account_id).where(
            DraftTransaction.mirror_transaction_id == transaction.id
        )
    )
    halves = session.scalars(
        select(Transaction.account_id).where(
            Transaction.mirror_key == transaction.mirror_key,
            Transaction.id != transaction.id,
        )
    )
    return {*pending, *halves}


def counterparts(session: Session, account_id: int, *, inbox: bool) -> set[int]:
    """The other Accounts that see something change when all of this
    Account's Transactions go at once — a Restore, the Account's deletion
    (issue #148): those holding a pending mirror of one of them, which
    goes too, and those holding the other half of a pair, whose side
    shown stops being Approved. With `inbox`, also the Accounts whose
    Transactions this Account's own pending mirrored Drafts mirror: the
    Drafts go with the Account, never with a Restore. To be read before
    the write."""
    mine = select(Transaction.id).where(Transaction.account_id == account_id)
    my_keys = select(Transaction.mirror_key).where(
        Transaction.account_id == account_id, Transaction.mirror_key.is_not(None)
    )
    found = {
        *session.scalars(
            select(DraftTransaction.account_id).where(
                DraftTransaction.mirror_transaction_id.in_(mine)
            )
        ),
        *session.scalars(
            select(Transaction.account_id).where(
                Transaction.mirror_key.in_(my_keys),
                Transaction.account_id != account_id,
            )
        ),
    }
    if inbox:
        found.update(
            session.scalars(
                select(Transaction.account_id)
                .join(
                    DraftTransaction,
                    DraftTransaction.mirror_transaction_id == Transaction.id,
                )
                .where(DraftTransaction.account_id == account_id)
            )
        )
    return found
