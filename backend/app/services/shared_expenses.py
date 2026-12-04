"""Shared Expense rules (issues #153 and #154, ADR-0040). Called by the HTTP
layer; never from tests.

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
the amount, whether they are equal or typed one by one (issue #154).

When a Contact Wallet paid (issue #154) the form asks only for the user's
own Share: Save writes one Expense of it on that Contact Wallet — whose
Balance goes down by it — and nothing else, because what other people owe
the one who paid is not the user's to record (CONTEXT.md).

Each line on a linked Contact Wallet is mirrored before the one commit
(issue #157): the person on the other side gets a Draft Transaction of
what it is for them, and nothing about anyone else in the split.
"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Transaction, TransactionType, Wallet, WalletType
from app.services import mirrors as mirror_service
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


def _typed_shares_or_raise(
    amount: Decimal, my_share: Decimal | None, contact_shares: list[Decimal]
) -> list[Decimal]:
    """The Shares typed one by one, the user's first when there is one:
    refused unless they sum exactly to the amount (CONTEXT.md)."""
    shares = ([] if my_share is None else [my_share]) + contact_shares
    total = sum(shares, Decimal("0.00"))
    if total != amount:
        raise SharedExpenseRuleError(
            "The Shares must sum exactly to the amount",
            code="shared_expense.shares_sum",
            sum=f"{total:.2f}",
            amount=f"{amount:.2f}",
        )
    return shares


def _refuse_frozen(locked: dict[int, Wallet]) -> None:
    """The freeze rule, read under the lock like every Transaction write."""
    if any(wallet.frozen for wallet in locked.values()):
        raise SharedExpenseRuleError("Frozen Wallets are read-only", code="wallet.frozen")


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


def _write_my_share_on_the_payer(
    session: Session,
    account_id: int,
    *,
    share: Decimal,
    date: str,
    description: str | None,
    category_id: int | None,
    paid_by_wallet_id: int,
) -> list[Transaction]:
    """A Contact Wallet paid: one Expense of the user's Share on it
    (ADR-0017 — consumption the contact paid for)."""
    payer = scoping.owned_or_raise(session, Wallet, account_id, paid_by_wallet_id)
    if payer.type != WalletType.CONTACT.value:
        raise SharedExpenseRuleError(
            "Someone else who paid is one of your Contact Wallets",
            code="shared_expense.payer_not_contact",
        )
    _refuse_frozen(lock_wallets(session, payer.id))
    return [
        create_transaction(
            session,
            account_id,
            type=TransactionType.EXPENSE.value,
            amount=share,
            date=date,
            wallet_id=payer.id,
            category_id=category_id,
            description=description,
            commit=False,
        )
    ]


def _write_what_i_paid(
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
    my_share: Decimal | None,
    contact_shares: list[Decimal] | None,
) -> list[Transaction]:
    """The user paid: an Expense for the user's own Share when there is
    one, then a Transfer to each Contact Wallet for theirs."""
    paying = _paying_wallet_or_raise(session, account_id, wallet_id)
    contacts = _contact_wallets_or_raise(session, account_id, contact_wallet_ids)
    if contact_shares is None:
        shares = split_equally(amount, len(contacts) + (1 if include_me else 0))
    else:
        # Typed Shares say by themselves who it was for.
        include_me = my_share is not None
        shares = _typed_shares_or_raise(amount, my_share, contact_shares)
    # Every touched Wallet is locked at once, in ascending id order,
    # before the first line: the lines then lock what is already held,
    # so two Saves over the same Wallets cannot deadlock.
    _refuse_frozen(lock_wallets(session, paying.id, *(wallet.id for wallet in contacts)))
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
    return written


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
    my_share: Decimal | None = None,
    contact_shares: list[Decimal] | None = None,
    paid_by_wallet_id: int | None = None,
) -> list[Transaction]:
    """Write the Transactions of a Shared Expense and return them in the
    form's order. All or nothing: any refusal leaves the ledger untouched.

    **The user paid** (`paid_by_wallet_id` is None): the user's own Expense
    first when the user is one of the people, then one Transfer per Contact
    Wallet. The Shares are equal (`include_me` says whether the user is
    in), or typed one by one when `contact_shares` is given — one per
    Contact Wallet, in order, with `my_share` the user's own, whose
    presence then says whether the user is in. The Category is of the
    user's own Share; with the user not included there is no Expense to
    carry it and it is ignored. Each Transfer is marked as written by the
    form (`Transaction.is_share`), which only mirroring reads.

    **A Contact Wallet paid** (`paid_by_wallet_id`): `amount` is the user's
    own Share and the one Transaction is an Expense of it on that Contact
    Wallet, with the Category; nothing else is read. It carries no mark:
    it is an Expense like one typed by hand.

    Raises `scoping.NotOwned` (→ 403) for a foreign or missing Wallet or
    Category, `SharedExpenseRuleError` and `TransactionRuleError` (→ 422)
    for a broken rule."""
    try:
        if paid_by_wallet_id is not None:
            written = _write_my_share_on_the_payer(
                session,
                account_id,
                share=amount,
                date=date,
                description=description,
                category_id=category_id,
                paid_by_wallet_id=paid_by_wallet_id,
            )
        else:
            written = _write_what_i_paid(
                session,
                account_id,
                amount=amount,
                date=date,
                description=description,
                wallet_id=wallet_id,
                category_id=category_id,
                contact_wallet_ids=contact_wallet_ids,
                include_me=include_me,
                my_share=my_share,
                contact_shares=contact_shares,
            )
        # Each line on a linked Contact Wallet is proposed to the person on
        # the other side, in the same database transaction (issue #157):
        # a Share as an Expense on their Contact Wallet for the user, the
        # Expense on a Contact Wallet that paid as a Transfer to theirs.
        # The user's own Expense touches no Contact Wallet and stays here.
        for transaction in written:
            mirror_service.propose(session, transaction)
        session.commit()
    except Exception:
        session.rollback()
        raise
    for transaction in written:
        session.refresh(transaction)
    return written
