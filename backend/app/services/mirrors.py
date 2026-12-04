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
"""

from dataclasses import dataclass
from datetime import date as DateObj
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_rome_day
from app.models import (
    DraftOrigin,
    DraftPurpose,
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
from app.services.transactions import create_transaction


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


def propose(session: Session, transaction: Transaction) -> None:
    """Propose the mirror of a Transaction its Account has just recorded,
    if it is on a Contact Wallet that carries a Contact link. A Transaction
    that already belongs to a pair is never mirrored: that is what keeps an
    Approved mirror from being mirrored back. The caller commits."""
    if transaction.mirror_key is not None:
        return
    shape = _shape(session, transaction)
    if shape is None:
        return
    other = contact_link_service.counterpart(session, shape.wallet)
    if other is None:
        return
    session.flush()  # the Draft points at the Transaction's id
    transaction.mirror_key = uuid4().hex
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


def fixed_fields(session: Session, draft: DraftTransaction) -> tuple[str, ...]:
    """What the receiver of a mirrored Draft cannot change: it is a
    Transfer of that amount on that day with that person. The Wallet of
    their own, the Description and the Recurring link are theirs. A Share
    (issue #157) is an Expense of that amount on that day on the Contact
    Wallet; its Category is theirs."""
    slot = contact_slot(session, draft)
    fixed = ("type", "amount", "date", "wallet_id")
    return fixed if slot in fixed else (*fixed, slot)


@dataclass(frozen=True)
class MirrorView:
    """What a mirrored Draft says about itself to its receiver: who
    recorded the Transaction it mirrors — the name the receiver knows them
    under, never an Account (ADR-0040) — and which of its two Wallet fields
    is the receiver's own to pick: none on a Share, an Expense on the
    Contact Wallet (issue #157)."""

    recorded_by: str | None
    own_wallet_field: MirrorWalletField | None


def views(session: Session, drafts: list[DraftTransaction]) -> dict[int, MirrorView]:
    """The `MirrorView` of each mirrored Draft among `drafts`, by Draft id."""
    found: dict[int, MirrorView] = {}
    for draft in drafts:
        if not is_mirror(draft):
            continue
        wallet = contact_link_service.wallet_on(
            session, draft.contact_link_id, draft.account_id
        )
        other = (
            contact_link_service.counterpart(session, wallet)
            if wallet is not None
            else None
        )
        slot = contact_slot(session, draft)
        found[draft.id] = MirrorView(
            recorded_by=other.name if other is not None else None,
            own_wallet_field=None if slot == "wallet_id" else _other_slot(slot),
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


def state_of(session: Session, transaction: Transaction) -> MirrorState | None:
    """What an Account may see of the other side of a Transaction it
    recorded on a linked Contact Wallet: whether it is still a Draft
    (`pending`) or a Transaction (`approved`). None for every other
    Transaction, for a twin, and once the link is gone."""
    if (
        transaction.mirror_key is None
        or transaction.mirror_link_id is None
        or transaction.mirror_role != MirrorRole.ORIGIN.value
    ):
        return None
    pending = session.scalar(
        select(DraftTransaction.id)
        .where(
            DraftTransaction.mirror_transaction_id == transaction.id,
            DraftTransaction.purpose == DraftPurpose.NEW.value,
        )
        .limit(1)
    )
    if pending is not None:
        return "pending"
    twin = session.scalar(
        select(Transaction.id)
        .where(
            Transaction.mirror_key == transaction.mirror_key,
            Transaction.account_id != transaction.account_id,
        )
        .limit(1)
    )
    return "approved" if twin is not None else None


def other_side(session: Session, transaction: Transaction) -> set[int]:
    """The Account on the other side of a Transaction's mirror, to signal
    after a write to it (issue #159): the one holding the pending Draft
    that mirrors it, or the other half of its pair. Empty for a Transaction
    in no pair, and once the link is gone."""
    if transaction.mirror_key is None or transaction.mirror_link_id is None:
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
