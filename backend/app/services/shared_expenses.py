"""Shared Expense rules (issues #153 and #154, ADR-0040). Called by the HTTP
layer, the Assistant's bundles (issue #161) and the Assistant; never from
tests.

A Shared Expense is a way of entering, not a thing that is stored: the form
gives a date, an amount, a Description, the Wallet the user paid with, the
Contact Wallets it was also for and whether the user is included. Saving it
writes ordinary Transactions in one database transaction — an Expense for
the user's own Share on the paying Wallet, with the user's Category, and a
Transfer from the paying Wallet to each Contact Wallet for theirs — and
afterwards nothing ties them together. Each line goes through
`create_transaction`, so a Shared Expense is no way around a Transaction
rule.

What the form says travels as one value, `SharedExpense`, from the form's
endpoint, from a bundle of Draft Transactions the Assistant wrote and from
the Assistant's tool; `lines_of` is the one place that turns it into the
lines it writes — Transactions on Save, Draft Transactions for a bundle.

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

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Transaction, TransactionType, Wallet, WalletType
from app.services import mirrors as mirror_service
from app.services import scoping
from app.services.rules import RuleError
from app.services.transactions import (
    create_transaction,
    ensure_wallet_writable,
    lock_wallets,
)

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


@dataclass(frozen=True)
class SharedExpense:
    """One Shared Expense as the form says it — or as a bundle of Draft
    Transactions the Assistant wrote says it, where the amount, the date and
    a person may still be unknown (None).

    **The user paid** (`paid_by_wallet_id` None): `wallet_id` is the Wallet
    paid with, `contact_wallet_ids` the people it was also for, in the
    form's order. The Shares are equal (`include_me` says whether the user
    is in), or typed one by one when `contact_shares` is given — one per
    Contact Wallet, in order, with `my_share` the user's own, whose presence
    then says whether the user is in. The Category is of the user's own
    Share.

    **A Contact Wallet paid** (`paid_by_wallet_id`): the user's own Share is
    `my_share`, or else the equal part of `amount` among the payer and
    `contact_wallet_ids` (the others it was for); from the form, which
    sends no one else, that is the whole `amount`."""

    amount: Decimal | None
    date: str | None
    description: str | None = None
    wallet_id: int | None = None
    category_id: int | None = None
    contact_wallet_ids: tuple[int | None, ...] = ()
    include_me: bool = True
    my_share: Decimal | None = None
    contact_shares: tuple[Decimal, ...] | None = None
    paid_by_wallet_id: int | None = None

    @property
    def includes_me(self) -> bool:
        """Whether the user is one of the people with a Share: typed Shares
        say it by themselves."""
        if self.contact_shares is not None:
            return self.my_share is not None
        return self.include_me

    def shares(self) -> list[Decimal | None]:
        """The Shares in the form's order — the user's first when in — or,
        when a Contact Wallet paid, the user's one Share. Unknown (None)
        while the amount is. `SharedExpenseRuleError` when there is not a
        cent for everyone or typed Shares do not sum to a known amount."""
        if self.paid_by_wallet_id is not None:
            if self.my_share is not None:
                return [self.my_share]
            if self.amount is None:
                return [None]
            return [split_equally(self.amount, 1 + len(self.contact_wallet_ids))[0]]
        if self.contact_shares is not None:
            typed = ([] if self.my_share is None else [self.my_share]) + list(
                self.contact_shares
            )
            total = sum(typed, Decimal("0.00"))
            if self.amount is not None and total != self.amount:
                raise SharedExpenseRuleError(
                    "The Shares must sum exactly to the amount",
                    code="shared_expense.shares_sum",
                    sum=f"{total:.2f}",
                    amount=f"{self.amount:.2f}",
                )
            return list(typed)
        people = len(self.contact_wallet_ids) + (1 if self.include_me else 0)
        if self.amount is None:
            return [None] * people
        return list(split_equally(self.amount, people))


@dataclass(frozen=True)
class Line:
    """One line a Shared Expense writes, beside its date and Description:
    a Transaction on Save, a Draft Transaction in a bundle. `is_share` marks
    a Transfer to a Contact Wallet for that person's Share, which only
    mirroring reads (issue #157)."""

    type: TransactionType
    amount: Decimal | None
    wallet_id: int | None = None
    source_wallet_id: int | None = None
    destination_wallet_id: int | None = None
    category_id: int | None = None
    is_share: bool = False


def lines_of(expense: SharedExpense) -> list[Line]:
    """The lines of a Shared Expense, in the form's order: when the user
    paid, the user's own Expense on the paying Wallet when the user is in,
    then a Transfer from it to each Contact Wallet; when a Contact Wallet
    paid, one Expense of the user's Share on it. Raises what `shares`
    raises."""
    shares = expense.shares()
    if expense.paid_by_wallet_id is not None:
        return [
            Line(
                TransactionType.EXPENSE,
                shares[0],
                wallet_id=expense.paid_by_wallet_id,
                category_id=expense.category_id,
            )
        ]
    lines: list[Line] = []
    if expense.includes_me:
        lines.append(
            Line(
                TransactionType.EXPENSE,
                shares[0],
                wallet_id=expense.wallet_id,
                category_id=expense.category_id,
            )
        )
    for contact_id, share in zip(expense.contact_wallet_ids, shares[len(lines) :]):
        lines.append(
            Line(
                TransactionType.TRANSFER,
                share,
                source_wallet_id=expense.wallet_id,
                destination_wallet_id=contact_id,
                is_share=True,
            )
        )
    return lines


def _contact_wallets_or_raise(
    session: Session, account_id: int, wallet_ids: tuple[int | None, ...]
) -> list[Wallet]:
    """The ticked Wallets, in the form's order: the Account's own (403
    otherwise, ADR-0003), Contact Wallets."""
    if not wallet_ids:
        raise SharedExpenseRuleError(
            "Choose at least one Contact Wallet it was also for",
            code="shared_expense.no_contacts",
        )
    wallets = []
    for wallet_id in wallet_ids:
        assert wallet_id is not None  # a Shared Expense to save names everyone
        wallets.append(scoping.owned_or_raise(session, Wallet, account_id, wallet_id))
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


def _check_payer(session: Session, account_id: int, expense: SharedExpense) -> list[int]:
    """The Wallets a Save touches, once the rules about who paid and who
    it was for hold: a Contact Wallet that paid (ADR-0017 — consumption the
    contact paid for), or the user's own paying Wallet and the Contact
    Wallets ticked."""
    if expense.paid_by_wallet_id is not None:
        payer = scoping.owned_or_raise(
            session, Wallet, account_id, expense.paid_by_wallet_id
        )
        if payer.type != WalletType.CONTACT.value:
            raise SharedExpenseRuleError(
                "Someone else who paid is one of your Contact Wallets",
                code="shared_expense.payer_not_contact",
            )
        return [payer.id]
    paying = _paying_wallet_or_raise(session, account_id, expense.wallet_id)
    contacts = _contact_wallets_or_raise(session, account_id, expense.contact_wallet_ids)
    return [paying.id, *(wallet.id for wallet in contacts)]


def _write_lines(
    session: Session, account_id: int, expense: SharedExpense
) -> list[Transaction]:
    touched = _check_payer(session, account_id, expense)
    lines = lines_of(expense)
    # Every touched Wallet is locked at once, in ascending id order, before
    # the first line, under the freeze rule of every Transaction write: the
    # lines then lock what is already held, so two Saves over the same
    # Wallets cannot deadlock.
    for wallet in lock_wallets(session, *touched).values():
        ensure_wallet_writable(wallet)
    assert expense.date is not None  # a Shared Expense to save has a date
    written: list[Transaction] = []
    for line in lines:
        assert line.amount is not None  # and an amount
        transaction = create_transaction(
            session,
            account_id,
            type=line.type.value,
            amount=line.amount,
            date=expense.date,
            wallet_id=line.wallet_id,
            source_wallet_id=line.source_wallet_id,
            destination_wallet_id=line.destination_wallet_id,
            category_id=line.category_id,
            description=expense.description,
            commit=False,
        )
        transaction.is_share = line.is_share
        written.append(transaction)
    return written


def write_shared_expense(
    session: Session, account_id: int, expense: SharedExpense
) -> list[Transaction]:
    """Write the Transactions of a Shared Expense and return them in the
    form's order (`lines_of`). All or nothing: any refusal leaves the ledger
    untouched. With the user not included there is no Expense to carry the
    Category and it is ignored. Each Transfer is marked as a Share
    (`Transaction.is_share`); the Expense on a Contact Wallet that paid
    carries no mark: it is an Expense like one typed by hand.

    Raises `scoping.NotOwned` (→ 403) for a foreign or missing Wallet or
    Category, `SharedExpenseRuleError` and `TransactionRuleError` (→ 422)
    for a broken rule."""
    try:
        written = _write_lines(session, account_id, expense)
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
