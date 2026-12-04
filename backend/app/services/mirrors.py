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

Edits and deletions (issue #147) follow the same rule in both directions.
A mirror still pending follows its Transaction by itself: its amount and
date are updated in place, and it goes with the Transaction. Once the two
are a pair, a change of amount or date to either half is proposed to the
other Account as a replacement Draft, a deletion as a removal Draft: each
is the receiver's *own* half as it would become (or as it is, for a
removal), found through the key in the Draft's `bundle_key`, and Approve
is all the receiver can do with it. A replacement points at the half it
follows (`mirror_transaction_id`), so it goes when that half does; a
removal points at nothing, its Transaction being gone. Every mirrored
Draft names the Account that proposed it (`mirror_account_id`), which is
how the pending ones are dropped when the two stop sharing a Group.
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
from app.services.transactions import (
    TransactionRuleError,
    create_transaction,
    delete_transaction,
    remove_transaction,
    undo_transaction,
    update_transaction,
)

# What the other side of a mirrored Transaction looks like to the Account
# that recorded it: the one fact of another ledger it may see (ADR-0037).
# `change_pending`: a change this Account made to its half waits for the
# other Account's Approve (issue #147).
MirrorState = Literal["pending", "approved", "change_pending"]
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
    # By the Account that proposed each, not by the Transaction it
    # follows: a removal follows one that is gone (issue #147).
    pending = session.scalars(
        select(DraftTransaction).where(
            DraftTransaction.origin == DraftOrigin.MIRROR.value,
            or_(
                and_(
                    DraftTransaction.account_id == account_id,
                    DraftTransaction.mirror_account_id.in_(other_account_ids),
                ),
                and_(
                    DraftTransaction.account_id.in_(other_account_ids),
                    DraftTransaction.mirror_account_id == account_id,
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


def propose(
    session: Session, transaction: Transaction, *, key: str | None = None
) -> None:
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
    `key` is the key the Transaction had before it was deleted, when an
    undo proposes it again (issue #147). The caller commits."""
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
    transaction.mirror_key = key if key is not None else uuid4().hex
    transaction.mirror_role = MirrorRole.ORIGIN.value
    draft = DraftTransaction(
        account_id=other_account_id,
        type=TransactionType.TRANSFER.value,
        amount=transaction.amount,
        date=DateObj.fromisoformat(to_rome_day(transaction.date)),
        origin=DraftOrigin.MIRROR.value,
        mirror_transaction_id=transaction.id,
        mirror_account_id=transaction.account_id,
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


_CHANGES = (DraftPurpose.REPLACEMENT.value, DraftPurpose.REMOVAL.value)


def is_change(draft: DraftTransaction) -> bool:
    """Whether a mirrored Draft proposes a change to a Transaction its
    Account already has — a replacement or a removal (issue #147) — rather
    than a new one."""
    return is_mirror(draft) and draft.purpose in _CHANGES


def _key_of(draft: DraftTransaction) -> str:
    """The key of the pair a mirrored Draft is about."""
    assert draft.bundle_key is not None
    return draft.bundle_key.removeprefix("mirror:")


def _own_half(session: Session, draft: DraftTransaction) -> Transaction | None:
    """The Transaction of the Draft's own Account that a replacement or a
    removal is about: its half of the pair. None once it is gone."""
    return session.scalar(
        select(Transaction)
        .where(
            Transaction.account_id == draft.account_id,
            Transaction.mirror_key == _key_of(draft),
        )
        .order_by(Transaction.id)
        .limit(1)
    )


def _other_half(session: Session, transaction: Transaction) -> Transaction | None:
    """The other half of a Transaction's pair, in the other Account's
    ledger; None while the mirror is still a Draft, and once it is gone."""
    if transaction.mirror_key is None:
        return None
    return session.scalar(
        select(Transaction)
        .where(
            Transaction.mirror_key == transaction.mirror_key,
            Transaction.account_id != transaction.account_id,
        )
        .order_by(Transaction.id)
        .limit(1)
    )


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


_ALL_OF_IT = (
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


def fixed_fields(session: Session, draft: DraftTransaction) -> tuple[str, ...]:
    """What the receiver of a mirrored Draft cannot change: it is a
    Transfer of that amount on that day with that person. The Wallet of
    their own, the Description and the Recurring link are theirs. A
    replacement or a removal is the receiver's own Transaction, changed or
    removed: there is nothing to complete on it (issue #147)."""
    if is_change(draft):
        return _ALL_OF_IT
    return ("type", "amount", "date", "wallet_id", contact_slot(session, draft))


def origin_name(session: Session, draft: DraftTransaction) -> str | None:
    """Who recorded the Transaction behind a mirrored Draft, as the
    receiver knows them — never an Account (ADR-0037): the name of the
    receiver's Contact Wallet for them, or, while the receiver has not
    said which Wallet that is, their Member name in a Group the two
    share. On a replacement or a removal, the person its own Transaction
    is with."""
    if is_change(draft):
        target = _own_half(session, draft)
        side = _contact_side(session, target) if target is not None else None
        named = session.get(Wallet, side[0]) if side is not None else None
        return named.name if named is not None else None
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
    fields is the receiver's own to pick — none on a replacement or a
    removal, which is Approved as it stands."""

    recorded_by: str | None
    own_wallet_field: WalletField | None


def views(session: Session, drafts: list[DraftTransaction]) -> dict[int, MirrorView]:
    """The `MirrorView` of each mirrored Draft among `drafts`, by Draft id."""
    return {
        draft.id: MirrorView(
            recorded_by=origin_name(session, draft),
            own_wallet_field=(
                None
                if is_change(draft)
                else _other_slot(contact_slot(session, draft))
            ),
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
    """What the Account may see of the other side of its mirrored
    Transaction. On either half: `change_pending` while a change it made
    to the amount or date waits for the other Account's Approve (issue
    #147). On the one it recorded by hand: whether the other side is still
    a Draft (`pending`) or a Transaction (`approved`). None for every
    other Transaction, for a twin with nothing waiting, and when the other
    side is gone (a Restore, a deleted Account)."""
    if transaction.mirror_key is None:
        return None
    waiting = set(
        session.scalars(
            select(DraftTransaction.purpose).where(
                DraftTransaction.mirror_transaction_id == transaction.id
            )
        )
    )
    if DraftPurpose.REPLACEMENT.value in waiting:
        return "change_pending"
    if transaction.mirror_role != MirrorRole.ORIGIN.value:
        return None
    if DraftPurpose.NEW.value in waiting:
        return "pending"
    return "approved" if _other_half(session, transaction) is not None else None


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
            # A replacement is the Account's own Transaction, Wallets
            # included: it waits for nothing (issue #147).
            DraftTransaction.purpose == DraftPurpose.NEW.value,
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


# --- Edits and deletions (issue #147) -----------------------------------------


def _share_a_group(session: Session, account_id: int, other_account_id: int) -> bool:
    """Whether the two Accounts currently claim Members of one Group:
    nothing is proposed between Accounts that no longer do (CONTEXT.md)."""
    return (
        session.scalar(
            select(GroupMember.id)
            .where(
                GroupMember.account_id == other_account_id,
                GroupMember.group_id.in_(_groups_of(account_id)),
            )
            .limit(1)
        )
        is not None
    )


def _changes_waiting(
    session: Session, account_id: int, key: str, purpose: DraftPurpose | None = None
) -> list[DraftTransaction]:
    """The replacement and removal Drafts an Account holds for one pair."""
    stmt = select(DraftTransaction).where(
        DraftTransaction.account_id == account_id,
        DraftTransaction.origin == DraftOrigin.MIRROR.value,
        DraftTransaction.bundle_key == bundle_key(key),
        DraftTransaction.purpose.in_(_CHANGES if purpose is None else (purpose.value,)),
    )
    return list(session.scalars(stmt.order_by(DraftTransaction.id)))


def _day(transaction: Transaction) -> DateObj:
    return DateObj.fromisoformat(to_rome_day(transaction.date))


def _change_draft(
    target: Transaction,
    purpose: DraftPurpose,
    *,
    amount: Any,
    day: DateObj,
    proposed_by: int,
    follows: Transaction | None,
) -> DraftTransaction:
    """A Draft proposing a change to `target`, in its own Account: the
    Transaction as that Account has it — its Wallets, Category and
    Description never left its ledger — with the amount and date the
    other half now has, or, for a removal, its own."""
    assert target.mirror_key is not None
    return DraftTransaction(
        account_id=target.account_id,
        type=target.type,
        amount=amount,
        date=day,
        wallet_id=target.wallet_id,
        source_wallet_id=target.source_wallet_id,
        destination_wallet_id=target.destination_wallet_id,
        category_id=target.category_id,
        description=target.description,
        origin=DraftOrigin.MIRROR.value,
        mirror_transaction_id=follows.id if follows is not None else None,
        mirror_account_id=proposed_by,
        bundle_key=bundle_key(target.mirror_key),
        purpose=purpose.value,
    )


def follow_edit(session: Session, transaction: Transaction) -> None:
    """Carry a new amount or date of a mirrored Transaction to the other
    side (issue #147). A mirror still pending is updated in place. In a
    pair, the other Account is proposed a replacement of its half — one
    Draft, updated by a further edit and withdrawn when the two halves
    agree again; its half is never touched. Call it only when the amount
    or the date changed; the caller commits."""
    if transaction.mirror_key is None:
        return
    key = transaction.mirror_key
    other = _other_half(session, transaction)
    if other is None:
        for draft in session.scalars(
            select(DraftTransaction).where(
                DraftTransaction.mirror_transaction_id == transaction.id,
                DraftTransaction.purpose == DraftPurpose.NEW.value,
            )
        ):
            draft.amount = transaction.amount
            draft.date = _day(transaction)
        # A removal the Account has not Approved yet describes this very
        # Transaction: it keeps saying what it would remove.
        for draft in _changes_waiting(
            session, transaction.account_id, key, DraftPurpose.REMOVAL
        ):
            draft.amount = transaction.amount
            draft.date = _day(transaction)
        return
    theirs = _changes_waiting(
        session, other.account_id, key, DraftPurpose.REPLACEMENT
    )
    if other.amount == transaction.amount and _day(other) == _day(transaction):
        # The two halves agree: nothing is left to propose either way.
        for draft in theirs + _changes_waiting(
            session, transaction.account_id, key, DraftPurpose.REPLACEMENT
        ):
            session.delete(draft)
        return
    if theirs:
        for draft in theirs:
            draft.amount = transaction.amount
            draft.date = _day(transaction)
        return
    if not _share_a_group(session, transaction.account_id, other.account_id):
        return
    session.add(
        _change_draft(
            other,
            DraftPurpose.REPLACEMENT,
            amount=transaction.amount,
            day=_day(transaction),
            proposed_by=transaction.account_id,
            follows=transaction,
        )
    )


def follow_delete(session: Session, transaction: Transaction) -> None:
    """Carry the deletion of a mirrored Transaction to the other side
    (issue #147), before it is deleted. A mirror still pending, and a
    replacement that followed it, go with it by themselves (ON DELETE
    CASCADE). In a pair the other Account is proposed the removal of its
    half, which stays until it Approves. What was proposed to this
    Account about the Transaction has nothing left to change. The caller
    deletes and commits."""
    if transaction.mirror_key is None:
        return
    key = transaction.mirror_key
    for draft in _changes_waiting(session, transaction.account_id, key):
        session.delete(draft)
    other = _other_half(session, transaction)
    if other is None or not _share_a_group(
        session, transaction.account_id, other.account_id
    ):
        return
    session.add(
        _change_draft(
            other,
            DraftPurpose.REMOVAL,
            amount=other.amount,
            day=_day(other),
            proposed_by=transaction.account_id,
            follows=None,
        )
    )


def edit_by_hand(
    session: Session, account_id: int, transaction: Transaction, *, changes: dict
) -> tuple[Transaction, set[int]]:
    """Apply an edit from the Transaction form — the ledger's own rules —
    and carry a new amount or date to the other side, in one database
    transaction. Answers the Transaction and the Accounts that saw
    something change (issue #148): none when nothing that travels did."""
    before = (transaction.amount, transaction.date)
    try:
        update_transaction(
            session, account_id, transaction, changes=changes, commit=False
        )
        travelled = (transaction.amount, transaction.date) != before
        if travelled:
            follow_edit(session, transaction)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(transaction)
    return transaction, other_side(session, transaction) if travelled else set()


def delete_by_hand(session: Session, transaction: Transaction) -> None:
    """Delete a Transaction from the ledger and carry the deletion to the
    other side of its mirror, in one database transaction."""
    try:
        follow_delete(session, transaction)
        delete_transaction(session, transaction, commit=False)
        session.commit()
    except Exception:
        session.rollback()
        raise


def _restore_tie(session: Session, transaction: Transaction, key: str) -> None:
    """Give a Transaction an undo has just re-inserted its place in the
    mirror back (issue #147). The other half still there: the two are a
    pair again, and the removal proposed to the other Account is
    withdrawn. No other half — the mirror was still pending, or the
    removal was already Approved: it is proposed again, as when it was
    first recorded. A key that is not believably its own — the Account
    already has a Transaction with it, or the Transaction is not one
    between the Account and one person — is ignored."""
    if _contact_side(session, transaction) is None:
        return
    taken = session.scalar(
        select(Transaction.id)
        .where(
            Transaction.account_id == transaction.account_id,
            Transaction.mirror_key == key,
            Transaction.id != transaction.id,
        )
        .limit(1)
    )
    if taken is not None:
        return
    other = session.scalar(
        select(Transaction)
        .where(
            Transaction.mirror_key == key,
            Transaction.account_id != transaction.account_id,
        )
        .order_by(Transaction.id)
        .limit(1)
    )
    if other is None:
        propose(session, transaction, key=key)
        return
    transaction.mirror_key = key
    transaction.mirror_role = (
        MirrorRole.TWIN.value
        if other.mirror_role == MirrorRole.ORIGIN.value
        else MirrorRole.ORIGIN.value
    )
    for draft in _changes_waiting(session, other.account_id, key, DraftPurpose.REMOVAL):
        session.delete(draft)
    # Edited on the other side while this one was away: say so.
    follow_edit(session, transaction)


def undo_by_hand(
    session: Session, account_id: int, *, mirror_key: str | None, **fields: Any
) -> Transaction:
    """Undo the deletion of a Transaction (ADR-0031) and, when it was
    mirrored, restore the pair or the pending mirror, in one database
    transaction. `mirror_key` is the key the deleted Transaction carried,
    sent back by the client with the rest of the row."""
    try:
        transaction = undo_transaction(session, account_id, commit=False, **fields)
        if mirror_key is not None:
            _restore_tie(session, transaction, mirror_key)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(transaction)
    return transaction


def approve_change(
    session: Session, account_id: int, drafts: list[DraftTransaction]
) -> list[Transaction]:
    """Approve a replacement or a removal proposed for the Account's half
    of a pair (issue #147), in one database transaction. A replacement
    gives the half the proposed amount and date and keeps everything else
    the Account has on it — it is the same Transaction; a removal removes
    it. Both under the ledger's own rules (a frozen Wallet refuses, and
    the Draft stays). Answers the Transaction that changed, or none."""
    draft = drafts[0]
    if not is_change(draft):
        raise TransactionRuleError(
            "A Draft that mirrors a Transaction is Approved on its own, "
            "with the Wallet of yours it moves"
        )
    key = _key_of(draft)
    try:
        target = _own_half(session, draft)
        changed: list[Transaction] = []
        if target is not None and draft.purpose == DraftPurpose.REMOVAL.value:
            remove_transaction(session, target)
        elif target is not None:
            assert draft.amount is not None and draft.date is not None
            update_transaction(
                session,
                account_id,
                target,
                changes={"amount": draft.amount, "date": draft.date.isoformat()},
                commit=False,
            )
            changed.append(target)
            # The halves agree now: what this Account had proposed the
            # other way round is settled too.
            other = _other_half(session, target)
            if other is not None:
                for stale in _changes_waiting(
                    session, other.account_id, key, DraftPurpose.REPLACEMENT
                ):
                    session.delete(stale)
        for waiting in _changes_waiting(session, account_id, key):
            session.delete(waiting)
        session.commit()
    except Exception:
        session.rollback()
        raise
    for transaction in changed:
        session.refresh(transaction)
    return changed


def other_side_of_bundle(session: Session, account_id: int, key: str) -> set[int]:
    """The Account that sees its Transaction's shown state change when
    this one Approves a mirrored bundle (issue #148): the holder of the
    other half. To be read before the Approve."""
    if not key.startswith("mirror:"):
        return set()
    return set(
        session.scalars(
            select(Transaction.account_id).where(
                Transaction.mirror_key == key.removeprefix("mirror:"),
                Transaction.account_id != account_id,
            )
        )
    )


def forget_changes_after_restore(session: Session, account_id: int) -> None:
    """Drop the replacements and removals proposed to an Account whose
    Transactions a Restore has just replaced: the restored ones carry no
    tie to a pair (ADR-0039), so there is nothing left for them to change,
    and a Draft with no Discard would otherwise stay for ever. The caller
    commits."""
    for draft in session.scalars(
        select(DraftTransaction).where(
            DraftTransaction.account_id == account_id,
            DraftTransaction.origin == DraftOrigin.MIRROR.value,
            DraftTransaction.purpose.in_(_CHANGES),
        )
    ):
        session.delete(draft)
