"""Draft Transactions endpoints (ADR-0036, issues #122/#123/#125): the
stored, unapproved records the Assistant produces, scoped to the Account
and counting toward nothing. Create exists so clients and tests can write
a Draft before the Assistant lands; list feeds the pinned block above the
ledger; patch edits fields; delete is Discard, with no Undo; approve turns
the Draft into a Transaction through the ledger's create rules and removes
it in the same step, taking the form's edited payload as an optional
override. Foreign or missing answers 403 (ADR-0003), a broken rule 422
with the message as `detail`, like every other resource."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.change_signal import ChangeSignal
from app.deps import get_session
from app.models import (
    Account,
    DraftOrigin,
    DraftPurpose,
    DraftTransaction,
    TransactionType,
)
from app.schemas import (
    DraftBundleApprove,
    DraftTransactionOut,
    DraftTransactionWrite,
    TransactionCreate,
    TransactionOut,
)
from app.services import draft_transactions as draft_service
from app.services import mirrors as mirror_service
from app.services import scoping, transactions as transaction_service
from app.services.mirrors import MirrorView
from app.services.shared_expenses import DraftProvenance, draft_provenance
from app.transactions import _transaction_out, _write_warning

router = APIRouter(prefix="/draft-transactions", tags=["draft-transactions"])

_REFERENCE_NOT_FOUND = "Wallet, Category, Recurring Cost, or Recurring Income not found"


def _owned_draft_or_403(
    session: Session, account: Account, draft_id: int
) -> DraftTransaction:
    """The Account's Draft, or 403 — including for Drafts that don't exist,
    so foreign data is never distinguishable from absent data (ADR-0003)."""
    try:
        return scoping.owned_or_raise(session, DraftTransaction, account.id, draft_id)
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail="Draft transaction not found") from None


def _draft_out(
    draft: DraftTransaction,
    provenance: DraftProvenance | None = None,
    mirror: MirrorView | None = None,
) -> DraftTransactionOut:
    """`provenance` is where a Draft from a Shared Expense came from;
    `mirror` what a mirrored Draft says about itself (issue #146): who
    recorded the Transaction it mirrors — the name the Account knows them
    by, as `entered_by` — and which Wallet field is the Account's own."""
    entered_by = provenance.entered_by if provenance is not None else None
    if mirror is not None:
        entered_by = mirror.recorded_by
    return DraftTransactionOut(
        own_wallet_field=mirror.own_wallet_field if mirror is not None else None,
        origin=DraftOrigin(draft.origin),
        shared_expense_id=draft.shared_expense_id,
        bundle_key=draft.bundle_key,
        purpose=DraftPurpose(draft.purpose) if draft.purpose is not None else None,
        group_id=provenance.group_id if provenance is not None else None,
        group_name=provenance.group_name if provenance is not None else None,
        entered_by=entered_by,
        changed_by=provenance.changed_by if provenance is not None else None,
        contact_member_id=draft.contact_member_id,
        contact_name=provenance.contact_name if provenance is not None else None,
        id=draft.id,
        type=TransactionType(draft.type) if draft.type is not None else None,
        amount=draft.amount,
        date=draft.date.isoformat() if draft.date is not None else None,
        wallet_id=draft.wallet_id,
        source_wallet_id=draft.source_wallet_id,
        destination_wallet_id=draft.destination_wallet_id,
        category_id=draft.category_id,
        recurring_cost_id=draft.recurring_cost_id,
        recurring_income_id=draft.recurring_income_id,
        description=draft.description,
        created_at=draft.created_at,
    )


@router.get("", response_model=list[DraftTransactionOut])
def list_draft_transactions(
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> list[DraftTransactionOut]:
    """The Account's Drafts, oldest first, for the pinned block above the
    ledger. Never paginated: Drafts are a handful awaiting a tap."""
    drafts = draft_service.list_drafts(session, account.id)
    provenance = draft_provenance(session, drafts)
    mirrors = mirror_service.views(session, drafts)
    return [_draft_out(d, provenance.get(d.id), mirrors.get(d.id)) for d in drafts]


@router.post("", response_model=DraftTransactionOut, status_code=201)
def create_draft_transaction(
    payload: DraftTransactionWrite,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> DraftTransactionOut:
    try:
        draft = draft_service.create_draft(
            session, account.id, **payload.model_dump()
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=_REFERENCE_NOT_FOUND) from None
    return _draft_out(draft)


@router.patch("/{draft_id}", response_model=DraftTransactionOut)
def update_draft_transaction(
    draft_id: int,
    payload: DraftTransactionWrite,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> DraftTransactionOut:
    draft = _owned_draft_or_403(session, account, draft_id)
    try:
        draft = draft_service.update_draft(
            session, account.id, draft, changes=payload.model_dump(exclude_unset=True)
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=_REFERENCE_NOT_FOUND) from None
    except draft_service.DraftRuleError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return _draft_out(
        draft,
        draft_provenance(session, [draft]).get(draft.id),
        mirror_service.views(session, [draft]).get(draft.id),
    )


@router.delete("/{draft_id}", status_code=204)
def discard_draft_transaction(
    draft_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Response:
    """Discard (ADR-0036): the Draft is removed, nothing is created, nothing
    it referred to changes, and there is no Undo."""
    draft = _owned_draft_or_403(session, account, draft_id)
    try:
        draft_service.delete_draft(session, draft)
    except draft_service.DraftRuleError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return Response(status_code=204)


@router.post("/approve-bundle", response_model=list[TransactionOut], status_code=201)
def approve_draft_bundle(
    payload: DraftBundleApprove,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> list[TransactionOut]:
    """Approve a bundle whole (issue #142, ADR-0039): every Draft one
    Shared Expense means for the Account becomes a Transaction through the
    ledger's create rules, and the Drafts are removed, in one database
    transaction. The paying Wallet and the Category are sent once and
    applied to every line that takes them. If any line is refused — no
    paying Wallet, a frozen Wallet, a Member not yet given a Contact
    Wallet — 422 with the message as `detail`, nothing is written and the
    bundle stays for completion. A bundle of another Account, a missing
    one and one already Approved answer 403, as does a foreign Wallet or
    Category. Answers the Transactions, in the bundle's order."""
    shared_expense_id = draft_service.shared_expense_of_bundle(
        session, account.id, payload.bundle_key
    )
    # A replacement or a removal of a mirrored Transaction (issue #147):
    # the holder of the other half sees its change settled.
    mirrored_to = mirror_service.other_side_of_bundle(
        session, account.id, payload.bundle_key
    )
    try:
        transactions = draft_service.approve_bundle(
            session,
            account.id,
            payload.bundle_key,
            wallet_id=payload.wallet_id,
            category_id=payload.category_id,
        )
    except scoping.NotOwned:
        raise HTTPException(
            status_code=403, detail="Bundle, Wallet or Category not found"
        ) from None
    except (
        transaction_service.TransactionRuleError,
        draft_service.DraftRuleError,
    ) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    # The Account's side of the Shared Expense is now Approved: the Group's
    # page shows that to everyone else in it (issue #148). Read before the
    # Approve: a removal answers no Transaction to read it from (#143).
    signal.shared_expense(shared_expense_id)
    signal.accounts(mirrored_to)
    return [
        _transaction_out(
            session,
            account,
            transaction,
            warning=_write_warning(session, account, transaction),
        )
        for transaction in transactions
    ]


@router.post("/{draft_id}/approve", response_model=TransactionOut, status_code=201)
def approve_draft_transaction(
    draft_id: int,
    payload: TransactionCreate | None = None,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> TransactionOut:
    """Approve (ADR-0036, #125): one request creates the Transaction through
    the ledger's create rules and removes the Draft, in one database
    transaction. The body is optional: absent, the Draft is judged as it
    stands; present, it is the full `TransactionCreate` the form sends back
    after a rejected one-tap Approve, used in place of the Draft's fields.
    A rule the Draft breaks — a missing type, amount, date or Wallet, a
    frozen Wallet, a Category of the wrong type, a link on a frozen
    definition — answers 422 with the message as `detail` and leaves the
    Draft in place for the form to open pre-filled; foreign or missing
    answers 403, so the second Approve of the same Draft is a 403 and no
    second Transaction exists. The response is the Transaction the ledger
    shows, with the create endpoint's write warning."""
    draft = _owned_draft_or_403(session, account, draft_id)
    try:
        transaction = draft_service.approve_draft(
            session,
            account.id,
            draft,
            override=payload.model_dump() if payload is not None else None,
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=_REFERENCE_NOT_FOUND) from None
    except (
        transaction_service.TransactionRuleError,
        draft_service.DraftRuleError,
    ) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    # A Draft that came from a Shared Expense: this Account's side of it is
    # now Approved, which its Group sees (issue #148). Any other Draft is
    # the Account's own business and signals nobody.
    signal.shared_expense(transaction.shared_expense_id)
    # A mirrored Draft turned into the other half of a pair, which the
    # Account that recorded the Transaction sees as Approved; or a Draft
    # of one's own Assistant, Approved onto a Member's Contact Wallet, was
    # mirrored to that Member's Account (issue #146).
    signal.accounts(mirror_service.other_side(session, transaction))
    return _transaction_out(
        session,
        account,
        transaction,
        warning=_write_warning(session, account, transaction),
    )
