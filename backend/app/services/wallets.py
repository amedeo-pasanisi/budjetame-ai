"""Wallet business rules. Called by the HTTP layer; never from tests.

Every rule from CONTEXT.md that concerns Wallets and Opening Balances lives here:
name uniqueness (case-insensitive, per Account), the Opening Balance Transaction,
the derived Balance (ADR-0001), freezing (ADR-0002), and the delete of a Frozen
Wallet with no history with its undo (ADR-0034).
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import case, func, or_, select, text
from sqlalchemy.orm import Session, aliased

from app.models import (
    GroupMember,
    MemberLink,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import scoping
from app.services.rules import RuleError


class WalletNameTaken(Exception):
    """A Wallet with this name (case-insensitive) already exists for the Account."""


class WalletNotFreezable(Exception):
    """The Wallet's Balance is not exactly €0, so it cannot be frozen (ADR-0002)."""


class FrozenWallet(Exception):
    """A write was attempted on a frozen Wallet (ADR-0002)."""


class ContactWalletOpeningBalance(Exception):
    """Contact Wallets start at €0: money moves in and out only via Transfers."""


class WalletNotDeletable(RuleError):
    """A delete was refused (ADR-0034): the Wallet is active (freeze first) or
    has history — a Transaction references it. The message says which."""


class WalletIdInUse(Exception):
    """An undo's id is already a Wallet of the Account (ADR-0034): the row
    was never deleted, or was already brought back."""


def create_wallet(
    session: Session,
    account_id: int,
    *,
    name: str,
    type: WalletType,
    opening_balance: Decimal = Decimal("0.00"),
) -> Wallet:
    """Create a Wallet, seeding an Opening Balance Transaction when nonzero.
    Contact Wallets start at €0: an Opening Balance would put money into them
    without a Transfer, breaking "money moves only via Transfers" (CONTEXT.md)."""
    if type == WalletType.CONTACT and opening_balance > 0:
        raise ContactWalletOpeningBalance()
    if scoping.name_is_taken(session, Wallet, account_id, name):
        raise WalletNameTaken(name)
    wallet = Wallet(account_id=account_id, name=name, type=type.value)
    session.add(wallet)
    session.flush()
    if opening_balance > 0:
        session.add(
            Transaction(
                account_id=account_id,
                wallet_id=wallet.id,
                type=TransactionType.OPENING_BALANCE.value,
                amount=opening_balance,
            )
        )
    session.commit()
    session.refresh(wallet)
    return wallet


def rename_wallet(session: Session, wallet: Wallet, new_name: str) -> Wallet:
    """Rename a Wallet. The type can never change (no parameter for it), and a
    frozen Wallet is read-only (ADR-0002)."""
    if wallet.frozen:
        raise FrozenWallet()
    if scoping.name_is_taken(
        session, Wallet, wallet.account_id, new_name, exclude_id=wallet.id
    ):
        raise WalletNameTaken(new_name)
    wallet.name = new_name
    session.commit()
    session.refresh(wallet)
    return wallet


def freeze_wallet(session: Session, wallet: Wallet) -> Wallet:
    """Freeze (delete) a Wallet at Balance exactly €0 (ADR-0002). The Wallet and
    its Transactions stay in the database; every write against it is rejected
    afterwards, so its Balance stays €0 and Net Worth is unaffected. Freezing an
    already-frozen Wallet is a no-op (idempotent).

    The Balance check and the flag are set under a row lock on the Wallet, so a
    concurrent Transaction write cannot commit between them and freeze a Wallet
    at a nonzero Balance."""
    locked = session.scalar(
        select(Wallet).where(Wallet.id == wallet.id).with_for_update()
    )
    assert locked is not None
    if wallet_balance(session, locked.account_id, locked.id) != 0:
        raise WalletNotFreezable(
            "Only a Wallet with balance exactly €0.00 can be frozen"
        )
    locked.frozen = True
    session.commit()
    session.refresh(locked)
    return locked


def unfreeze_wallet(session: Session, wallet: Wallet) -> Wallet:
    """Unfreeze a Frozen Wallet, restoring it to active (issue #48). There is
    no balance precondition — a Frozen Wallet's Balance is always exactly €0
    (ADR-0002) — and unfreezing an active Wallet is a no-op, mirroring
    freeze's idempotency."""
    wallet.frozen = False
    session.commit()
    session.refresh(wallet)
    return wallet


def transaction_count(session: Session, wallet: Wallet) -> int:
    """How many Transactions reference the Wallet — as their Wallet, as a
    Transfer source or as a Transfer destination; an Opening Balance counts.
    Zero means the Wallet has no history (ADR-0034)."""
    count = session.scalar(
        select(func.count()).select_from(Transaction).where(
            Transaction.account_id == wallet.account_id,
            or_(
                Transaction.wallet_id == wallet.id,
                Transaction.source_wallet_id == wallet.id,
                Transaction.destination_wallet_id == wallet.id,
            ),
        )
    )
    return int(count or 0)


def stands_for_a_member(session: Session, wallet: Wallet) -> bool:
    """Whether the Wallet is a Member of a Group its Account is in
    (ADR-0038): the Account's link to a Member of a Group where the Account
    claims a Member itself. A link left behind in a Group the Account is no
    longer in does not count."""
    co_member = aliased(GroupMember)
    return (
        session.scalar(
            select(MemberLink.id)
            .join(GroupMember, GroupMember.id == MemberLink.member_id)
            .join(
                co_member,
                (co_member.group_id == GroupMember.group_id)
                & (co_member.account_id == wallet.account_id),
            )
            .where(
                MemberLink.wallet_id == wallet.id,
                MemberLink.account_id == wallet.account_id,
            )
            .limit(1)
        )
        is not None
    )


def delete_wallet(session: Session, wallet: Wallet) -> None:
    """Delete a Frozen Wallet with no history for good (ADR-0034). Only a
    frozen Wallet qualifies — Freeze stays the one action on an active
    Wallet — and only one no Transaction has ever touched: nothing is
    severed, no Balance changes, because there was nothing to change. The
    foreign keys' cascade never fires on real data; it is not relied upon.
    A Contact Wallet that is a Member of a Group the Account is in is never
    deleted, untouched or not (issue #140): the Member would be left
    without its Wallet."""
    if not wallet.frozen:
        raise WalletNotDeletable(
            "Only a frozen wallet can be deleted — freeze it first"
        )
    if stands_for_a_member(session, wallet):
        raise WalletNotDeletable(
            "This wallet stands for a Member of a Group",
            code="wallet.stands_for_member",
        )
    count = transaction_count(session, wallet)
    if count > 0:
        raise WalletNotDeletable(
            f"This wallet has {count} transaction{'s' if count != 1 else ''}"
        )
    session.delete(wallet)
    session.commit()


def undo_delete_wallet(
    session: Session,
    account_id: int,
    *,
    wallet_id: int,
    name: str,
    type: WalletType,
    created_at: datetime,
) -> Wallet:
    """Re-insert a deleted Wallet with its original id, still frozen
    (ADR-0034, mirroring the Transaction undo of ADR-0031). The replay is
    safe because the delete's preconditions guarantee nothing referenced the
    row. The one domain failure is a name taken in the meantime; an id now
    held by another Account is foreign (`scoping.NotOwned`), one held by the
    caller means there is nothing to undo. The Postgres sequence is re-synced
    afterwards so later auto-generated ids never collide."""
    existing = session.get(Wallet, wallet_id)
    if existing is not None:
        if existing.account_id != account_id:
            raise scoping.NotOwned()
        raise WalletIdInUse()
    if scoping.name_is_taken(session, Wallet, account_id, name):
        raise WalletNameTaken(name)
    wallet = Wallet(
        id=wallet_id,
        account_id=account_id,
        name=name,
        type=type.value,
        frozen=True,
        created_at=created_at,
    )
    session.add(wallet)
    session.flush()
    session.execute(
        text(
            "SELECT setval(pg_get_serial_sequence('wallets', 'id'), "
            "COALESCE((SELECT MAX(id) FROM wallets), 1))"
        )
    )
    session.commit()
    session.refresh(wallet)
    return wallet


def _balance_ledger(account_id: int):
    """The derived-Balance ledger (ADR-0001): one row per (wallet, signed
    amount). Regular rows contribute through `wallet_id` (Expense subtracts,
    Income and Opening Balance add); a Transfer expands into two legs — its
    Source subtracts and its Destination adds — so Net Worth never changes."""
    regular = select(
        Transaction.wallet_id.label("wallet_id"),
        case(
            (Transaction.type == TransactionType.EXPENSE.value, -Transaction.amount),
            else_=Transaction.amount,
        ).label("amount"),
    ).where(
        Transaction.account_id == account_id,
        Transaction.type != TransactionType.TRANSFER.value,
    )
    source_leg = select(
        Transaction.source_wallet_id.label("wallet_id"),
        (-Transaction.amount).label("amount"),
    ).where(
        Transaction.account_id == account_id,
        Transaction.type == TransactionType.TRANSFER.value,
    )
    destination_leg = select(
        Transaction.destination_wallet_id.label("wallet_id"),
        Transaction.amount.label("amount"),
    ).where(
        Transaction.account_id == account_id,
        Transaction.type == TransactionType.TRANSFER.value,
    )
    return regular.union_all(source_leg, destination_leg).subquery()


def wallet_balances(session: Session, account_id: int) -> dict[int, Decimal]:
    """Map every Wallet id of the Account to its derived Balance (ADR-0001)."""
    ledger = _balance_ledger(account_id)
    rows = session.execute(
        select(
            ledger.c.wallet_id,
            func.coalesce(func.sum(ledger.c.amount), Decimal("0.00")),
        ).group_by(ledger.c.wallet_id)
    ).all()
    return {wallet_id: Decimal(amount) for wallet_id, amount in rows}


def wallet_balance(session: Session, account_id: int, wallet_id: int) -> Decimal:
    """The derived Balance of one Wallet, read at call time."""
    ledger = _balance_ledger(account_id)
    amount = session.scalar(
        select(func.coalesce(func.sum(ledger.c.amount), Decimal("0.00"))).where(
            ledger.c.wallet_id == wallet_id
        )
    )
    return Decimal(amount)

