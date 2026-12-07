"""Draft Transactions endpoints (ADR-0036, issues #122/#123/#125): the
stored, unapproved records the Assistant produces, scoped to the Account
and counting toward nothing. Create exists so clients and tests can write
a Draft before the Assistant lands; list feeds the pinned block above the
ledger; patch edits fields; delete is Discard, with no Undo; approve turns
the Draft into a Transaction through the ledger's create rules and removes
it in the same step, taking the form's edited payload as an optional
override. Foreign or missing answers 403 (ADR-0003), a broken rule 422
with the message as `detail`, like every other resource."""

from typing import Any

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
from app.rule_errors import not_owned, rule_violation
from app.schemas import (
    DraftLink,
    DraftTransactionOut,
    DraftTransactionWrite,
    TransactionCreate,
    TransactionOut,
)
from app.services import bundle_keys
from app.services import draft_transactions as draft_service
from app.services import mirrors as mirror_service
from app.services import recurring as recurring_service
from app.services import scoping, transactions as transaction_service
from app.transactions import _transaction_out, _write_warning, link_requests

router = APIRouter(prefix="/draft-transactions", tags=["draft-transactions"])

_REFERENCE_NOT_FOUND = "Wallet, Category, Recurring Cost, or Recurring Income not found"


def _written(payload: DraftTransactionWrite, *, exclude_unset: bool) -> dict[str, Any]:
    """The fields of a Draft write as the service takes them: the listed
    Recurring definitions as `LinkEntry`s, each of the kind it states."""
    fields = payload.model_dump(exclude_unset=exclude_unset)
    if fields.get("links") is not None:
        fields["links"] = [
            recurring_service.LinkEntry(recurring_service.KINDS[link.kind], link.definition_id)
            for link in payload.links or ()
        ]
    return fields


def _owned_draft_or_403(
    session: Session, account: Account, draft_id: int
) -> DraftTransaction:
    """The Account's Draft, or 403 — including for Drafts that don't exist,
    so foreign data is never distinguishable from absent data (ADR-0003)."""
    try:
        return scoping.owned_or_raise(session, DraftTransaction, account.id, draft_id)
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail="Draft transaction not found") from None


def _draft_out(session: Session, draft: DraftTransaction) -> DraftTransactionOut:
    """The API view of a Draft. A mirrored one (issue #156) also says who
    recorded the Transaction it mirrors — the name the Account knows them
    under, as `entered_by` — and which Wallet field is the Account's own."""
    mirror = mirror_service.views(session, [draft]).get(draft.id)
    return DraftTransactionOut(
        origin=DraftOrigin(draft.origin),
        purpose=DraftPurpose(draft.purpose),
        bundle_key=draft.bundle_key,
        bundle_kind=bundle_keys.kind_of(draft.bundle_key),
        entered_by=mirror.entered_by if mirror is not None else None,
        own_wallet_field=mirror.own_wallet_field if mirror is not None else None,
        id=draft.id,
        type=TransactionType(draft.type) if draft.type is not None else None,
        amount=draft.amount,
        date=draft.date.isoformat() if draft.date is not None else None,
        wallet_id=draft.wallet_id,
        source_wallet_id=draft.source_wallet_id,
        destination_wallet_id=draft.destination_wallet_id,
        category_id=draft.category_id,
        links=[
            DraftLink(kind=link.kind.noun, definition_id=link.definition_id)
            for link in draft_service.links_of(draft)
        ],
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
    return [
        _draft_out(session, d) for d in draft_service.list_drafts(session, account.id)
    ]


@router.post("", response_model=DraftTransactionOut, status_code=201)
def create_draft_transaction(
    payload: DraftTransactionWrite,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> DraftTransactionOut:
    try:
        draft = draft_service.create_draft(
            session, account.id, **_written(payload, exclude_unset=False)
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=_REFERENCE_NOT_FOUND) from None
    return _draft_out(session, draft)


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
            session, account.id, draft, changes=_written(payload, exclude_unset=True)
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail=_REFERENCE_NOT_FOUND) from None
    except draft_service.DraftRuleError as error:
        raise rule_violation(error) from None
    return _draft_out(session, draft)


@router.delete("/{draft_id}", status_code=204)
def discard_draft_transaction(
    draft_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Response:
    """Discard (ADR-0036): the Draft is removed, nothing is created, nothing
    it referred to changes, and there is no Undo. A mirrored Draft has no
    Discard (ADR-0039): 422 with the rule's code, and it stays."""
    draft = _owned_draft_or_403(session, account, draft_id)
    try:
        draft_service.delete_draft(session, draft)
    except draft_service.DraftRuleError as error:
        raise rule_violation(error) from None
    return Response(status_code=204)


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
    shows, with the create endpoint's write warning.

    Approving a mirrored Draft (issue #156) makes the Transaction the other
    half of the one it mirrors; the form may only pick the Wallet of one's
    own (422 with the rule's code otherwise). Approving a Draft of one's
    own Assistant on a linked Contact Wallet proposes its mirror to the
    other Account."""
    draft = _owned_draft_or_403(session, account, draft_id)
    override: dict[str, Any] | None = None
    if payload is not None:
        override = {**payload.model_dump(), "links": link_requests(payload.links)}
    try:
        transaction = draft_service.approve_draft(
            session, account.id, draft, override=override
        )
    except scoping.NotOwned as error:
        raise not_owned(error, _REFERENCE_NOT_FOUND) from None
    except (
        transaction_service.TransactionRuleError,
        draft_service.DraftRuleError,
    ) as error:
        raise rule_violation(error) from None
    # The other side of the pair is told (issue #159): the Account that
    # recorded a mirrored Transaction sees its side turn Approved, and the
    # one an own-Assistant Draft on a linked Contact Wallet was proposed to
    # receives its Draft. Any other Draft concerns nobody else.
    signal.accounts(mirror_service.other_side(session, transaction))
    return _transaction_out(
        session,
        account,
        transaction,
        warning=_write_warning(session, account, transaction),
    )


@router.post("/{draft_id}/approve-change", response_model=list[TransactionOut])
def approve_draft_change(
    draft_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> list[TransactionOut]:
    """Approve a replacement or a removal (issue #158): another Account
    corrected or deleted its half of a mirrored pair, and this one's half
    is changed in place — keeping its Category, Geographic Location,
    Recurring link and Description — or removed, as the Draft stands; it
    takes no body. Answers the changed Transaction, or an empty list after
    a removal. Any other Draft is refused with the rule's code (it is
    Approved through `/approve`), as is a change on a frozen Wallet; the
    Draft then stays. The Account that proposed it is told (issue #159):
    its side reads Approved again."""
    draft = _owned_draft_or_403(session, account, draft_id)
    proposer = mirror_service.proposer_of(session, draft)
    try:
        changed = draft_service.approve_change(session, account.id, draft)
    except (
        transaction_service.TransactionRuleError,
        draft_service.DraftRuleError,
    ) as error:
        raise rule_violation(error) from None
    signal.accounts(proposer)
    if changed is None:
        return []
    return [
        _transaction_out(
            session, account, changed, warning=_write_warning(session, account, changed)
        )
    ]
