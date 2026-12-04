"""A Shared Expense the Assistant wrote, Approved or Discarded whole (issue
#161, ADR-0040). Its lines are ordinary Draft Transactions sharing a
`bundle_key`, listed by `GET /draft-transactions` like any other; these two
routes act on all of them at once. Approve answers like the Shared Expense
form's Save (`POST /shared-expenses`), because it is that Save. A bundle
that is not the Account's — foreign, missing, already Approved or
Discarded — answers 403 (ADR-0003).
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.change_signal import ChangeSignal
from app.deps import get_session
from app.models import Account
from app.rule_errors import rule_violation
from app.schemas import DraftBundleApprove, SharedExpenseOut
from app.services import draft_bundles as bundle_service
from app.services import mirrors as mirror_service
from app.services import scoping
from app.services.draft_transactions import DraftRuleError
from app.services.shared_expenses import SharedExpenseRuleError
from app.services.transactions import TransactionRuleError
from app.transactions import _transaction_out, _write_warning

router = APIRouter(prefix="/draft-transactions/bundles", tags=["draft-transactions"])

_NOT_FOUND = "Shared Expense, Wallet or Category not found"


@router.post("/{bundle_key}/approve", response_model=SharedExpenseOut, status_code=201)
def approve_draft_bundle(
    bundle_key: str,
    payload: DraftBundleApprove,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> SharedExpenseOut:
    """Approve the bundle whole: the Transactions the Shared Expense form
    would write, every one or none, and the Drafts gone in the same commit.
    The card sends the paying Wallet and the Category chosen once; the
    form, opened after a refusal, sends its payload as `shared_expense`. A
    rule the bundle breaks answers 422 with its code — `draft.
    bundle_incomplete` when the lines cannot say the Shared Expense — and
    leaves every Draft in place. The lines on linked Contact Wallets are
    mirrored only now, exactly as from the form, and those people told."""
    override = (
        payload.shared_expense.model_dump() if payload.shared_expense is not None else None
    )
    try:
        written = bundle_service.approve_bundle(
            session,
            account.id,
            bundle_key,
            wallet_id=payload.wallet_id,
            category_id=payload.category_id,
            override=override,
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=_NOT_FOUND) from None
    except (DraftRuleError, SharedExpenseRuleError, TransactionRuleError) as error:
        raise rule_violation(error) from None
    signal.accounts(
        set().union(
            *(mirror_service.other_side(session, transaction) for transaction in written)
        )
    )
    warning = _write_warning(session, account, written[0])
    return SharedExpenseOut(
        transactions=[
            _transaction_out(session, account, transaction, warning=warning)
            for transaction in written
        ],
        warning=warning,
    )


@router.delete("/{bundle_key}", status_code=204)
def discard_draft_bundle(
    bundle_key: str,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Response:
    """Discard (ADR-0036) every line of the bundle at once; no Undo."""
    try:
        bundle_service.discard_bundle(session, account.id, bundle_key)
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=_NOT_FOUND) from None
    return Response(status_code=204)
