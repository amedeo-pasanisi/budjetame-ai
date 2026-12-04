from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.change_signal import ChangeSignal
from app.deps import get_session
from app.models import Account, Wallet, WalletType
from app.schemas import (
    WalletCreate,
    WalletInvitationOut,
    WalletOut,
    WalletUndoRequest,
    WalletUpdate,
)
from app.services import contact_links as contact_link_service
from app.services import scoping, wallets as wallet_service
from app.services.contact_links import WalletLinkState

router = APIRouter(prefix="/wallets", tags=["wallets"])


def owned_wallet_or_403(session: Session, account: Account, wallet_id: int) -> Wallet:
    """The Account's Wallet, or 403 — including for wallets that don't exist, so
    foreign data is never distinguishable from absent data (ADR-0003)."""
    try:
        return scoping.owned_or_raise(session, Wallet, account.id, wallet_id)
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail="Wallet not found") from None


def _wallet_out(
    wallet: Wallet, balance: Decimal, state: WalletLinkState | None
) -> WalletOut:
    state = state or WalletLinkState()
    return WalletOut(
        id=wallet.id,
        name=wallet.name,
        type=WalletType(wallet.type),
        balance=balance,
        frozen=wallet.frozen,
        created_at=wallet.created_at,
        linked=state.linked,
        linked_name=state.linked_name,
        invitation=(
            None
            if state.invitation is None
            else WalletInvitationOut(
                token=state.invitation.token,
                inviter_name=state.invitation.inviter_name,
            )
        ),
    )


def wallet_out(
    session: Session, wallet: Wallet, balance: Decimal | None = None
) -> WalletOut:
    """One Wallet as the API shows it: its derived Balance (read now unless
    the caller knows it) and what it says about Contact links (issue #155):
    linked and under which name, or the invitation it has out."""
    if balance is None:
        balance = wallet_service.wallet_balance(session, wallet.account_id, wallet.id)
    state = contact_link_service.link_states(session, [wallet]).get(wallet.id)
    return _wallet_out(wallet, balance, state)


def _name_conflict(session: Session, cause: Exception) -> None:
    """Map a duplicate-name failure to 409 — from the pre-check or the unique
    index under a race — after rolling back the aborted transaction."""
    session.rollback()
    raise HTTPException(
        status_code=409, detail="A Wallet with this name already exists"
    ) from cause


@router.get("", response_model=list[WalletOut])
def list_wallets(
    include_frozen: bool = False,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> list[WalletOut]:
    """Active Wallets by default; `include_frozen=true` also returns frozen
    Wallets (with `frozen: true`) so the history screen can reach their
    Transactions (ADR-0002, T8)."""
    stmt = select(Wallet).where(Wallet.account_id == account.id)
    if not include_frozen:
        stmt = stmt.where(Wallet.frozen.is_(False))
    wallets = list(session.scalars(stmt.order_by(Wallet.id)).all())
    balances = wallet_service.wallet_balances(session, account.id)
    states = contact_link_service.link_states(session, wallets)
    return [
        _wallet_out(w, balances.get(w.id, Decimal("0.00")), states.get(w.id))
        for w in wallets
    ]


@router.post("", response_model=WalletOut, status_code=201)
def create_wallet(
    payload: WalletCreate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> WalletOut:
    try:
        wallet = wallet_service.create_wallet(
            session,
            account.id,
            name=payload.name,
            type=payload.type,
            opening_balance=payload.opening_balance,
        )
    except wallet_service.ContactWalletOpeningBalance:
        raise HTTPException(
            status_code=422,
            detail="Contact Wallets start at €0: money moves only via Transfers",
        )
    except (wallet_service.WalletNameTaken, IntegrityError) as cause:
        _name_conflict(session, cause)
    balances = wallet_service.wallet_balances(session, account.id)
    return wallet_out(session, wallet, balances.get(wallet.id, Decimal("0.00")))


@router.post("/undo", response_model=WalletOut, status_code=201)
def undo_delete_wallet(
    payload: WalletUndoRequest,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> WalletOut:
    """Re-insert a deleted Wallet with its original id, still frozen
    (ADR-0034): the client sends back the row the delete returned. A name
    taken in the meantime is the name-conflict 409; an id held by another
    Account is 403 (ADR-0003)."""
    try:
        wallet = wallet_service.undo_delete_wallet(
            session,
            account.id,
            wallet_id=payload.id,
            name=payload.name,
            type=payload.type,
            created_at=payload.created_at,
        )
    except scoping.NotOwned:
        raise HTTPException(status_code=403, detail="Wallet not found") from None
    except wallet_service.WalletIdInUse:
        raise HTTPException(status_code=422, detail="This wallet already exists")
    except (wallet_service.WalletNameTaken, IntegrityError) as cause:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail="Undo failed: a Wallet with this name now exists",
        ) from cause
    return wallet_out(session, wallet,Decimal("0.00"))


@router.patch("/{wallet_id}", response_model=WalletOut)
def rename_wallet(
    wallet_id: int,
    payload: WalletUpdate,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> WalletOut:
    wallet = owned_wallet_or_403(session, account, wallet_id)
    try:
        wallet = wallet_service.rename_wallet(session, wallet, payload.name)
    except wallet_service.FrozenWallet:
        raise HTTPException(status_code=422, detail="Frozen Wallets are read-only")
    except (wallet_service.WalletNameTaken, IntegrityError) as cause:
        _name_conflict(session, cause)
    balances = wallet_service.wallet_balances(session, account.id)
    return wallet_out(session, wallet, balances.get(wallet.id, Decimal("0.00")))


@router.post("/{wallet_id}/freeze", response_model=WalletOut)
def freeze_wallet(
    wallet_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> WalletOut:
    """Freeze a Wallet at Balance exactly €0 (ADR-0002). An explicit action
    like the Recurring one: HTTP DELETE on a Wallet is the real delete
    (ADR-0034)."""
    wallet = owned_wallet_or_403(session, account, wallet_id)
    try:
        wallet = wallet_service.freeze_wallet(session, wallet)
    except wallet_service.WalletNotFreezable as error:
        raise HTTPException(status_code=422, detail=str(error))
    return wallet_out(session, wallet,Decimal("0.00"))


@router.delete("/{wallet_id}", response_model=WalletOut)
def delete_wallet(
    wallet_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
    signal: ChangeSignal = Depends(),
) -> WalletOut:
    """Delete a Frozen Wallet with no history for good (ADR-0034). The
    response is the full row — the client keeps it as the Undo replay
    payload. An active Wallet, or one any Transaction references, is
    refused with a rule error (422) that says why.

    A linked Contact Wallet is not refused: the delete cuts its link, by
    cascade, with the pending mirrored Drafts on it, and the other side is
    told (issue #160). Undo brings it back unlinked."""
    wallet = owned_wallet_or_403(session, account, wallet_id)
    out = wallet_out(session, wallet,Decimal("0.00"))
    other = contact_link_service.counterpart(session, wallet)
    try:
        wallet_service.delete_wallet(session, wallet)
    except wallet_service.WalletNotDeletable as error:
        raise HTTPException(status_code=422, detail=str(error))
    signal.counterpart(other)
    return out


@router.post("/{wallet_id}/unfreeze", response_model=WalletOut)
def unfreeze_wallet(
    wallet_id: int,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> WalletOut:
    """Unfreeze a Frozen Wallet, restoring it to active (issue #48)."""
    wallet = owned_wallet_or_403(session, account, wallet_id)
    wallet = wallet_service.unfreeze_wallet(session, wallet)
    balances = wallet_service.wallet_balances(session, account.id)
    return wallet_out(session, wallet, balances.get(wallet.id, Decimal("0.00")))
