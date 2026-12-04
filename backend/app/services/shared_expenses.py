"""Shared Expense rules (issue #153, ADR-0040). Called by the HTTP layer;
never from tests.

A Shared Expense is a way of entering, not a thing that is stored: the form
gives a date, an amount, a Description, the Wallet the user paid with, the
Contact Wallets it was also for and whether the user is included. Saving it
writes ordinary Transactions in one database transaction — an Expense for
the user's own Share on the paying Wallet, with the user's Category, and a
Transfer from the paying Wallet to each Contact Wallet for theirs — and
afterwards nothing ties them together. Each line goes through
`create_transaction`, so a Shared Expense is no way around a Transaction
rule.

The split is worked out here and nowhere else on the server: in integer
cents, stored in the ledger's own representation; the Shares always sum to
the amount.
"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Transaction, TransactionType, Wallet, WalletType
from app.services import scoping
from app.services.rules import RuleError
from app.services.transactions import create_transaction, lock_wallets

_CENT = Decimal("0.01")


class SharedExpenseRuleError(RuleError):
    """A Shared Expense rule rejects the Save; maps to 422 with the message
    and the rule's code."""


def split_equally(amount: Decimal, people: int) -> list[Decimal]:
    """The equal Shares of `amount` among `people`, in the order the form
    lists them: each floored to the cent, the leftover cents one each from
    the first on, so they always sum to the amount (CONTEXT.md). Refused
    when there is not a cent for everyone."""
    cents = int(amount / _CENT)
    if cents < people:
        raise SharedExpenseRuleError(
            "The amount is too small to give everyone a cent",
            code="shared_expense.amount_too_small",
        )
    base, rest = divmod(cents, people)
    return [(base + (1 if index < rest else 0)) * _CENT for index in range(people)]


def _contact_wallets_or_raise(
    session: Session, account_id: int, wallet_ids: list[int]
) -> list[Wallet]:
    """The ticked Wallets, in the form's order: the Account's own (403
    otherwise, ADR-0003), Contact Wallets, none Frozen."""
    if not wallet_ids:
        raise SharedExpenseRuleError(
            "Choose at least one Contact Wallet it was also for",
            code="shared_expense.no_contacts",
        )
    wallets = [
        scoping.owned_or_raise(session, Wallet, account_id, wallet_id)
        for wallet_id in wallet_ids
    ]
    for wallet in wallets:
        if wallet.type != WalletType.CONTACT.value:
            raise SharedExpenseRuleError(
                "A Shared Expense is split with Contact Wallets only",
                code="shared_expense.not_a_contact",
            )
    return wallets


def _paying_wallet_or_raise(
    session: Session, account_id: int, wallet_id: int | None
) -> Wallet:
    if wallet_id is None:
        raise SharedExpenseRuleError(
            "Choose the Wallet you paid with", code="paying_wallet.missing"
        )
    paying = scoping.owned_or_raise(session, Wallet, account_id, wallet_id)
    if paying.type == WalletType.CONTACT.value:
        raise SharedExpenseRuleError(
            "The paying Wallet must be one of your own, not a Contact Wallet",
            code="paying_wallet.contact",
        )
    return paying


def write_shared_expense(
    session: Session,
    account_id: int,
    *,
    amount: Decimal,
    date: str,
    description: str | None,
    wallet_id: int | None,
    category_id: int | None,
    contact_wallet_ids: list[int],
    include_me: bool,
) -> list[Transaction]:
    """Write the Transactions of a Shared Expense the user paid, split
    equally, and return them in the form's order: the user's own Expense
    first when the user is included, then one Transfer per Contact Wallet.
    All or nothing: any refusal leaves the ledger untouched.

    The Category is of the user's own Share; with the user not included
    there is no Expense to carry it and it is ignored. Each Transfer is
    marked as written by the form (`Transaction.is_share`), which only
    mirroring reads.

    Raises `scoping.NotOwned` (→ 403) for a foreign or missing Wallet or
    Category, `SharedExpenseRuleError` and `TransactionRuleError` (→ 422)
    for a broken rule."""
    try:
        paying = _paying_wallet_or_raise(session, account_id, wallet_id)
        contacts = _contact_wallets_or_raise(session, account_id, contact_wallet_ids)
        shares = split_equally(amount, len(contacts) + (1 if include_me else 0))
        # Every touched Wallet is locked at once, in ascending id order,
        # before the first line: the lines then lock what is already held,
        # so two Saves over the same Wallets cannot deadlock. The freeze
        # rule is read under the lock, like every Transaction write.
        locked = lock_wallets(session, paying.id, *(wallet.id for wallet in contacts))
        if any(wallet.frozen for wallet in locked.values()):
            raise SharedExpenseRuleError(
                "Frozen Wallets are read-only", code="wallet.frozen"
            )
        written: list[Transaction] = []
        if include_me:
            written.append(
                create_transaction(
                    session,
                    account_id,
                    type=TransactionType.EXPENSE.value,
                    amount=shares[0],
                    date=date,
                    wallet_id=paying.id,
                    category_id=category_id,
                    description=description,
                    commit=False,
                )
            )
        for contact, share in zip(contacts, shares[len(written) :]):
            transfer = create_transaction(
                session,
                account_id,
                type=TransactionType.TRANSFER.value,
                amount=share,
                date=date,
                source_wallet_id=paying.id,
                destination_wallet_id=contact.id,
                description=description,
                commit=False,
            )
            transfer.is_share = True
            written.append(transfer)
        session.commit()
    except Exception:
        session.rollback()
        raise
    for transaction in written:
        session.refresh(transaction)
    return written
