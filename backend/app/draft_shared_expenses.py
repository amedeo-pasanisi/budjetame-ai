"""Draft Shared Expenses endpoints (issue #149, ADR-0036/0039): what the
Account's Assistant wrote for a Group and nobody else has seen. List feeds
the pinned block above the ledger, beside the Draft Transactions; patch
corrects fields; delete is Discard; approve enters the Draft into its
Group through the Shared Expense form's own rules and removes it in the
same step, taking the form's payload as an optional override.

There is no create: only the Assistant's tool writes one. List, patch and
Discard touch the author's own data and signal nobody; Approve changes the
Group and signals it (issue #148). Foreign or missing answers 403
(ADR-0003, ADR-0037), a broken rule 422 with the message as `detail`."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.change_signal import ChangeSignal
from app.deps import get_session
from app.groups import _group_out
from app.models import Account, DraftSharedExpense
from app.schemas import (
    DraftSharedExpenseApprove,
    DraftSharedExpenseOut,
    DraftSharedExpenseWrite,
    GroupOut,
    ShareOut,
)
from app.services import draft_shared_expenses as draft_service
from app.services import groups as group_service
from app.services import scoping
from app.services.shared_expenses import SharedExpenseRuleError
from app.services.transactions import TransactionRuleError

router = APIRouter(prefix="/draft-shared-expenses", tags=["draft-shared-expenses"])

_REFERENCE_NOT_FOUND = "Group, Member, Wallet or Category not found"


def _owned_draft_or_403(
    session: Session, account: Account, draft_id: int
) -> DraftSharedExpense:
    try:
        return scoping.owned_or_raise(
            session, DraftSharedExpense, account.id, draft_id
        )
    except scoping.NotOwned:
        raise HTTPException(
            status_code=403, detail="Draft shared expense not found"
        ) from None


def _draft_out(view: draft_service.DraftSharedExpenseView) -> DraftSharedExpenseOut:
    draft = view.draft
    return DraftSharedExpenseOut(
        id=draft.id,
        group_id=view.group.id if view.group is not None else None,
        group_name=view.group.name if view.group is not None else None,
        date=draft.date.isoformat() if draft.date is not None else None,
        amount=draft.amount,
        description=draft.description,
        payer_member_id=view.payer.id if view.payer is not None else None,
        payer_name=view.payer.name if view.payer is not None else None,
        member_ids=[member.id for member, _ in view.shares] if view.shares else None,
        member_names=(
            [member.name for member, _ in view.shares] if view.shares else None
        ),
        shares=(
            [
                ShareOut(member_id=member.id, amount=amount)
                for member, amount in view.shares
                if amount is not None
            ]
            if view.typed
            else None
        ),
        wallet_id=draft.wallet_id,
        category_id=draft.category_id,
        created_at=draft.created_at,
    )


@router.get("", response_model=list[DraftSharedExpenseOut])
def list_draft_shared_expenses(
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> list[DraftSharedExpenseOut]:
    """The Account's Draft Shared Expenses, oldest first."""
    return [_draft_out(view) for view in draft_service.list_drafts(session, account.id)]


@router.patch("/{draft_id}", response_model=DraftSharedExpenseOut)
def update_draft_shared_expense(
    draft_id: int,
    payload: DraftSharedExpenseWrite,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> DraftSharedExpenseOut:
    draft = _owned_draft_or_403(session, account, draft_id)
    changes = payload.model_dump(exclude_unset=True, exclude={"shares"})
    if "shares" in payload.model_fields_set:
        changes["shares"] = (
            {share.member_id: share.amount for share in payload.shares}
            if payload.shares is not None
            else None
        )
    try:
        draft = draft_service.update_draft(session, account.id, draft, changes=changes)
    except (group_service.NotInGroup, scoping.NotOwned):
        raise HTTPException(status_code=403, detail=_REFERENCE_NOT_FOUND) from None
    except draft_service.DraftSharedExpenseRuleError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return _draft_out(draft_service.view_of(session, account.id, draft))


@router.delete("/{draft_id}", status_code=204)
def discard_draft_shared_expense(
    draft_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Response:
    """Discard: the Draft is removed and no one else ever knew."""
    draft = _owned_draft_or_403(session, account, draft_id)
    draft_service.delete_draft(session, draft)
    return Response(status_code=204)


@router.post("/{draft_id}/approve", response_model=GroupOut, status_code=201)
def approve_draft_shared_expense(
    draft_id: int,
    payload: DraftSharedExpenseApprove | None = None,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> GroupOut:
    """Approve (issue #149, ADR-0039): the Draft enters its Group as if
    typed in the Shared Expense form — the same service call, so the same
    rules, the author's own Transactions when the author paid and a Draft
    Transaction for every other Account it concerns — and is removed, in
    one database transaction. The body is optional: absent, the Draft is
    judged as it stands; present, it is what the form sends back after a
    refused one-tap Approve. Anything missing or refused — no Group, no
    payer, no paying Wallet, Shares that do not sum — answers 422 with the
    message as `detail` and leaves the Draft in place for the form to open
    pre-filled; foreign or missing answers 403, so a second Approve of the
    same Draft is a 403 and no second Shared Expense exists. Answers the
    Group it entered."""
    draft = _owned_draft_or_403(session, account, draft_id)
    override = None
    if payload is not None:
        fields = payload.model_dump(exclude={"group_id", "shares"})
        fields["typed_shares"] = (
            {share.member_id: share.amount for share in payload.shares}
            if payload.shares is not None
            else None
        )
        override = (payload.group_id, fields)
    try:
        group = draft_service.approve_draft(
            session, account.id, draft, override=override
        )
    except (group_service.NotInGroup, scoping.NotOwned):
        raise HTTPException(status_code=403, detail=_REFERENCE_NOT_FOUND) from None
    except (
        draft_service.DraftSharedExpenseRuleError,
        SharedExpenseRuleError,
        TransactionRuleError,
    ) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    # From here on it is a Shared Expense on the Group's page of everyone
    # in it (issue #148). Until this line nobody was told anything.
    signal.group(group)
    return _group_out(session, account, group)
