"""Mirroring (issue #156, ADR-0039/0040). Called by the HTTP layer and by
the Draft service; never from tests.

A Contact link ties my Contact Wallet for a person to the Contact Wallet
their Account holds for me, and what the two of us owe each other is the
Balance of each. So that the two do not drift apart, a Transaction an
Account records on its linked Contact Wallet is proposed to the other
Account as a Draft Transaction on the Contact Wallet it holds in return
(CONTEXT.md, the mirroring rules). Category and Geographic Location never
travel.

Mirroring is deliberately not part of `create_transaction`: imports and
the Approve of a mirrored Draft create Transactions through that service
and neither may produce a mirror. The entrances for a person's own hand
call `propose` explicitly: the Transaction form (`record_by_hand`), the
Shared Expense form (issue #157) and the Approve of a Draft the Account's
own Assistant wrote.

The pair is stored as a key both halves carry (`Transaction.mirror_key`),
which half each is (`mirror_role`) and the link it runs over
(`mirror_link_id`); the pending Draft points at the Transaction it mirrors
and at the link. Both of the Draft's ties cascade and the Transaction's is
SET NULL, so the end of a link — cut, a Contact Wallet or an Account
deleted, a Restore — drops the pending Drafts between the two Accounts in
both directions and leaves every Approved Transaction as an ordinary one,
with no code here. Nothing in this module ever writes a Transaction into
another Account's ledger (ADR-0039).

Edits, deletions and Undo (issue #158) follow the same rule in both
directions. A mirror still pending follows its Transaction by itself: its
amount, date and — when it carries one — Description are updated in place,
and it goes with the Transaction. Once the two are a pair, a change of
amount or date to either half is proposed to the other Account as a
replacement Draft, a deletion as a removal Draft: each is the receiver's
*own* half as it would become (or as it is, for a removal), found through
the key in the Draft's `bundle_key`, and Approve is all the receiver can do
with it. Approving a replacement changes that half in place, so what the
Account set on it — Category, Geographic Location, Recurring link,
Description — stays. A replacement points at the half it follows
(`mirror_transaction_id`), so it goes when that half does; a removal points
at nothing, its Transaction being gone, and hangs on the link alone.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date as DateObj
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.dates import to_rome_day
from app.models import (
    DRAFT_CHANGE_PURPOSES,
    DeletedMirror,
    DraftOrigin,
    DraftPurpose,
    DraftRecurringLink,
    DraftTransaction,
    MirrorRole,
    MirrorState,
    MirrorWalletField,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import bundle_keys
from app.services import contact_links as contact_link_service
from app.services.transactions import (
    create_transaction,
    delete_transaction,
    undo_transaction,
    update_transaction,
)


# The field of a mirrored Draft that holds the receiver's Contact Wallet for
# the Account that recorded it: a Transfer leg, or the Wallet of an Expense
# (a Share, issue #157).
_ContactSlot = Literal["wallet_id", "source_wallet_id", "destination_wallet_id"]


@dataclass(frozen=True)
class _Shape:
    """How a Transaction on a Contact Wallet arrives on the other side: a
    Transfer whose `contact_slot` is the receiver's Contact Wallet for the
    Account that recorded it — the other Wallet is the receiver's own to
    pick — or, for a Share, an Expense on that Contact Wallet; with or
    without the Description."""

    wallet: Wallet
    contact_slot: _ContactSlot
    with_description: bool
    type: TransactionType = TransactionType.TRANSFER


def _shape(session: Session, transaction: Transaction) -> _Shape | None:
    """The Contact Wallet a Transaction touches and how it is mirrored, or
    None when it is not between the Account and one person: no Contact
    Wallet, an Income, or a Transfer between two Contact Wallets.

    - An Expense on the Contact Wallet — they paid for me — is, for them,
      a Transfer from the Wallet they paid with to their Contact Wallet for
      me, and says what it was for.
    - A Transfer typed by hand from the Contact Wallet — they gave me
      money — is the same Transfer with the date and amount only.
    - A Transfer typed by hand to the Contact Wallet — I gave them money —
      is a Transfer from their Contact Wallet for me to a Wallet of theirs.
    - A Transfer the Shared Expense form wrote to the Contact Wallet — their
      Share of what I paid (issue #157) — is an Expense of that Share on
      their Contact Wallet for me, with what it was for; the Category is
      theirs to choose, and nothing says who else it was for.
    """
    if transaction.type == TransactionType.EXPENSE.value:
        wallet = session.get(Wallet, transaction.wallet_id)
        if wallet is None or wallet.type != WalletType.CONTACT.value:
            return None
        return _Shape(wallet, "destination_wallet_id", with_description=True)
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
    if destination_is_contact and transaction.is_share:
        return _Shape(
            destination, "wallet_id", with_description=True, type=TransactionType.EXPENSE
        )
    if destination_is_contact:
        return _Shape(destination, "source_wallet_id", with_description=False)
    return _Shape(source, "destination_wallet_id", with_description=False)


def _other_slot(slot: MirrorWalletField) -> MirrorWalletField:
    return (
        "destination_wallet_id" if slot == "source_wallet_id" else "source_wallet_id"
    )


def propose(
    session: Session, transaction: Transaction, *, key: str | None = None
) -> None:
    """Propose the mirror of a Transaction its Account has just recorded,
    if it is on a Contact Wallet that carries a Contact link. A Transaction
    that already belongs to a pair is never mirrored: that is what keeps an
    Approved mirror from being mirrored back. `key` is the key the
    Transaction had before it was deleted, when an Undo proposes it again
    (issue #158). The caller commits."""
    if transaction.mirror_key is not None:
        return
    shape = _shape(session, transaction)
    if shape is None:
        return
    other = contact_link_service.counterpart(session, shape.wallet)
    if other is None:
        return
    session.flush()  # the Draft points at the Transaction's id
    transaction.mirror_key = key if key is not None else uuid4().hex
    transaction.mirror_role = MirrorRole.ORIGIN.value
    transaction.mirror_link_id = other.link_id
    draft = DraftTransaction(
        account_id=other.account_id,
        type=shape.type.value,
        amount=transaction.amount,
        date=DateObj.fromisoformat(to_rome_day(transaction.date)),
        description=transaction.description if shape.with_description else None,
        origin=DraftOrigin.MIRROR.value,
        purpose=DraftPurpose.NEW.value,
        bundle_key=bundle_keys.of_mirror(transaction.mirror_key),
        mirror_transaction_id=transaction.id,
        contact_link_id=other.link_id,
    )
    setattr(draft, shape.contact_slot, other.wallet_id)
    session.add(draft)


@contextmanager
def _one_transaction(session: Session) -> Iterator[None]:
    """A write and what it carries to the other side, committed together
    or rolled back together."""
    try:
        yield
        session.commit()
    except Exception:
        session.rollback()
        raise


def record_by_hand(session: Session, account_id: int, **fields: Any) -> Transaction:
    """Create the Transaction the form sent — the ledger's own create rules
    — and propose its mirror, in one database transaction."""
    with _one_transaction(session):
        transaction = create_transaction(session, account_id, commit=False, **fields)
        propose(session, transaction)
    session.refresh(transaction)
    return transaction


def is_mirror(draft: DraftTransaction) -> bool:
    return draft.origin == DraftOrigin.MIRROR.value


def is_change(draft: DraftTransaction) -> bool:
    """Whether a mirrored Draft proposes a change to a Transaction its
    Account already has — a replacement or a removal (issue #158) — rather
    than a new one."""
    return is_mirror(draft) and draft.purpose in DRAFT_CHANGE_PURPOSES


def contact_slot(session: Session, draft: DraftTransaction) -> _ContactSlot:
    """Which Wallet field of a mirrored Draft is the receiver's Contact
    Wallet for the person who recorded the Transaction; on a Transfer the
    other one is the receiver's own Wallet, theirs to pick. A Share is an
    Expense on that Contact Wallet (issue #157)."""
    if draft.type == TransactionType.EXPENSE.value:
        return "wallet_id"
    wallet = contact_link_service.wallet_on(
        session, draft.contact_link_id, draft.account_id
    )
    if wallet is not None and draft.source_wallet_id == wallet.id:
        return "source_wallet_id"
    return "destination_wallet_id"


_EVERY_DRAFT_FIELD = (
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


def fixed_fields(session: Session, draft: DraftTransaction) -> tuple[str, ...]:
    """What the receiver of a mirrored Draft cannot change: it is a
    Transfer of that amount on that day with that person. The Wallet of
    their own, the Description and the Recurring links are theirs — the
    other person's definitions never cross into this Account (ADR-0041). A Share
    (issue #157) is an Expense of that amount on that day on the Contact
    Wallet; its Category is theirs. A replacement or a removal is the
    receiver's own Transaction, changed or removed: there is nothing to
    complete on it (issue #158)."""
    if is_change(draft):
        return _EVERY_DRAFT_FIELD
    slot = contact_slot(session, draft)
    fixed = ("type", "amount", "date", "wallet_id")
    return fixed if slot in fixed else (*fixed, slot)


@dataclass(frozen=True)
class MirrorView:
    """What a mirrored Draft says about itself to its receiver: who
    recorded the Transaction it mirrors — the name the receiver knows them
    under, never an Account (ADR-0040) — and which of its two Wallet fields
    is the receiver's own to pick: none on a Share, an Expense on the
    Contact Wallet (issue #157), and none on a replacement or a removal,
    which is Approved as it stands (issue #158)."""

    entered_by: str | None
    own_wallet_field: MirrorWalletField | None


def _proposer(
    session: Session, draft: DraftTransaction
) -> contact_link_service.Counterpart | None:
    """The other side of the link a mirrored Draft came over, seen from
    the Draft's Account; None once the link is gone."""
    wallet = contact_link_service.wallet_on(
        session, draft.contact_link_id, draft.account_id
    )
    return contact_link_service.counterpart(session, wallet) if wallet is not None else None


def views(session: Session, drafts: list[DraftTransaction]) -> dict[int, MirrorView]:
    """The `MirrorView` of each mirrored Draft among `drafts`, by Draft id."""
    found: dict[int, MirrorView] = {}
    for draft in drafts:
        if not is_mirror(draft):
            continue
        other = _proposer(session, draft)
        slot = contact_slot(session, draft)
        found[draft.id] = MirrorView(
            entered_by=other.name if other is not None else None,
            own_wallet_field=(
                None if is_change(draft) or slot == "wallet_id" else _other_slot(slot)
            ),
        )
    return found


def approve(draft: DraftTransaction, twin: Transaction) -> None:
    """Make the Transaction an Approve has just created from a mirrored
    Draft the other half of the one it mirrors: the same key, the twin's
    role — which is what keeps it from ever being mirrored back — over the
    same link. The caller commits."""
    twin.mirror_key = bundle_keys.mirror_key_of(draft.bundle_key)
    twin.mirror_role = MirrorRole.TWIN.value
    twin.mirror_link_id = draft.contact_link_id


def role_of(transaction: Transaction) -> MirrorRole | None:
    """Which half of a live pair a Transaction is. Once the link is gone
    (cut, a Contact Wallet or an Account deleted, a Restore) it is an
    ordinary Transaction again (issues #158/#160): it keeps its key, so it
    is never mirrored anew, but it no longer reads as a half of anything."""
    if not transaction.in_live_pair or transaction.mirror_role is None:
        return None
    return MirrorRole(transaction.mirror_role)


def undo_key_of(transaction: Transaction) -> str | None:
    """The key a client keeps to send back on Undo (issue #158): only a
    half of a live pair has one to give."""
    return transaction.mirror_key if transaction.in_live_pair else None


def state_of(session: Session, transaction: Transaction) -> MirrorState | None:
    """What an Account may see of the other side of a mirrored Transaction.
    On either half: `change_pending` while a change it made to the amount
    or date waits for the other Account's Approve (issue #158). On the one
    it recorded: whether the other side is still a Draft (`pending`) or a
    Transaction (`approved`). None for every other Transaction, for a twin
    with nothing waiting, and once the link is gone."""
    if not transaction.in_live_pair:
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


def other_side(session: Session, transaction: Transaction) -> set[int]:
    """The Account on the other side of a Transaction's mirror, to signal
    after a write to it (issue #159): the one holding the pending Draft
    that mirrors it, or the other half of its pair. Empty for a Transaction
    in no pair, and once the link is gone."""
    if not transaction.in_live_pair:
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


def proposer_of(session: Session, draft: DraftTransaction) -> set[int]:
    """The Account across the link a mirrored Draft came over: the one
    that sees its side change when this one Approves it. Empty for any
    other Draft and once the link is gone."""
    if not is_mirror(draft):
        return set()
    other = _proposer(session, draft)
    return {other.account_id} if other is not None else set()


# --- Edits, deletions and Undo (issue #158) -----------------------------------


def _pair_key(draft: DraftTransaction) -> str:
    """The key of the pair a mirrored Draft is about."""
    key = bundle_keys.mirror_key_of(draft.bundle_key)
    assert key is not None  # every mirrored Draft carries its pair's key
    return key


def _own_half(session: Session, draft: DraftTransaction) -> Transaction | None:
    """The Transaction of the Draft's own Account that a replacement or a
    removal is about: its half of the pair. None once it is gone."""
    return session.scalar(
        select(Transaction)
        .where(
            Transaction.account_id == draft.account_id,
            Transaction.mirror_key == _pair_key(draft),
        )
        .order_by(Transaction.id)
        .limit(1)
    )


def _other_half(
    session: Session, transaction: Transaction, *, key: str | None = None
) -> Transaction | None:
    """The other half of a Transaction's pair, in the other Account's
    ledger; None while the mirror is still a Draft, and once it is gone.
    `key` stands for the Transaction's own while an Undo has yet to give
    it back."""
    key = key if key is not None else transaction.mirror_key
    if key is None:
        return None
    return session.scalar(
        select(Transaction)
        .where(
            Transaction.mirror_key == key,
            Transaction.account_id != transaction.account_id,
        )
        .order_by(Transaction.id)
        .limit(1)
    )


def _changes_waiting(
    session: Session, account_id: int, key: str, purpose: DraftPurpose | None = None
) -> list[DraftTransaction]:
    """The replacement and removal Drafts an Account holds for one pair."""
    stmt = select(DraftTransaction).where(
        DraftTransaction.account_id == account_id,
        DraftTransaction.origin == DraftOrigin.MIRROR.value,
        DraftTransaction.bundle_key == bundle_keys.of_mirror(key),
        DraftTransaction.purpose.in_(
            DRAFT_CHANGE_PURPOSES if purpose is None else (purpose.value,)
        ),
    )
    return list(session.scalars(stmt.order_by(DraftTransaction.id)))


def _day(transaction: Transaction) -> DateObj:
    return DateObj.fromisoformat(to_rome_day(transaction.date))


def _carries_description(
    session: Session, transaction: Transaction, other: Transaction
) -> bool:
    """Whether a pair's Description travels between its halves: it does
    when the half that started the pair is mirrored with one — an Expense
    on the Contact Wallet, a Share — and not for a Transfer typed by hand,
    which travels with its date and amount only (issue #152, story 49)."""
    origin = transaction if transaction.mirror_role == MirrorRole.ORIGIN.value else other
    shape = _shape(session, origin)
    return shape is not None and shape.with_description


def _listed_links(target: Transaction) -> list[DraftRecurringLink]:
    """The definition of every Recurring link `target` has, in order, as
    the rows of a Draft proposing a change to it (issue #167)."""
    return [
        DraftRecurringLink(
            recurring_cost_id=link.recurring_cost_id,
            recurring_income_id=link.recurring_income_id,
        )
        for link in target.links
    ]


def _relist_links(session: Session, target: Transaction) -> None:
    """Make every replacement and removal waiting for `target` in its own
    Account list the links it has now (issue #167): such a Draft says what
    the Transaction is, and Approve leaves its links as they are."""
    if target.mirror_key is None:
        return
    for draft in _changes_waiting(session, target.account_id, target.mirror_key):
        draft.links[:] = _listed_links(target)


def _change_draft(
    target: Transaction,
    purpose: DraftPurpose,
    *,
    amount: Any,
    day: DateObj,
    description: str | None,
    follows: Transaction | None,
    link_id: int,
) -> DraftTransaction:
    """A Draft proposing a change to `target`, in its own Account: the
    Transaction as that Account has it — its Wallets and Category never
    left its ledger — with the amount, date and Description proposed, or,
    for a removal, its own. It lists the definition of every Recurring
    link the Transaction has, in order (issue #167): Approve leaves those
    links and their pins as they are."""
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
        links=_listed_links(target),
        description=description,
        origin=DraftOrigin.MIRROR.value,
        purpose=purpose.value,
        bundle_key=bundle_keys.of_mirror(target.mirror_key),
        mirror_transaction_id=follows.id if follows is not None else None,
        contact_link_id=link_id,
    )


def _follow_pending(
    session: Session, transaction: Transaction, *, moved: bool, described: bool
) -> bool:
    """Bring what is still pending about a Transaction with no other half
    in line with it: the mirror not yet Approved — amount, date and, when
    its shape carries one, the Description — and a removal proposed to
    this very Account, which keeps saying what it would remove."""
    shape = _shape(session, transaction)
    carries_description = shape is not None and shape.with_description
    if not moved and not (described and carries_description):
        return False
    touched = False
    for draft in session.scalars(
        select(DraftTransaction).where(
            DraftTransaction.mirror_transaction_id == transaction.id,
            DraftTransaction.purpose == DraftPurpose.NEW.value,
        )
    ):
        draft.amount = transaction.amount
        draft.date = _day(transaction)
        if carries_description:
            draft.description = transaction.description
        touched = True
    if moved:
        assert transaction.mirror_key is not None
        for draft in _changes_waiting(
            session, transaction.account_id, transaction.mirror_key, DraftPurpose.REMOVAL
        ):
            draft.amount = transaction.amount
            draft.date = _day(transaction)
    return touched


def follow_edit(
    session: Session, transaction: Transaction, *, moved: bool, described: bool
) -> bool:
    """Carry an edit of a mirrored Transaction to the other side (issue
    #158): `moved` when its amount or date changed, `described` when its
    Description did. A mirror still pending is updated in place. In a pair
    the other Account is proposed a replacement of its half — one Draft,
    updated by a further edit and withdrawn when the two halves agree
    again; its half is never touched. The Description is proposed only
    when it was edited and the pair carries one (an Expense on the Contact
    Wallet, a Share: story 49); otherwise the replacement keeps the
    receiver's own. Answers whether anything on the other side changed.
    The caller commits."""
    if not transaction.in_live_pair:
        return False
    key, link_id = transaction.mirror_key, transaction.mirror_link_id
    assert key is not None and link_id is not None  # a live pair has both
    other = _other_half(session, transaction)
    if other is None:
        return _follow_pending(session, transaction, moved=moved, described=described)
    if other.mirror_link_id is None:
        return False
    proposes_description = described and _carries_description(session, transaction, other)
    if not moved and not proposes_description:
        return False
    theirs = _changes_waiting(session, other.account_id, key, DraftPurpose.REPLACEMENT)
    if proposes_description:
        description = transaction.description
    else:
        description = theirs[0].description if theirs else other.description
    if (
        other.amount == transaction.amount
        and _day(other) == _day(transaction)
        and other.description == description
    ):
        # The two halves agree: nothing is left to propose either way.
        stale = theirs + _changes_waiting(
            session, transaction.account_id, key, DraftPurpose.REPLACEMENT
        )
        for draft in stale:
            session.delete(draft)
        return bool(stale)
    if theirs:
        for draft in theirs:
            draft.amount = transaction.amount
            draft.date = _day(transaction)
            draft.description = description
            # The replacement is the other Account's Transaction as it is
            # now: every link it has today, not the ones it had when the
            # first edit was proposed (issue #167).
            draft.links[:] = _listed_links(other)
        return True
    session.add(
        _change_draft(
            other,
            DraftPurpose.REPLACEMENT,
            amount=transaction.amount,
            day=_day(transaction),
            description=description,
            follows=transaction,
            link_id=link_id,
        )
    )
    return True


def follow_delete(session: Session, transaction: Transaction) -> None:
    """Carry the deletion of a mirrored Transaction to the other side
    (issue #158), before it is deleted. A mirror still pending, and a
    replacement that followed it, go with it by themselves (ON DELETE
    CASCADE). In a pair the other Account is proposed the removal of its
    half — only that half: a duplicate of the same expense is another pair
    under another key — which stays until it Approves. What was proposed to
    this Account about the Transaction has nothing left to change. The
    caller deletes and commits. While the link lasts, the key and the link
    are kept for an Undo to believe (`DeletedMirror`)."""
    if transaction.mirror_key is None:
        return
    for draft in _changes_waiting(session, transaction.account_id, transaction.mirror_key):
        session.delete(draft)
    if transaction.mirror_link_id is None:
        return
    session.execute(
        delete(DeletedMirror).where(DeletedMirror.transaction_id == transaction.id)
    )
    session.add(
        DeletedMirror(
            account_id=transaction.account_id,
            transaction_id=transaction.id,
            mirror_key=transaction.mirror_key,
            contact_link_id=transaction.mirror_link_id,
        )
    )
    other = _other_half(session, transaction)
    if other is None or other.mirror_link_id is None:
        return
    session.add(
        _change_draft(
            other,
            DraftPurpose.REMOVAL,
            amount=other.amount,
            day=_day(other),
            description=other.description,
            follows=None,
            link_id=transaction.mirror_link_id,
        )
    )


def edit_by_hand(
    session: Session, account_id: int, transaction: Transaction, *, changes: dict
) -> tuple[Transaction, set[int]]:
    """Apply an edit from the Transaction form — the ledger's own rules —
    and carry it to the other side, in one database transaction. Answers
    the Transaction and the Accounts that saw something change (issue
    #159): none when nothing that travels did."""
    before = (transaction.amount, transaction.date, transaction.description)
    with _one_transaction(session):
        update_transaction(session, account_id, transaction, changes=changes, commit=False)
        if "links" in changes:
            # One's own Drafts only: links never cross Accounts.
            _relist_links(session, transaction)
        touched = follow_edit(
            session,
            transaction,
            moved=(transaction.amount, transaction.date) != before[:2],
            described=transaction.description != before[2],
        )
    session.refresh(transaction)
    return transaction, other_side(session, transaction) if touched else set()


def delete_by_hand(session: Session, transaction: Transaction) -> None:
    """Delete a Transaction from the ledger and carry the deletion to the
    other side of its mirror, in one database transaction."""
    with _one_transaction(session):
        follow_delete(session, transaction)
        delete_transaction(session, transaction, commit=False)


def _restore_tie(session: Session, transaction: Transaction, key: str) -> None:
    """Give a Transaction an Undo has just re-inserted its place in the
    mirror back (issue #158). The other half still there: the two are a
    pair again, and the removal proposed to the other Account is withdrawn.
    No other half — the mirror was still pending, or the removal was
    already Approved: it is proposed again, as when it was first recorded.
    The key is believed only when this very Transaction held it when it was
    deleted, over the link its Contact Wallet still carries (issue #152):
    a key the server never handed out for it, one from under an earlier
    link, or one whose other half is not across this link is ignored — the
    Transaction comes back an ordinary one, proposed to nobody."""
    shape = _shape(session, transaction)
    if shape is None:
        return
    link = contact_link_service.counterpart(session, shape.wallet)
    if link is None:
        return
    deleted = session.scalar(
        select(DeletedMirror).where(
            DeletedMirror.account_id == transaction.account_id,
            DeletedMirror.transaction_id == transaction.id,
            DeletedMirror.mirror_key == key,
            DeletedMirror.contact_link_id == link.link_id,
        )
    )
    if deleted is None:
        return
    session.delete(deleted)
    other = _other_half(session, transaction, key=key)
    if other is None:
        propose(session, transaction, key=key)
        return
    if other.account_id != link.account_id or other.mirror_link_id != link.link_id:
        return
    transaction.mirror_key = key
    transaction.mirror_role = (
        MirrorRole.TWIN.value
        if other.mirror_role == MirrorRole.ORIGIN.value
        else MirrorRole.ORIGIN.value
    )
    transaction.mirror_link_id = link.link_id
    for draft in _changes_waiting(session, other.account_id, key, DraftPurpose.REMOVAL):
        session.delete(draft)
    # Edited on the other side while this one was away: say so.
    follow_edit(session, transaction, moved=True, described=False)


def undo_by_hand(
    session: Session, account_id: int, *, mirror_key: str | None, **fields: Any
) -> Transaction:
    """Undo the deletion of a Transaction (ADR-0031) and, when it was
    mirrored, restore the pair or the pending mirror, in one database
    transaction. `mirror_key` is the key the deleted Transaction carried,
    sent back by the client with the rest of the row."""
    with _one_transaction(session):
        transaction = undo_transaction(session, account_id, commit=False, **fields)
        if mirror_key is not None:
            _restore_tie(session, transaction, mirror_key)
    session.refresh(transaction)
    return transaction


def apply_change(
    session: Session, account_id: int, draft: DraftTransaction
) -> Transaction | None:
    """Apply a replacement or a removal proposed for the Account's half of
    a pair (issue #158), as part of the Approve that removes the Draft. A
    replacement gives the half the proposed amount and date — and the
    Description, where the pair carries one (story 49) — and keeps
    everything else the Account has on it — Category, Geographic Location,
    Recurring link: it is the same Transaction; a removal deletes it. Both
    under the ledger's own rules (a frozen Wallet refuses). Answers the
    Transaction that changed, or None. The caller deletes the Draft and
    commits."""
    key = _pair_key(draft)
    target = _own_half(session, draft)
    changed: Transaction | None = None
    if target is not None and draft.purpose == DraftPurpose.REMOVAL.value:
        delete_transaction(session, target, commit=False)
    elif target is not None:
        assert draft.amount is not None and draft.date is not None
        other = _other_half(session, target)
        changes: dict[str, Any] = {"amount": draft.amount, "date": draft.date.isoformat()}
        if other is not None and _carries_description(session, target, other):
            changes["description"] = draft.description
        update_transaction(session, account_id, target, changes=changes, commit=False)
        changed = target
        # The halves agree now: what this Account had proposed the other
        # way round is settled too.
        if other is not None:
            for stale in _changes_waiting(
                session, other.account_id, key, DraftPurpose.REPLACEMENT
            ):
                session.delete(stale)
    for waiting in _changes_waiting(session, account_id, key):
        if waiting.id != draft.id:
            session.delete(waiting)
    return changed
