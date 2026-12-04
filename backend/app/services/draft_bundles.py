"""A Shared Expense the Assistant wrote, as one bundle of Draft Transactions
(issue #161, ADR-0040). Called by the Assistant's tools and the HTTP layer;
never from tests.

There is no Draft Shared Expense: the Assistant writes the ordinary Draft
Transactions the Shared Expense form would write — the user's own Share as
an Expense on the paying Wallet plus a Transfer from it to each Contact
Wallet, or, when a Contact Wallet paid, one Expense of the user's Share on
it — all with origin `assistant` and one `bundle_key`
(`bundle_keys.new_shared_expense`). The Shares are worked out by the form's
own rule (`shared_expenses.split_equally`) or typed, and stored as the
lines' amounts.

The bundle is Approved whole, never in part (CONTEXT.md): Approve reads the
lines back as the Shared Expense they describe — with the paying Wallet and
the Category chosen once — and hands it to `write_shared_expense`, the
form's own Save, in the same database transaction that deletes the Drafts.
So every rule, the mirroring of the lines on linked Contact Wallets and the
all-or-nothing commit are the form's, and nothing is mirrored before it. A
bundle that cannot be read back as a Shared Expense (a line missing its
amount, date or Contact Wallet) is `draft.bundle_incomplete`: the client
then opens the Shared Expense form pre-filled, and that form's payload
comes back here as `override`. Discard removes every line at once.
"""

from datetime import date as DateObj
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    DraftOrigin,
    DraftTransaction,
    Transaction,
    TransactionType,
    Wallet,
    WalletType,
)
from app.services import bundle_keys
from app.services.draft_transactions import DraftRuleError
from app.services.scoping import NotOwned
from app.services.shared_expenses import SharedExpense, lines_of, write_shared_expense


def bundle_drafts(session: Session, account_id: int, bundle_key: str) -> list[DraftTransaction]:
    """The lines of one of the Account's Assistant bundles, in the order
    they were written (the form's: the user's Expense first). `NotOwned`
    when there is none — foreign, missing or already Approved alike
    (ADR-0003)."""
    if not bundle_keys.is_shared_expense(bundle_key):
        raise NotOwned()
    drafts = list(
        session.scalars(
            select(DraftTransaction)
            .where(
                DraftTransaction.account_id == account_id,
                DraftTransaction.bundle_key == bundle_key,
                DraftTransaction.origin == DraftOrigin.ASSISTANT.value,
            )
            .order_by(DraftTransaction.id.asc())
        ).all()
    )
    if not drafts:
        raise NotOwned()
    return drafts


def write_bundle(
    session: Session,
    account_id: int,
    expense: SharedExpense,
    *,
    bundle_key: str | None,
) -> tuple[str, list[DraftTransaction]]:
    """Write the lines of a Shared Expense (`shared_expenses.lines_of`, the
    form's own) as one bundle and commit; with `bundle_key`, the bundle's
    previous lines are replaced (a correction rewrites the whole Shared
    Expense: its Shares depend on every field). A line keeps what is still
    unknown — the amount, a person — as null. The caller has checked the
    ids. `SharedExpenseRuleError` when the amount cannot give everyone a
    cent."""
    lines = lines_of(expense)
    day = None if expense.date is None else DateObj.fromisoformat(expense.date)
    if bundle_key is None:
        bundle_key = bundle_keys.new_shared_expense()
    else:
        for old in bundle_drafts(session, account_id, bundle_key):
            session.delete(old)
        session.flush()
    drafts = [
        DraftTransaction(
            account_id=account_id,
            date=day,
            description=expense.description,
            bundle_key=bundle_key,
            origin=DraftOrigin.ASSISTANT.value,
            type=line.type.value,
            amount=line.amount,
            wallet_id=line.wallet_id,
            source_wallet_id=line.source_wallet_id,
            destination_wallet_id=line.destination_wallet_id,
            category_id=line.category_id,
        )
        for line in lines
    ]
    session.add_all(drafts)
    session.commit()
    for draft in drafts:
        session.refresh(draft)
    return bundle_key, drafts


def discard_bundle(session: Session, account_id: int, bundle_key: str) -> None:
    """Discard (ADR-0036) the whole bundle: every line goes, nothing is
    created, and there is no Undo."""
    for draft in bundle_drafts(session, account_id, bundle_key):
        session.delete(draft)
    session.commit()


def _incomplete() -> DraftRuleError:
    return DraftRuleError(
        "This Shared Expense is missing an amount, a date or a Contact Wallet: "
        "complete it in the Shared Expense form",
        code="draft.bundle_incomplete",
    )


def shared_expense_of(
    session: Session,
    drafts: list[DraftTransaction],
    *,
    wallet_id: int | None,
    category_id: int | None,
) -> SharedExpense:
    """The lines read back as the Shared Expense they describe — the way
    back from `shared_expenses.lines_of`: the paying Wallet and the
    Category chosen once on the card win over what the lines carry. The
    Shares are given as typed, which is exactly what the lines hold.
    `DraftRuleError` (`draft.bundle_incomplete`) when the lines cannot say
    it."""
    first = drafts[0]
    if any(d.amount is None or d.date is None for d in drafts) or any(
        d.date != first.date for d in drafts
    ):
        raise _incomplete()
    assert first.date is not None
    transfers = [d for d in drafts if d.type == TransactionType.TRANSFER.value]
    expenses = [d for d in drafts if d.type == TransactionType.EXPENSE.value]
    if len(transfers) + len(expenses) != len(drafts) or len(expenses) > 1:
        raise _incomplete()
    date, description = first.date.isoformat(), first.description
    if not transfers:
        expense = expenses[0]
        payer = session.get(Wallet, expense.wallet_id) if expense.wallet_id is not None else None
        if payer is None or payer.type != WalletType.CONTACT.value:
            raise _incomplete()
        return SharedExpense(
            amount=expense.amount,
            date=date,
            description=description,
            category_id=category_id if category_id is not None else expense.category_id,
            paid_by_wallet_id=payer.id,
        )
    if any(t.destination_wallet_id is None for t in transfers):
        raise _incomplete()
    mine = expenses[0] if expenses else None
    paying = wallet_id
    if paying is None:
        paying = mine.wallet_id if mine is not None else transfers[0].source_wallet_id
    contact_shares = tuple(t.amount for t in transfers if t.amount is not None)
    my_share = mine.amount if mine is not None else None
    return SharedExpense(
        amount=sum(contact_shares, my_share or Decimal("0.00")),
        date=date,
        description=description,
        wallet_id=paying,
        category_id=(
            category_id if category_id is not None else (mine.category_id if mine else None)
        ),
        contact_wallet_ids=tuple(t.destination_wallet_id for t in transfers),
        include_me=mine is not None,
        my_share=my_share,
        contact_shares=contact_shares,
    )


def approve_bundle(
    session: Session,
    account_id: int,
    bundle_key: str,
    *,
    wallet_id: int | None = None,
    category_id: int | None = None,
    override: SharedExpense | None = None,
) -> list[Transaction]:
    """Approve the bundle whole: the Transactions the Shared Expense form
    would write for it, through its own Save, and the Drafts deleted in
    the same commit — every Transaction or none, the Drafts staying on any
    refusal. `override` is the Shared Expense form's payload after a
    refused one-tap Approve, used in place of the lines. Raises what
    `write_shared_expense` raises, `NotOwned` for no such bundle and
    `DraftRuleError` for one that cannot be read back."""
    drafts = bundle_drafts(session, account_id, bundle_key)
    expense = (
        override
        if override is not None
        else shared_expense_of(session, drafts, wallet_id=wallet_id, category_id=category_id)
    )
    for draft in drafts:
        session.delete(draft)
    try:
        session.flush()
    except Exception:
        session.rollback()
        raise
    # `write_shared_expense` commits the deletes with the Transactions, or
    # rolls both back.
    return write_shared_expense(session, account_id, expense)

