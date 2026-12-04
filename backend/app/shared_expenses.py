"""The Shared Expense form's endpoint (issue #153, ADR-0040). There is no
Shared Expense to read, edit or delete afterwards: Save writes ordinary
Transactions, each then corrected like any other through `/transactions`.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.change_signal import ChangeSignal
from app.deps import get_session
from app.models import Account, Transaction
from app.rule_errors import rule_violation
from app.schemas import SharedExpenseCreate, SharedExpenseOut
from app.services import mirrors as mirror_service
from app.services import scoping
from app.services import shared_expenses as shared_expense_service
from app.services.shared_expenses import SharedExpense
from app.services.transactions import TransactionRuleError
from app.transactions import _transaction_out, _write_warning

router = APIRouter(prefix="/shared-expenses", tags=["shared-expenses"])


@router.post("", response_model=SharedExpenseOut, status_code=201)
def save_shared_expense(
    payload: SharedExpenseCreate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> SharedExpenseOut:
    """Write the Transactions of a Shared Expense — the user paid, or a
    Contact Wallet did (issue #154) — in one database transaction, and
    answer with them and the warning the Transaction endpoint gives (a
    Cash Wallet left negative). A foreign or
    missing Wallet or Category answers 403 (ADR-0003); a broken rule 422,
    with its code where the form's rules name themselves. Each line on a
    linked Contact Wallet is proposed to the person on the other side as a
    Draft Transaction (issue #157), and that Account is signalled."""
    try:
        written = shared_expense_service.write_shared_expense(
            session, account.id, shared_expense_from(payload)
        )
    except scoping.NotOwned:
        raise HTTPException(
            status_code=403, detail="Wallet or Category not found"
        ) from None
    except (shared_expense_service.SharedExpenseRuleError, TransactionRuleError) as error:
        raise rule_violation(error) from None
    return written_out(session, account, signal, written)


def shared_expense_from(payload: SharedExpenseCreate) -> SharedExpense:
    """The form's payload as the one value a Shared Expense travels as."""
    return SharedExpense(
        amount=payload.amount,
        date=payload.date,
        description=payload.description,
        wallet_id=payload.wallet_id,
        category_id=payload.category_id,
        contact_wallet_ids=tuple(payload.contact_wallet_ids),
        include_me=payload.include_me,
        my_share=payload.my_share,
        contact_shares=(
            tuple(payload.contact_shares) if payload.contact_shares is not None else None
        ),
        paid_by_wallet_id=payload.paid_by_wallet_id,
    )


def written_out(
    session: Session, account: Account, signal: ChangeSignal, written: list[Transaction]
) -> SharedExpenseOut:
    """The answer to a Save of a Shared Expense — from the form or from a
    bundle the Assistant wrote (issue #161) — once it has committed.
    Whoever received a mirrored line is told (issues #157, #159): the
    person behind each linked Contact Wallet ticked, or behind the one that
    paid; an unlinked Contact Wallet concerns nobody else."""
    signal.accounts(
        set().union(
            *(mirror_service.other_side(session, transaction) for transaction in written)
        )
    )
    # Every line left the one paying Wallet, so the write has one warning;
    # a Contact Wallet that paid is no Cash Wallet and never warns.
    warning = _write_warning(session, account, written[0])
    return SharedExpenseOut(
        transactions=[
            _transaction_out(session, account, transaction, warning=warning)
            for transaction in written
        ],
        warning=warning,
    )
